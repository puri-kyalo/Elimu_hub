import datetime as dt

from django.test import TestCase

from elimu.models import (LearnerLink, LearnerProfile, Notice, PasswordFlag, Subject, SubjectAssignment, TenantMembership as TM, TimetableSlot)

from .base import client_for, make_member, make_user, paid_tenant


def learner(tenant, n, grade="Grade 6", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Amina Wanjiru {n}", date_of_birth=dt.date(2014, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class PeriodTimeTests(TestCase):
    def setUp(self):
        self.a = paid_tenant(name="A", knec_code="A1")
        self.p = make_user("head"); make_member(self.p, self.a, TM.Role.PRINCIPAL)
        self.h = make_user("hod"); make_member(self.h, self.a, TM.Role.HOD)

    def put(self, user, times):
        return client_for(user, self.a).put("/api/v1/timetable/period-times/", {"times": times}, format="json")

    def test_principal_sets_and_everyone_sees(self):
        r = self.put(self.p, [{"period": 1, "start": "08:00", "end": "08:40"}, {"period": 2, "start": "08:40", "end": "09:20"}])
        self.assertEqual(r.status_code, 200)
        o = client_for(self.h, self.a).get("/api/v1/timetable/options/").json()
        self.assertEqual(o["period_times"]["2"], ["08:40", "09:20"])
        self.assertTrue(client_for(self.p, self.a).get("/api/v1/timetable/options/").json()["can_set_times"])
        self.assertFalse(o["can_set_times"])

    def test_hod_cannot_set(self):
        self.assertEqual(self.put(self.h, [{"period": 1, "start": "08:00", "end": "08:40"}]).status_code, 403)

    def test_bad_times_refused(self):
        self.assertEqual(self.put(self.p, [{"period": 1, "start": "09:00", "end": "08:00"}]).status_code, 400)
        self.assertEqual(self.put(self.p, [{"period": 1, "start": "08:00", "end": "08:40"}, {"period": 2, "start": "08:30", "end": "09:00"}]).status_code, 400)
        self.assertEqual(self.put(self.p, [{"period": 1, "start": "x", "end": "08:40"}]).status_code, 400)
        self.assertEqual(self.put(self.p, [{"period": 1, "start": "08:00", "end": "08:40"}, {"period": 1, "start": "09:00", "end": "09:40"}]).status_code, 400)

    def test_saving_replaces_the_old_set(self):
        self.put(self.p, [{"period": 1, "start": "08:00", "end": "08:40"}, {"period": 2, "start": "08:40", "end": "09:20"}])
        self.put(self.p, [{"period": 1, "start": "07:50", "end": "08:30"}])
        self.assertEqual(client_for(self.p, self.a).get("/api/v1/timetable/options/").json()["period_times"], {"1": ["07:50", "08:30"]})


class LearnerLoginTests(TestCase):
    def setUp(self):
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.p = make_user("head"); make_member(self.p, self.a, TM.Role.PRINCIPAL)
        self.t = make_user("tr"); make_member(self.t, self.a, TM.Role.TEACHER)
        self.kid = learner(self.a, 1); self.kid_w = learner(self.a, 2, stream="West"); self.kid8 = learner(self.a, 3, "Grade 8")
        self.math = Subject.objects.create(tenant=self.a, name="Maths")
        SubjectAssignment.objects.create(tenant=self.a, user=self.t, subject=self.math, grade="Grade 6", stream="East")

    def create(self, **over):
        body = {"admission_number": self.kid.admission_number, **over}
        return client_for(self.p, self.a).post("/api/v1/principal/manage/learner-accounts/", body, format="json")

    def test_principal_creates_login_with_forced_change(self):
        r = self.create()
        self.assertEqual(r.status_code, 201)
        u = r.json()["username"]
        self.assertEqual(u, "adm-2026-0001")
        self.assertTrue(PasswordFlag.objects.get(user__username=u).must_change)
        self.assertEqual(LearnerLink.objects.get(user__username=u).learner, self.kid)

    def test_second_login_for_same_learner_or_taken_username_refused(self):
        self.create()
        self.assertEqual(self.create().status_code, 400)
        self.assertEqual(self.create(admission_number=self.kid_w.admission_number, username="adm-2026-0001").status_code, 400)

    def test_teacher_cannot_create(self):
        r = client_for(self.t, self.a).post("/api/v1/principal/manage/learner-accounts/", {"admission_number": self.kid.admission_number}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_other_schools_learner_not_found(self):
        other = learner(self.b, 90)
        self.assertEqual(self.create(admission_number=other.admission_number).status_code, 400)

    def _login_as_learner(self):
        u = self.create().json()["username"]
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.get(username=u)
        PasswordFlag.objects.filter(user=user).update(must_change=False)
        return client_for(user, self.a)

    def test_learner_sees_own_class_only(self):
        TimetableSlot.objects.create(tenant=self.a, grade="Grade 6", stream="East", day=1, period=1, subject=self.math, teacher=self.t)
        TimetableSlot.objects.create(tenant=self.a, grade="Grade 6", stream="West", day=1, period=1, subject=self.math, teacher=self.p)
        c = self._login_as_learner()
        me = c.get("/api/v1/learner/me/").json()
        self.assertEqual((me["grade"], me["stream"]), ("Grade 6", "East"))
        self.assertEqual(len(c.get("/api/v1/timetable/class/?grade=Grade 6&stream=East").json()["slots"]), 1)
        self.assertEqual(c.get("/api/v1/timetable/class/?grade=Grade 6&stream=West").status_code, 404)
        self.assertEqual(c.get("/api/v1/timetable/mine/").status_code, 403)
        self.assertEqual(c.post("/api/v1/timetable/slot/", {}, format="json").status_code, 403)

    def test_learner_notices_by_grade(self):
        for title, g in (("Whole", ""), ("G6", "Grade 6"), ("G8", "Grade 8")):
            Notice.objects.create(tenant=self.a, title=title, body="text here", grade=g, posted_by=self.p)
        titles = {n["title"] for n in self._login_as_learner().get("/api/v1/notices/").json()["results"]}
        self.assertEqual(titles, {"Whole", "G6"})

    def test_learner_without_link_gets_404_and_staff_unaffected(self):
        u = make_user("loose"); make_member(u, self.a, TM.Role.LEARNER)
        self.assertEqual(client_for(u, self.a).get("/api/v1/learner/me/").status_code, 404)
        self.assertEqual(client_for(self.t, self.a).get("/api/v1/learner/me/").status_code, 404)

    def test_setup_lists_learner_accounts(self):
        self.create()
        d = client_for(self.p, self.a).get("/api/v1/principal/manage/setup/").json()
        self.assertEqual(d["learner_accounts"][0]["admission_number"], self.kid.admission_number)


class LearnerResultsAndFeesTests(TestCase):
    def setUp(self):
        from elimu.models import FeeItem
        self.a = paid_tenant(name="A", knec_code="A1")
        self.p = make_user("head"); make_member(self.p, self.a, TM.Role.PRINCIPAL)
        self.kid, self.other = learner(self.a, 1), learner(self.a, 2)
        self.year = dt.date.today().year
        FeeItem.objects.create(tenant=self.a, grade="Grade 6", name="Tuition", amount_kes=10000, term=3, year=self.year)
        u = client_for(self.p, self.a).post("/api/v1/principal/manage/learner-accounts/", {"admission_number": self.kid.admission_number}, format="json").json()["username"]
        from django.contrib.auth import get_user_model
        self.user = get_user_model().objects.get(username=u)
        PasswordFlag.objects.filter(user=self.user).update(must_change=False)
        self.c = client_for(self.user, self.a)

    def test_learner_reads_own_fee_balance_and_report(self):
        f = self.c.get(f"/api/v1/parent/fees/?learner_id={self.kid.id}&term=3&year={self.year}")
        self.assertEqual(f.status_code, 200)
        self.assertEqual(f.json()["terms"][0]["balance"], 10000)
        r = self.c.get(f"/api/v1/parent/report/?learner_id={self.kid.id}&term=3&year={self.year}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["learner"]["admission_number"], self.kid.admission_number)

    def test_learner_cannot_read_a_classmate(self):
        self.assertEqual(self.c.get(f"/api/v1/parent/fees/?learner_id={self.other.id}&term=3&year={self.year}").status_code, 404)
        self.assertEqual(self.c.get(f"/api/v1/parent/report/?learner_id={self.other.id}&term=3&year={self.year}").status_code, 404)
        self.assertEqual(self.c.get("/api/v1/parent/fees/?learner_id=not-a-uuid&term=3").status_code, 404)

    def test_learner_id_is_returned_for_the_page(self):
        self.assertEqual(self.c.get("/api/v1/learner/me/").json()["learner_id"], str(self.kid.id))