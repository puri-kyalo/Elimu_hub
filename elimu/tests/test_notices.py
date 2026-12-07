import datetime as dt

from django.test import TestCase, override_settings

from elimu.models import LearnerProfile, Notice, ParentLink, SmsOutbox, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant


def learner(tenant, n, grade="Grade 6", phone="+254712345678"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2014, 1, 1),
        grade=grade, stream="East", guardian_name="G", guardian_phone=phone, kdpa_consent_signed=True)


@override_settings(SMS_BACKEND="simulate")
class NoticeTests(TestCase):
    def setUp(self):
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.p = make_user("head"); make_member(self.p, self.a, TM.Role.PRINCIPAL)
        self.t = make_user("tr"); make_member(self.t, self.a, TM.Role.TEACHER)
        self.par6 = make_user("par6"); make_member(self.par6, self.a, TM.Role.PARENT)
        self.par8 = make_user("par8"); make_member(self.par8, self.a, TM.Role.PARENT)
        self.l1 = learner(self.a, 1, "Grade 6", "+254711111111")
        self.l2 = learner(self.a, 2, "Grade 6", "+254711111111")  # sibling, same guardian phone
        self.l3 = learner(self.a, 3, "Grade 6", "+254722222222")
        self.l4 = learner(self.a, 4, "Grade 8", "+254733333333")
        ParentLink.objects.create(tenant=self.a, user=self.par6, learner=self.l1)
        ParentLink.objects.create(tenant=self.a, user=self.par8, learner=self.l4)

    def post(self, user=None, **over):
        body = {"title": "Trip day", "body": "Bring packed lunch", "grade": "Grade 6", **over}
        return client_for(user or self.p, self.a).post("/api/v1/notices/", body, format="json")

    def test_principal_posts_teacher_cannot(self):
        self.assertEqual(self.post().status_code, 201)
        self.assertEqual(self.post(self.t).status_code, 403)
        self.assertEqual(self.post(self.par6).status_code, 403)

    def test_parent_sees_own_grade_and_whole_school_only(self):
        self.post(); self.post(title="School closes", grade="")
        self.post(title="G8 exam", grade="Grade 8")
        titles6 = {n["title"] for n in client_for(self.par6, self.a).get("/api/v1/notices/").json()["results"]}
        titles8 = {n["title"] for n in client_for(self.par8, self.a).get("/api/v1/notices/").json()["results"]}
        self.assertEqual(titles6, {"Trip day", "School closes"})
        self.assertEqual(titles8, {"School closes", "G8 exam"})

    def test_parent_does_not_see_sms_details(self):
        self.post(send_sms=True, sms_text="Trip Sat / Safari Jumamosi")
        row = client_for(self.par6, self.a).get("/api/v1/notices/").json()["results"][0]
        self.assertNotIn("sms", row)

    def test_other_school_cannot_see(self):
        self.post()
        other = make_user("otherhead"); make_member(other, self.b, TM.Role.PRINCIPAL)
        self.assertEqual(client_for(other, self.b).get("/api/v1/notices/").json()["results"], [])

    def test_sms_one_per_guardian_phone(self):
        r = self.post(send_sms=True, sms_text="Trip Sat / Safari Jumamosi")
        self.assertEqual(r.json()["sms_queued"], 2)  # 3 Grade 6 learners, two share one phone; Grade 8 not included
        self.assertEqual(SmsOutbox.objects.filter(kind="CIRCULAR").count(), 2)

    def test_whole_school_sms_and_same_day_second_notice(self):
        self.assertEqual(self.post(grade="", send_sms=True, sms_text="Closing early").json()["sms_queued"], 3)
        self.assertEqual(self.post(grade="", send_sms=True, sms_text="Another note").json()["sms_queued"], 3)

    def test_sms_validation_and_daily_cap(self):
        self.assertEqual(self.post(send_sms=True, sms_text="").status_code, 400)
        for i in range(5):
            self.assertEqual(self.post(send_sms=True, sms_text=f"Message {i} text").status_code, 201)
        self.assertEqual(self.post(send_sms=True, sms_text="One too many").status_code, 400)

    @override_settings(SMS_BACKEND="off")
    def test_sms_refused_when_switched_off_but_notice_without_sms_ok(self):
        self.assertEqual(self.post(send_sms=True, sms_text="Hello parents").status_code, 400)
        self.assertEqual(self.post().status_code, 201)

    def test_validation(self):
        self.assertEqual(self.post(title="x").status_code, 400)
        self.assertEqual(self.post(grade="Grade 99").status_code, 400)
        self.assertEqual(self.post(event_date="soon").status_code, 400)

    def test_remove_keeps_sms_log(self):
        nid = self.post(send_sms=True, sms_text="Trip Sat / Safari").json()["id"]
        self.assertEqual(client_for(self.t, self.a).delete(f"/api/v1/notices/{nid}/").status_code, 403)
        self.assertEqual(client_for(self.p, self.a).delete(f"/api/v1/notices/{nid}/").status_code, 204)
        self.assertEqual(Notice.objects.count(), 0)
        self.assertEqual(SmsOutbox.objects.filter(kind="CIRCULAR").count(), 2)