import json
import re
import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.db import IntegrityError, transaction
from django.utils import timezone

from .connslots import acquire_slot, release_slot
from .masking import mask_name
from .models import ClashAnswer, ClashQuestion, ClashSession, TenantMembership
from .scoring import compute_points, is_late

PIN_RE = re.compile(r"^\d{6}$")
MAX_MESSAGE_BYTES = 2048
MIN_SUBMIT_INTERVAL = 0.4       # seconds between answer submissions per connection
MAX_MESSAGES_PER_WINDOW = 8     # any message type, per 5s window
WINDOW_SECONDS = 5.0
MAX_VIOLATIONS = 10
PLAYER_ROLES = {"LEARNER", "TEACHER", "HOD", "PRINCIPAL"}
HOST_ROLES = {"TEACHER", "HOD", "PRINCIPAL"}


@database_sync_to_async
def _load_session(pin, user):
    session = ClashSession.objects.select_related("tenant").filter(pin=pin).exclude(status="ENDED").first()
    if session is None:
        return None
    m = TenantMembership.objects.filter(user=user, tenant_id=session.tenant_id, is_active=True, user__is_superuser=False, user__is_staff=False,
                                        role__in=PLAYER_ROLES, tenant__paid_until__gt=timezone.now()).first()
    if m is None:
        return None
    return {"id": str(session.id), "host_id": session.host_id, "role": m.role}


@database_sync_to_async
def _record_answer(session_id, user, choice):
    """All truth comes from the DB row + server clock. Client supplies only the chosen option index."""
    with transaction.atomic():
        s = ClashSession.objects.select_for_update().get(pk=session_id)
        if s.status != ClashSession.Status.LIVE or s.current_order is None:
            return {"error": "NO_ACTIVE_QUESTION"}
        q = ClashQuestion.objects.filter(session=s, order=s.current_order).first()
        if q is None or s.question_started_at is None:
            return {"error": "NO_ACTIVE_QUESTION"}
        if not isinstance(choice, int) or isinstance(choice, bool) or not 0 <= choice < len(q.options):
            return {"error": "BAD_CHOICE"}
        elapsed = (timezone.now() - s.question_started_at).total_seconds()
        if is_late(elapsed, q.time_limit_s):
            return {"error": "TIME_UP"}
        correct = choice == q.correct_index
        points = compute_points(elapsed, q.time_limit_s, correct)
        try:
            with transaction.atomic():
                ClashAnswer.objects.create(question=q, user=user, chosen_index=choice, correct=correct,
                                           elapsed_ms=int(elapsed * 1000), points=points)
        except IntegrityError:
            return {"error": "ALREADY_ANSWERED"}
        return {"correct": correct, "points": points, "question": q.order}


@database_sync_to_async
def _start_question(session_id, order):
    with transaction.atomic():
        s = ClashSession.objects.select_for_update().get(pk=session_id)
        q = ClashQuestion.objects.filter(session=s, order=order).first()
        if q is None:
            return None
        s.status, s.current_order, s.question_started_at = ClashSession.Status.LIVE, order, timezone.now()
        s.save(update_fields=["status", "current_order", "question_started_at"])
        return {"order": q.order, "text": q.text, "options": q.options, "time_limit_s": q.time_limit_s}  # no correct_index


@database_sync_to_async
def _end_session(session_id):
    ClashSession.objects.filter(pk=session_id).update(status=ClashSession.Status.ENDED)
    return _top(session_id)


@database_sync_to_async
def _top_async(session_id):
    return _top(session_id)


def _top(session_id, n=10):
    from .clash_views import leaderboard  # local import: clash_views pulls in the REST stack
    s = ClashSession.objects.get(pk=session_id)
    return [{"rank": r["rank"], "name": r["name"], "points": r["points"]} for r in leaderboard(s, full_names=False)[:n]]


class EClashQuizConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        pin = self.scope["url_route"]["kwargs"].get("pin", "")
        self.group = None
        if user is None or not user.is_authenticated:
            return await self.close(code=4401)
        if not PIN_RE.match(pin):
            return await self.close(code=4400)
        info = await _load_session(pin, user)
        if info is None:  # unknown pin, ended room, or no active membership in the room's school: same answer
            return await self.close(code=4403)
        if not await acquire_slot(user.pk):
            return await self.close(code=4429)  # too many simultaneous connections for this user
        self.slot_held = True
        self.user, self.session_id = user, info["id"]
        self.is_host = info["host_id"] == user.pk and info["role"] in HOST_ROLES
        self.group = f"eclash_{self.session_id}"
        self._window_start, self._window_count, self._last_submit, self._violations = time.monotonic(), 0, 0.0, 0
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if getattr(self, "slot_held", False):
            await release_slot(self.user.pk)
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    def _rate_limited(self) -> bool:
        now = time.monotonic()
        if now - self._window_start > WINDOW_SECONDS:
            self._window_start, self._window_count = now, 0
        self._window_count += 1
        return self._window_count > MAX_MESSAGES_PER_WINDOW

    async def _error(self, code):
        await self.send(text_data=json.dumps({"type": "ERROR", "code": code}))

    async def receive(self, text_data=None, bytes_data=None):
        if text_data is None or len(text_data.encode()) > MAX_MESSAGE_BYTES:
            return await self.close(code=1009)
        if self._rate_limited():
            self._violations += 1
            if self._violations > MAX_VIOLATIONS:
                return await self.close(code=4429)
            return await self._error("RATE_LIMITED")
        try:
            data = json.loads(text_data)
            kind = data.get("type") if isinstance(data, dict) else None
        except ValueError:
            return await self._error("BAD_JSON")

        if kind == "SUBMIT_ANSWER":
            now = time.monotonic()
            if now - self._last_submit < MIN_SUBMIT_INTERVAL:
                return await self._error("RATE_LIMITED")
            self._last_submit = now
            # is_correct / elapsed / learner sent by the client are ignored entirely.
            res = await _record_answer(self.session_id, self.user, data.get("choice"))
            if "error" in res:
                return await self._error(res["error"])
            await self.send(text_data=json.dumps({"type": "ANSWER_RESULT", **res}))
            name = mask_name(self.user.get_full_name() or self.user.get_username())
            await self.channel_layer.group_send(
                self.group, {"type": "broadcast", "payload": {"type": "POINTS", "learner": name, "points": res["points"]}},
            )
        elif kind == "START_QUESTION" and self.is_host:
            order = data.get("order")
            q = await _start_question(self.session_id, order) if isinstance(order, int) else None
            if q is None:
                return await self._error("NO_SUCH_QUESTION")
            await self.channel_layer.group_send(self.group, {"type": "broadcast", "payload": {"type": "QUESTION", **q}})
        elif kind == "SHOW_LEADERBOARD" and self.is_host:
            top = await _top_async(self.session_id)
            await self.channel_layer.group_send(self.group, {"type": "broadcast", "payload": {"type": "LEADERBOARD", "top": top}})
        elif kind == "END_SESSION" and self.is_host:
            top = await _end_session(self.session_id)
            await self.channel_layer.group_send(self.group, {"type": "broadcast", "payload": {"type": "ENDED", "top": top}})
        else:
            await self._error("UNSUPPORTED")

    async def broadcast(self, event):
        await self.send(text_data=json.dumps(event["payload"]))