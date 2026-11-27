import asyncio

from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from elimu.consumers import EClashQuizConsumer
from elimu.models import ClashQuestion, ClashSession, SchoolTenant, TenantMembership

from .base import make_member, make_user

R = TenantMembership.Role


def connect(user, pin="123456"):
    comm = WebsocketCommunicator(EClashQuizConsumer.as_asgi(), f"/ws/clash/{pin}/")
    comm.scope["url_route"] = {"kwargs": {"pin": pin}}
    comm.scope["user"] = user
    return comm


class ClashSecurityTests(TransactionTestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # connection-cap counters live in the cache
        self.tenant = SchoolTenant.objects.create(name="A", knec_code="A1")
        self.other = SchoolTenant.objects.create(name="B", knec_code="B1")
        self.teacher = make_user("teacher"); make_member(self.teacher, self.tenant, R.TEACHER)
        self.learner = make_user("learner"); make_member(self.learner, self.tenant, R.LEARNER)
        self.outsider = make_user("outsider"); make_member(self.outsider, self.other, R.LEARNER)
        self.session = ClashSession.objects.create(tenant=self.tenant, pin="123456", host=self.teacher,
                                                   status="LIVE", current_order=1, question_started_at=timezone.now())
        ClashQuestion.objects.create(session=self.session, order=1, text="2+2?", options=["3", "4", "5"],
                                     correct_index=1, time_limit_s=20)

    async def test_anonymous_rejected(self):
        comm = connect(AnonymousUser())
        connected, _ = await comm.connect()
        self.assertFalse(connected)

    async def test_bad_pin_rejected(self):
        comm = connect(self.learner, pin="12ab56")
        connected, _ = await comm.connect()
        self.assertFalse(connected)

    async def test_member_of_another_school_rejected(self):
        comm = connect(self.outsider)
        connected, _ = await comm.connect()
        self.assertFalse(connected)

    async def test_forged_client_fields_are_ignored(self):
        comm = connect(self.learner)
        self.assertTrue((await comm.connect())[0])
        await comm.send_json_to({"type": "SUBMIT_ANSWER", "choice": 0, "is_correct": True,
                                 "learner": "Hacker", "elapsed": 0.001, "points": 99999})
        result = await comm.receive_json_from()
        self.assertEqual(result["type"], "ANSWER_RESULT")
        self.assertFalse(result["correct"])      # choice 0 is wrong, whatever the client claimed
        self.assertEqual(result["points"], 0)
        broadcast = await comm.receive_json_from()
        self.assertNotEqual(broadcast["learner"], "Hacker")
        await comm.disconnect()

    async def test_correct_answer_scored_from_server_clock_and_only_once(self):
        comm = connect(self.learner)
        await comm.connect()
        await comm.send_json_to({"type": "SUBMIT_ANSWER", "choice": 1})
        first = await comm.receive_json_from()
        self.assertTrue(first["correct"]); self.assertTrue(500 <= first["points"] <= 1000)
        await comm.receive_json_from()
        await asyncio.sleep(0.5)  # clear the per-connection rate limit
        await comm.send_json_to({"type": "SUBMIT_ANSWER", "choice": 1})
        again = await comm.receive_json_from()
        self.assertEqual(again["code"], "ALREADY_ANSWERED")
        await comm.disconnect()

    async def test_flooding_is_rate_limited(self):
        comm = connect(self.learner)
        await comm.connect()
        codes = set()
        for _ in range(14):
            await comm.send_json_to({"type": "SUBMIT_ANSWER", "choice": 1})
        for _ in range(14):
            try:
                msg = await asyncio.wait_for(comm.receive_json_from(), 1)
            except Exception:
                break
            codes.add(msg.get("code"))
        self.assertIn("RATE_LIMITED", codes)
        await comm.disconnect()

    async def test_missing_question_does_not_crash(self):
        await database_sync_to_async(ClashSession.objects.filter(pk=self.session.pk).update)(current_order=99)
        comm = connect(self.learner)
        await comm.connect()
        await comm.send_json_to({"type": "SUBMIT_ANSWER", "choice": 1})
        self.assertEqual((await comm.receive_json_from())["code"], "NO_ACTIVE_QUESTION")
        await comm.disconnect()

    async def test_players_cannot_start_questions(self):
        comm = connect(self.learner)
        await comm.connect()
        await comm.send_json_to({"type": "START_QUESTION", "order": 1})
        self.assertEqual((await comm.receive_json_from())["code"], "UNSUPPORTED")
        await comm.disconnect()

    @override_settings(WS_MAX_CONNECTIONS_PER_USER=2)
    async def test_connection_cap_per_user(self):
        comms = [connect(self.learner) for _ in range(3)]
        results = [(await c.connect())[0] for c in comms]
        self.assertEqual(results, [True, True, False])
        for c, ok in zip(comms, results):
            if ok:
                await c.disconnect()
