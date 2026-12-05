import datetime as dt

from django.test import TestCase
from django.utils import timezone

from elimu.models import ClassAssignment, CompetencyRating, LearnerProfile, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class CompetencyTests(TestCase):
    def setUp(self):
        self.year = timezone.localdate().year
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.t8 = make_user("t8"); make_member(self.t8, self.a, TM.Role.TEACHER)
        self.t9 = make_user("t9"); make_member(self.t9, self.a, TM.Role.TEACHER)
        self.par = make_user("par"); make_member(self.par, self.a, TM.Role.PARENT)
        ClassAssignment.objects.create(tenant=self.a, user=self.t8, grade="Grade 8", stream="East")
        ClassAssignment.objects.create(tenant=self.a, user=self.t9, grade="Grade 9", stream="East")
        self.l1, self.l2 = learner(self.a, 1), learner(self.a, 2)
        self.foreign = learner(self.b, 90)

    def post(self, user, entries, **over):
        body = {"grade": "Grade 8", "stream": "East", "term": 3, "year": self.year, "entries": entries, **over}
        return client_for(user, self.a).post("/api/v1/competencies/", body, format="json")

    def test_class_teacher_rates_and_reads_back(self):
        r = self.post(self.t8, [{"learner_id": str(self.l1.id), "ratings": {"CRITICAL": "EE", "DIGITAL": "AE"}}])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["created"], 2)
        g = client_for(self.t8, self.a).get(f"/api/v1/competencies/?grade=Grade 8&stream=East&term=3&year={self.year}").json()
        row = next(x for x in g["rows"] if x["admission_number"] == self.l1.admission_number)
        self.assertEqual(row["ratings"], {"CRITICAL": "EE", "DIGITAL": "AE"})

    def test_change_and_clear(self):
        e = lambda ratings: [{"learner_id": str(self.l1.id), "ratings": ratings}]
        self.post(self.t8, e({"CRITICAL": "EE"}))
        r = self.post(self.t8, e({"CRITICAL": "BE"})).json()
        self.assertEqual((r["changed"], r["created"]), (1, 0))
        r = self.post(self.t8, e({"CRITICAL": None})).json()
        self.assertEqual(r["cleared"], 1)
        self.assertEqual(CompetencyRating.objects.count(), 0)

    def test_other_class_teacher_and_parent_refused(self):
        self.assertEqual(self.post(self.t9, []).status_code, 403)
        self.assertEqual(self.post(self.par, []).status_code, 403)

    def test_validation(self):
        lid = str(self.l1.id)
        self.assertEqual(self.post(self.t8, [{"learner_id": lid, "ratings": {"CRITICAL": "XX"}}]).status_code, 400)
        self.assertEqual(self.post(self.t8, [{"learner_id": lid, "ratings": {"MAGIC": "EE"}}]).status_code, 400)
        self.assertEqual(self.post(self.t8, [{"learner_id": str(self.foreign.id), "ratings": {"CRITICAL": "EE"}}]).status_code, 400)
        self.assertEqual(self.post(self.t8, [{"learner_id": lid, "ratings": {}}, {"learner_id": lid, "ratings": {}}]).status_code, 400)
        self.assertEqual(self.post(self.t8, [], term=7).status_code, 400)

    def test_classes_list_and_analytics_radar(self):
        self.assertEqual([c["grade"] for c in client_for(self.t8, self.a).get("/api/v1/competencies/classes/").json()["results"]], ["Grade 8"])
        self.post(self.t8, [{"learner_id": str(self.l1.id), "ratings": {"CRITICAL": "EE"}},
                            {"learner_id": str(self.l2.id), "ratings": {"CRITICAL": "ME"}}])
        r = client_for(self.t8, self.a).get(f"/api/v1/analytics/overview/?scope=GRADE&grade=Grade 8&term=3&year={self.year}").json()
        self.assertEqual(r["competencies"]["values"][0], 3.5)       # (4+3)/2
        self.assertIsNone(r["competencies"]["values"][1])           # nothing rated for Communication
        t9 = client_for(self.t9, self.a).get(f"/api/v1/analytics/overview/?scope=GRADE&grade=Grade 8&term=3&year={self.year}").json()
        self.assertIsNone(t9["competencies"])                        # another class's teacher sees nothing