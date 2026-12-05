import datetime as dt

from django.test import TestCase, override_settings
from django.utils import timezone

from elimu.models import AttendanceRecord, AuditLog, ClassAssignment, LearnerProfile, SchoolTenant, SmsOutbox, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant

URL = "/api/v1/attendance/roll-call/"


def learner(tenant, n, grade="Grade 8", stream="East", name=None):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=name or f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class AttendanceTests(TestCase):
    def setUp(self):
        self.a = paid_tenant(name="A", knec_code="A1")
        self.b = paid_tenant(name="B", knec_code="B1")
        self.teacher = make_user("t1"); make_member(self.teacher, self.a, TM.Role.TEACHER)
        self.other_teacher = make_user("t2"); make_member(self.other_teacher, self.a, TM.Role.TEACHER)
        self.principal = make_user("p1"); make_member(self.principal, self.a, TM.Role.PRINCIPAL)
        self.parent = make_user("par"); make_member(self.parent, self.a, TM.Role.PARENT)
        ClassAssignment.objects.create(tenant=self.a, user=self.teacher, grade="Grade 8", stream="East")
        self.l1, self.l2, self.l3 = learner(self.a, 1), learner(self.a, 2), learner(self.a, 3)
        self.foreign = learner(self.b, 9)
        self.today = timezone.localdate().isoformat()

    def post(self, user, entries, date=None, tenant=None, **over):
        body = {"grade": "Grade 8", "stream": "East", "date": date or self.today, "entries": entries, **over}
        return client_for(user, tenant or self.a).post(URL, body, format="json")

    def test_only_teaching_staff_allowed(self):
        self.assertEqual(client_for(self.parent, self.a).get(URL + f"?grade=Grade 8&stream=East").status_code, 403)
        self.assertEqual(self.post(self.parent, []).status_code, 403)

    def test_teacher_needs_assignment(self):
        self.assertEqual(self.post(self.other_teacher, []).status_code, 403)

    def test_everyone_defaults_to_present(self):
        r = self.post(self.teacher, [{"learner_id": str(self.l2.id), "status": "ABSENT", "reason": "SICK"}])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["counts"], {"PRESENT": 2, "ABSENT": 1, "LATE": 0, "EXCUSED": 0})
        self.assertEqual(AttendanceRecord.objects.filter(date=self.today).count(), 3)
        rows = client_for(self.teacher, self.a).get(URL + f"?grade=Grade 8&stream=East&date={self.today}").json()["rows"]
        self.assertEqual({x["full_name"]: x["status"] for x in rows}["Learner 2"], "ABSENT")

    def test_resubmit_edits_in_place_and_is_audited(self):
        self.post(self.teacher, [{"learner_id": str(self.l1.id), "status": "ABSENT"}])
        r = self.post(self.teacher, [{"learner_id": str(self.l1.id), "status": "LATE"}])
        self.assertEqual(r.json()["changed"], 1)
        self.assertEqual(AttendanceRecord.objects.filter(learner=self.l1).count(), 1)
        self.assertEqual(AttendanceRecord.objects.get(learner=self.l1).status, "LATE")
        self.assertTrue(AuditLog.objects.filter(action="ATTENDANCE_CORRECTED", object_id=self.l1.admission_number).exists())
        self.assertTrue(AuditLog.objects.filter(action="ATTENDANCE_SUBMITTED").exists())

    def test_learner_from_another_school_rejected(self):
        r = self.post(self.teacher, [{"learner_id": str(self.foreign.id), "status": "ABSENT"}])
        self.assertEqual(r.status_code, 400)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_future_and_old_dates(self):
        tomorrow = (timezone.localdate() + dt.timedelta(days=1)).isoformat()
        self.assertEqual(self.post(self.teacher, [], date=tomorrow).status_code, 400)
        old = (timezone.localdate() - dt.timedelta(days=30)).isoformat()
        self.assertEqual(self.post(self.teacher, [], date=old).status_code, 400)
        self.assertEqual(self.post(self.principal, [], date=old).status_code, 200)

    def test_bad_input_rejected(self):
        lid = str(self.l1.id)
        self.assertEqual(self.post(self.teacher, [{"learner_id": lid, "status": "SLEEPING"}]).status_code, 400)
        self.assertEqual(self.post(self.teacher, [{"learner_id": lid, "status": "PRESENT", "reason": "SICK"}]).status_code, 400)
        self.assertEqual(self.post(self.teacher, [{"learner_id": lid, "status": "ABSENT"}, {"learner_id": lid, "status": "LATE"}]).status_code, 400)
        self.assertEqual(self.post(self.teacher, "nope").status_code, 400)
        self.assertEqual(self.post(self.teacher, [], stream="<script>").status_code, 400)

    def test_class_list_follows_role(self):
        t = client_for(self.teacher, self.a).get("/api/v1/attendance/classes/").json()["results"]
        self.assertEqual(t, [{"grade": "Grade 8", "stream": "East", "learners": 3}])
        learner(self.a, 20, grade="Grade 5", stream="West")
        p = client_for(self.principal, self.a).get("/api/v1/attendance/classes/").json()["results"]
        self.assertEqual([(x["grade"], x["stream"]) for x in p], [("Grade 5", "West"), ("Grade 8", "East")])

    def test_expired_subscription_blocks_roll_call(self):
        SchoolTenant.objects.filter(pk=self.a.pk).update(paid_until=timezone.now() - dt.timedelta(minutes=1))
        r = self.post(self.teacher, [])
        self.assertEqual(r.status_code, 403)
        self.assertIn("subscription", r.json()["detail"].lower())


@override_settings(SMS_BACKEND="simulate")
class SmsAlertTests(AttendanceTests):
    def test_absent_learner_gets_one_alert_only(self):
        r = self.post(self.teacher, [{"learner_id": str(self.l2.id), "status": "ABSENT", "reason": "SICK"}])
        self.assertEqual(r.json()["sms_queued"], 1)
        sms = SmsOutbox.objects.get()
        self.assertEqual(sms.status, "SIMULATED")
        self.assertEqual(sms.msisdn, "+254712345678")
        self.assertIn("Learner", sms.message)
        self.assertNotIn(self.l2.admission_number, sms.message)  # no ID numbers in the text
        self.post(self.teacher, [{"learner_id": str(self.l2.id), "status": "ABSENT", "reason": "FAMILY"}])
        self.assertEqual(SmsOutbox.objects.count(), 1)  # resubmitting does not text the parent again

    def test_late_excused_and_present_send_nothing(self):
        self.post(self.teacher, [{"learner_id": str(self.l1.id), "status": "LATE"},
                                 {"learner_id": str(self.l2.id), "status": "EXCUSED", "reason": "SICK"}])
        self.assertEqual(SmsOutbox.objects.count(), 0)

    def test_backdated_correction_sends_nothing(self):
        old = (timezone.localdate() - dt.timedelta(days=2)).isoformat()
        r = self.post(self.teacher, [{"learner_id": str(self.l1.id), "status": "ABSENT"}], date=old)
        self.assertEqual(r.json()["sms_queued"], 0)

    @override_settings(SMS_BACKEND="off")
    def test_backend_off_sends_nothing(self):
        r = self.post(self.teacher, [{"learner_id": str(self.l1.id), "status": "ABSENT"}])
        self.assertEqual(r.json()["sms_queued"], 0)
        self.assertEqual(SmsOutbox.objects.count(), 0)