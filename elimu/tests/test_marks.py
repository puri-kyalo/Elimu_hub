import datetime as dt
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from elimu.grading import cbc_level
from elimu.models import Assessment, AuditLog, LearnerProfile, Mark, Subject, SubjectAssignment, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant

ENTRY = "/api/v1/marks/entry/"


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class GradingTests(TestCase):
    def test_bands(self):
        self.assertEqual(cbc_level(90, 100, "Grade 8")["level"], "EE1")
        self.assertEqual(cbc_level(89, 100, "Grade 8")["level"], "EE2")
        self.assertEqual(cbc_level(10, 100, "Grade 12")["level"], "BE2")
        self.assertEqual(cbc_level(75, 100, "Grade 4")["level"], "EE")
        self.assertEqual(cbc_level(34, 50, "Grade 8")["percent"], 68)


class MarksTests(TestCase):
    def setUp(self):
        self.a = paid_tenant(name="A", knec_code="A1")
        self.b = paid_tenant(name="B", knec_code="B1")
        self.math_teacher = make_user("math"); make_member(self.math_teacher, self.a, TM.Role.TEACHER)
        self.eng_teacher = make_user("eng"); make_member(self.eng_teacher, self.a, TM.Role.TEACHER)
        self.principal = make_user("p"); make_member(self.principal, self.a, TM.Role.PRINCIPAL)
        self.parent = make_user("par"); make_member(self.parent, self.a, TM.Role.PARENT)
        self.maths = Subject.objects.create(tenant=self.a, name="Mathematics")
        self.english = Subject.objects.create(tenant=self.a, name="English")
        self.other_school_subject = Subject.objects.create(tenant=self.b, name="Mathematics")
        SubjectAssignment.objects.create(tenant=self.a, user=self.math_teacher, subject=self.maths, grade="Grade 8", stream="East")
        SubjectAssignment.objects.create(tenant=self.a, user=self.eng_teacher, subject=self.english, grade="Grade 8", stream="East")
        self.l1, self.l2 = learner(self.a, 1), learner(self.a, 2)
        self.foreign = learner(self.b, 9)
        self.exam = Assessment.objects.create(tenant=self.a, subject=self.maths, grade="Grade 8", name="End Term", term=3, year=2026, out_of=50)

    def save(self, user, entries, assessment=None, stream="East"):
        body = {"assessment": (assessment or self.exam).id, "stream": stream, "entries": entries}
        return client_for(user, self.a).post(ENTRY, body, format="json")

    def test_only_the_assigned_subject_teacher_can_enter_marks(self):
        self.assertEqual(self.save(self.eng_teacher, []).status_code, 403)
        self.assertEqual(self.save(self.parent, []).status_code, 403)
        self.assertEqual(self.save(self.math_teacher, []).status_code, 200)
        self.assertEqual(self.save(self.principal, []).status_code, 200)

    def test_saving_marks_shows_level(self):
        r = self.save(self.math_teacher, [{"learner_id": str(self.l1.id), "score": "34"}, {"learner_id": str(self.l2.id), "score": "47.5"}])
        self.assertEqual(r.json()["created"], 2)
        rows = client_for(self.math_teacher, self.a).get(ENTRY + f"?assessment={self.exam.id}&stream=East").json()["rows"]
        got = {x["full_name"]: (x["score"], x["percent"], x["level"]) for x in rows}
        self.assertEqual(got["Learner 1"], ("34", 68, "ME1"))
        self.assertEqual(got["Learner 2"], ("47.5", 95, "EE1"))

    def test_correction_and_clearing_are_audited_in_place(self):
        self.save(self.math_teacher, [{"learner_id": str(self.l1.id), "score": "30"}])
        self.save(self.math_teacher, [{"learner_id": str(self.l1.id), "score": "35"}])
        self.assertEqual(Mark.objects.filter(learner=self.l1).count(), 1)
        self.assertEqual(Mark.objects.get(learner=self.l1).score, Decimal("35"))
        self.assertTrue(AuditLog.objects.filter(action="MARK_CORRECTED", object_id=self.l1.admission_number).exists())
        self.save(self.math_teacher, [{"learner_id": str(self.l1.id), "score": ""}])
        self.assertFalse(Mark.objects.filter(learner=self.l1).exists())

    def test_bad_marks_rejected(self):
        lid = str(self.l1.id)
        for bad in ("51", "-1", "abc", "12.345", "NaN", "Infinity"):
            self.assertEqual(self.save(self.math_teacher, [{"learner_id": lid, "score": bad}]).status_code, 400, bad)
        self.assertEqual(self.save(self.math_teacher, [{"learner_id": str(self.foreign.id), "score": "10"}]).status_code, 400)
        self.assertEqual(self.save(self.math_teacher, [{"learner_id": lid, "score": "1"}, {"learner_id": lid, "score": "2"}]).status_code, 400)
        self.assertFalse(Mark.objects.exists())

    def test_assessment_creation(self):
        c = client_for(self.math_teacher, self.a)
        body = {"subject_id": self.maths.id, "grade": "Grade 8", "name": "CAT 1", "term": 1, "year": 2026, "out_of": 30}
        self.assertEqual(c.post("/api/v1/marks/assessments/", body, format="json").status_code, 201)
        self.assertEqual(c.post("/api/v1/marks/assessments/", body, format="json").status_code, 400)  # duplicate
        self.assertEqual(c.post("/api/v1/marks/assessments/", {**body, "subject_id": self.english.id, "name": "x1x"}, format="json").status_code, 403)
        self.assertEqual(c.post("/api/v1/marks/assessments/", {**body, "name": "Zero", "out_of": 0}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/v1/marks/assessments/", {**body, "name": "Bad term", "term": 4}, format="json").status_code, 400)

    def test_cannot_use_another_schools_subject_or_assessment(self):
        foreign_exam = Assessment.objects.create(tenant=self.b, subject=self.other_school_subject, grade="Grade 8", name="B exam", term=1, year=2026, out_of=100)
        self.assertEqual(self.save(self.principal, [], assessment=foreign_exam).status_code, 400)
        body = {"subject_id": self.other_school_subject.id, "grade": "Grade 8", "name": "Sneaky", "term": 1, "year": 2026, "out_of": 10}
        self.assertEqual(client_for(self.principal, self.a).post("/api/v1/marks/assessments/", body, format="json").status_code, 403)

    def test_class_list_follows_role(self):
        t = client_for(self.math_teacher, self.a).get("/api/v1/marks/classes/").json()["results"]
        self.assertEqual([(x["subject"], x["grade"], x["stream"]) for x in t], [("Mathematics", "Grade 8", "East")])
        p = client_for(self.principal, self.a).get("/api/v1/marks/classes/").json()["results"]
        self.assertEqual({x["subject"] for x in p}, {"Mathematics", "English"})