import datetime as dt
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from elimu.models import (Assessment, AttendanceRecord, LearnerProfile, Mark, Subject, SubjectAssignment,
                          TenantMembership as TM)

from .base import client_for, make_member, make_user, paid_tenant

URL = "/api/v1/analytics/overview/?scope=GRADE&grade=Grade 8&term=3&year=%d"


def learner(tenant, n, stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade="Grade 8", stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class AnalyticsBase(TestCase):
    def setUp(self):
        self.year = timezone.localdate().year
        self.a = paid_tenant(name="A", knec_code="A1")
        self.b = paid_tenant(name="B", knec_code="B1")
        self.maths_t = make_user("maths"); make_member(self.maths_t, self.a, TM.Role.TEACHER)
        self.hod = make_user("hod"); make_member(self.hod, self.a, TM.Role.HOD)
        self.parent = make_user("par"); make_member(self.parent, self.a, TM.Role.PARENT)
        self.maths = Subject.objects.create(tenant=self.a, name="Mathematics")
        self.eng = Subject.objects.create(tenant=self.a, name="English")
        SubjectAssignment.objects.create(tenant=self.a, user=self.maths_t, subject=self.maths, grade="Grade 8", stream="East")
        self.l1, self.l2 = learner(self.a, 1), learner(self.a, 2)
        mk = lambda subj, name, kind, w: Assessment.objects.create(tenant=self.a, subject=subj, grade="Grade 8", name=name, term=3,
                                                                  year=self.year, out_of=50, kind=kind, weight=w)
        self.m_exam, self.e_exam = mk(self.maths, "CAT 1", "CAT", 20), mk(self.eng, "CAT 1", "CAT", 20)
        Mark.objects.create(tenant=self.a, assessment=self.m_exam, learner=self.l1, score=Decimal("40"))   # 80%
        Mark.objects.create(tenant=self.a, assessment=self.m_exam, learner=self.l2, score=Decimal("30"))   # 60%
        Mark.objects.create(tenant=self.a, assessment=self.e_exam, learner=self.l1, score=Decimal("10"))   # 20%
        # another school's data must never leak in
        other_subj = Subject.objects.create(tenant=self.b, name="Mathematics")
        ob = Assessment.objects.create(tenant=self.b, subject=other_subj, grade="Grade 8", name="CAT 1", term=3, year=self.year, out_of=50)
        Mark.objects.create(tenant=self.b, assessment=ob, learner=learner(self.b, 90), score=Decimal("50"))

    def get(self, user, **extra):
        return client_for(user, self.a).get(URL % self.year + "".join(f"&{k}={v}" for k, v in extra.items()))


class AnalyticsTests(AnalyticsBase):
    def test_principal_style_view_sees_whole_school_numbers(self):
        r = self.get(self.hod).json()
        self.assertEqual(r["kpi"]["marks"], 3)
        self.assertEqual(r["kpi"]["mean"], 53.3)   # (80+60+20)/3
        self.assertEqual(r["kpi"]["level"], "ME")
        self.assertEqual(set(r["streams"]["subjects"]), {"Mathematics", "English"})
        self.assertEqual(r["kinds"]["labels"], ["CAT 1 (20%)"])

    def test_teacher_only_sees_own_subject_and_class(self):
        r = self.get(self.maths_t).json()
        self.assertEqual(r["kpi"]["marks"], 2)
        self.assertEqual(r["kpi"]["mean"], 70.0)
        self.assertEqual(r["streams"]["subjects"], ["Mathematics"])
        self.assertIsNone(r["store"])          # store sales are for principal and HOD

    def test_unassigned_teacher_sees_nothing(self):
        t = make_user("new"); make_member(t, self.a, TM.Role.TEACHER)
        self.assertEqual(self.get(t).json()["kpi"]["marks"], 0)

    def test_parents_are_refused(self):
        self.assertEqual(self.get(self.parent).status_code, 403)

    def test_bad_parameters_rejected(self):
        self.assertEqual(client_for(self.hod, self.a).get("/api/v1/analytics/overview/?scope=GRADE&grade=Grade%2099").status_code, 400)
        self.assertEqual(self.get(self.hod, term=9).status_code, 400)

    def test_attendance_scatter_and_rate(self):
        today = timezone.localdate()
        for day, st in ((today, "PRESENT"), (today - dt.timedelta(days=1), "ABSENT")):
            AttendanceRecord.objects.create(tenant=self.a, learner=self.l1, date=day, status=st)
        r = self.get(self.hod).json()
        self.assertEqual(r["kpi"]["attendance"], 50.0)
        self.assertEqual(r["scatter"], [{"x": 50.0, "y": 50.0}])  # learner 1: mean of 80 and 20

    def test_weights_cannot_exceed_100(self):
        c = client_for(self.maths_t, self.a)
        body = {"subject_id": self.maths.id, "grade": "Grade 8", "name": "End", "term": 3, "year": self.year, "out_of": 100, "kind": "ENDTERM", "weight": 90}
        self.assertEqual(c.post("/api/v1/marks/assessments/", body, format="json").status_code, 400)  # 20 used + 90
        self.assertEqual(c.post("/api/v1/marks/assessments/", {**body, "weight": 80}, format="json").status_code, 201)


class GenderAnalyticsTests(AnalyticsBase):
    def add(self, n, gender, score):
        l = learner(self.a, n)
        l.gender = gender; l.save(update_fields=["gender"])
        Mark.objects.create(tenant=self.a, assessment=self.m_exam, learner=l, score=Decimal(score))
        return l

    def test_girls_and_boys_means_per_subject_and_small_groups_are_hidden(self):
        for i, sc in enumerate(("45", "40", "35")):          # 90, 80, 70 -> girls average 80
            self.add(10 + i, "F", sc)
        for i, sc in enumerate(("25", "20", "15")):          # 50, 40, 30 -> boys average 40
            self.add(20 + i, "M", sc)
        g = self.get(self.hod).json()["gender"]
        girls, boys = g["series"]
        self.assertEqual((girls["gender"], girls["learners"], girls["mean"]), ("Girls", 3, 80.0))
        self.assertEqual((boys["gender"], boys["learners"], boys["mean"]), ("Boys", 3, 40.0))
        self.assertEqual(g["subjects"], ["Mathematics"])
        self.assertEqual(girls["values"], [80.0])
        self.assertEqual(g["unrecorded"], 2)                 # l1 and l2 have no gender recorded

    def test_a_group_smaller_than_three_learners_shows_no_figure(self):
        self.add(10, "F", "45"); self.add(11, "F", "40")      # only two girls
        for i in range(3):
            self.add(20 + i, "M", "25")
        girls, boys = self.get(self.hod).json()["gender"]["series"]
        self.assertTrue(girls["hidden"]); self.assertIsNone(girls["mean"]); self.assertEqual(girls["values"], [None])
        self.assertEqual(boys["mean"], 50.0)

    def test_teacher_sees_only_own_subject_and_never_other_schools(self):
        for i in range(3):
            self.add(10 + i, "F", "45")
        g = self.get(self.maths_t).json()["gender"]
        self.assertEqual(g["subjects"], ["Mathematics"])
        self.assertEqual(g["series"][0]["learners"], 3)

    def test_levels_and_grade_comparison(self):
        for i, sc in enumerate(("45", "40", "35")):          # 90, 80, 70 -> all Exceeding/Meeting
            self.add(10 + i, "F", sc)
        for i, sc in enumerate(("25", "20", "15")):          # 50, 40, 30
            self.add(20 + i, "M", sc)
        g = self.get(self.hod).json()["gender"]
        girls, boys = g["levels"]
        self.assertEqual(g["level_order"], ["EE", "ME", "AE", "BE"])
        self.assertEqual(round(sum(girls["percent"]), 1), 100.0)
        self.assertEqual(round(sum(boys["percent"]), 1), 100.0)
        self.assertGreater(girls["percent"][0], boys["percent"][0])   # more girls at the top level
        row = g["grades"][0]
        self.assertEqual((row["girls"], row["boys"], row["gap"]), (80.0, 40.0, 40.0))

    def test_small_groups_hidden_in_levels_and_grades(self):
        self.add(10, "F", "45"); self.add(11, "F", "40")
        for i in range(3):
            self.add(20 + i, "M", "25")
        g = self.get(self.hod).json()["gender"]
        self.assertTrue(g["levels"][0]["hidden"])
        self.assertEqual(g["levels"][0]["percent"], [None] * 4)
        self.assertIsNone(g["grades"][0]["girls"]); self.assertIsNone(g["grades"][0]["gap"])

    def test_parents_still_refused(self):
        self.assertEqual(self.get(self.parent).status_code, 403)