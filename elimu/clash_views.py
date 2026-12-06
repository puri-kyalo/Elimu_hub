"""e-Clash over HTTP: teachers build and manage quizzes; learners look up a PIN and read results.
The live play itself stays on the websocket (consumers.py); correct answers never leave the server except to the host."""
import secrets

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import IsTeachingStaff
from .audit import log_event
from .masking import mask_name
from .models import ClashAnswer, ClashQuestion, ClashSession, TenantMembership
from .permissions import otp_ok, resolve_membership
from .tenancy import set_current_tenant

R = TenantMembership.Role
MAX_QUESTIONS = 20
MAX_OPEN_SESSIONS = 5


class IsClashPlayer(BasePermission):
    message = "e-Clash is for learners and staff of this school."

    def has_permission(self, request, view):
        m = resolve_membership(request)
        if m is None or m.role not in {R.LEARNER, R.TEACHER, R.HOD, R.PRINCIPAL}:
            return False
        if m.role in settings.OTP_REQUIRED_ROLES and not otp_ok(request):
            return False
        request.active_membership = m
        set_current_tenant(m.tenant_id)
        return True


def _clean_questions(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_QUESTIONS:
        raise ValidationError({"questions": f"Add between 1 and {MAX_QUESTIONS} questions."})
    out = []
    for i, q in enumerate(raw, 1):
        if not isinstance(q, dict):
            raise ValidationError({"questions": f"Question {i} is not valid."})
        text = str(q.get("text", "")).strip()
        opts = q.get("options")
        if not 3 <= len(text) <= 300:
            raise ValidationError({"questions": f"Question {i}: write the question (3 to 300 characters)."})
        if not isinstance(opts, list) or not 2 <= len(opts) <= 6:
            raise ValidationError({"questions": f"Question {i}: give 2 to 6 answer options."})
        opts = [str(o).strip() for o in opts]
        if any(not o or len(o) > 100 for o in opts) or len(set(o.lower() for o in opts)) != len(opts):
            raise ValidationError({"questions": f"Question {i}: options must be different and at most 100 characters."})
        ci = q.get("correct_index")
        if not isinstance(ci, int) or isinstance(ci, bool) or not 0 <= ci < len(opts):
            raise ValidationError({"questions": f"Question {i}: mark which option is correct."})
        t = q.get("time_limit_s", 20)
        if not isinstance(t, int) or isinstance(t, bool) or not 5 <= t <= 60:
            raise ValidationError({"questions": f"Question {i}: time limit must be 5 to 60 seconds."})
        out.append({"order": i, "text": text, "options": opts, "correct_index": ci, "time_limit_s": t})
    return out


def _session_row(s, detail=False):
    row = {"pin": s.pin, "id": str(s.id), "title": s.title, "status": s.status,
           "questions": s.questions.count(), "created_at": s.created_at.isoformat() if s.created_at else None}
    if detail:
        row["question_list"] = [{"order": q.order, "text": q.text, "options": q.options,
                                 "correct_index": q.correct_index, "time_limit_s": q.time_limit_s}
                                for q in s.questions.order_by("order")]
    return row


def _own_session(request, pin):
    m = request.active_membership
    s = ClashSession.objects.filter(tenant_id=m.tenant_id, pin=pin, host=request.user).first()
    if s is None:
        raise NotFound("No such quiz.")
    return s


class ClashSessionsView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        rows = ClashSession.objects.filter(tenant_id=m.tenant_id, host=request.user).order_by("-created_at")[:30]
        return Response({"results": [_session_row(s) for s in rows]})

    def post(self, request):
        m = request.active_membership
        title = str(request.data.get("title", "")).strip()[:80]
        if len(title) < 3:
            raise ValidationError({"title": "Give the quiz a name (at least 3 letters)."})
        questions = _clean_questions(request.data.get("questions"))
        if ClashSession.objects.filter(tenant_id=m.tenant_id, host=request.user).exclude(status="ENDED").count() >= MAX_OPEN_SESSIONS:
            raise ValidationError({"detail": f"You already have {MAX_OPEN_SESSIONS} open quizzes. End one first."})
        for _ in range(20):
            pin = f"{secrets.randbelow(900000) + 100000}"
            try:
                with transaction.atomic():
                    s = ClashSession.objects.create(tenant_id=m.tenant_id, host=request.user, pin=pin, title=title)
                    ClashQuestion.objects.bulk_create([ClashQuestion(session=s, **q) for q in questions])
                break
            except IntegrityError:
                continue
        else:
            raise ValidationError({"detail": "Could not make a PIN. Try again."})
        log_event(action="CLASH_CREATED", object_type="ClashSession", object_id=str(s.id), request=request,
                  tenant_id=m.tenant_id, metadata={"questions": len(questions)})
        return Response(_session_row(s, detail=True), status=201)


class ClashSessionDetailView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request, pin):
        return Response(_session_row(_own_session(request, pin), detail=True))

    def delete(self, request, pin):
        """Ending a quiz keeps its results; only a quiz nobody played can be removed."""
        s = _own_session(request, pin)
        if ClashAnswer.objects.filter(question__session=s).exists():
            raise ValidationError({"detail": "This quiz has results. End it instead of deleting it."})
        s.delete()
        return Response(status=204)


class ClashEndView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def post(self, request, pin):
        s = _own_session(request, pin)
        if s.status != ClashSession.Status.ENDED:
            s.status = ClashSession.Status.ENDED
            s.save(update_fields=["status"])
            log_event(action="CLASH_ENDED", object_type="ClashSession", object_id=str(s.id), request=request,
                      tenant_id=s.tenant_id, metadata={})
        return Response({"status": s.status})


def leaderboard(session, full_names):
    """Totals per player, best first; equal totals share a rank. Names are masked unless full_names."""
    agg = (ClashAnswer.objects.filter(question__session=session).values("user_id")
           .annotate(points=Sum("points"), right=Count("id", filter=Q(correct=True)), answered=Count("id")))
    rows = sorted(agg, key=lambda r: (-r["points"], r["user_id"]))
    from django.contrib.auth import get_user_model
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=[r["user_id"] for r in rows])}
    out, rank, prev = [], 0, None
    for i, r in enumerate(rows, 1):
        if r["points"] != prev:
            rank, prev = i, r["points"]
        u = users.get(r["user_id"])
        name = (u.get_full_name() or u.get_username()) if u else "Player"
        out.append({"user_id": r["user_id"], "rank": rank, "name": name if full_names else mask_name(name),
                    "points": r["points"], "correct": r["right"], "answered": r["answered"]})
    return out


class ClashJoinView(APIView):
    """A learner types a PIN: confirm the room exists in their school and say whether it is open."""
    permission_classes = [IsClashPlayer]
    throttle_scope = "analytics"

    def get(self, request, pin):
        m = request.active_membership
        s = ClashSession.objects.filter(tenant_id=m.tenant_id, pin=pin).select_related("host").first()
        if s is None:
            raise NotFound("No quiz with that PIN in your school.")
        return Response({"pin": s.pin, "title": s.title, "status": s.status, "questions": s.questions.count(),
                         "host": s.host.get_full_name() or s.host.get_username(), "is_host": s.host_id == request.user.pk})


class ClashResultsView(APIView):
    permission_classes = [IsClashPlayer]
    throttle_scope = "analytics"

    def get(self, request, pin):
        m = request.active_membership
        s = ClashSession.objects.filter(tenant_id=m.tenant_id, pin=pin).first()
        if s is None:
            raise NotFound("No quiz with that PIN in your school.")
        is_host = s.host_id == request.user.pk and m.role != R.LEARNER
        rows = leaderboard(s, full_names=is_host)
        me = next((r for r in rows if r["user_id"] == request.user.pk), None)
        shown = rows if is_host else rows[:10]
        for r in rows:
            r["you"] = r["user_id"] == request.user.pk
            if not is_host:
                r.pop("user_id", None)
        extra = {}
        if is_host:
            qs = list(s.questions.order_by("order"))
            tally = {q.pk: [0, 0] for q in qs}
            for qid, ok in ClashAnswer.objects.filter(question__session=s).values_list("question_id", "correct"):
                tally[qid][0] += 1
                tally[qid][1] += 1 if ok else 0
            extra["per_question"] = [{"order": q.order, "text": q.text, "answered": tally[q.pk][0], "correct": tally[q.pk][1]} for q in qs]
        return Response({"pin": s.pin, "title": s.title, "status": s.status, "players": len(rows), "results": shown,
                         "me": ({k: v for k, v in me.items() if k != "user_id"} if me else None), **extra})