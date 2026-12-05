import datetime as dt
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from elimu.models import (Assessment, ClassAssignment, FeeItem, FeePayment, LearnerProfile, Mark, ParentLink, Subject,
                          TenantMembership as TM)
from elimu.reports import term_report

from .base import client_for, make_member, make_user, paid_tenant


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class ReportTests(TestCase):
    def setUp(self):
        self.year = timezone.localdate().year
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.l1, self.l2, self.l3 = learner(self.a, 1), learner(self.a, 2), learner(self.a, 3)
        self.maths = Subject.objects.create(tenant=self.a, name="Mathematics")
        self.eng = Subject.objects.create(tenant=self.a, name="English")
        mk = lambda s, name, w, out=50: Assessment.objects.create(tenant=self.a, subject=s, grade="Grade 8", name=name, term=3,
                                                                 year=self.year, out_of=out, kind="CAT", weight=w)
        self.cat, self.exam = mk(self.maths, "CAT 1", 40), mk(self.maths, "End term", 60, out=100)
        self.e1 = mk(self.eng, "Quiz", 0)
        put = lambda a, l, s: Mark.objects.create(tenant=self.a, assessment=a, learner=l, score=Decimal(s))
        put(self.cat, self.l1, 40); put(self.exam, self.l1, 50)       # 80% and 50% -> 0.4*80 + 0.6*50 = 62
        put(self.cat, self.l2, 25)                                    # only the CAT sat: 50%, incomplete
        put(self.e1, self.l1, 25)                                     # English: 50% plain average
        put(self.cat, self.l3, 50); put(self.exam, self.l3, 100)      # 100%

    def test_weighted_subject_score_and_overall(self):
        rep = term_report(self.a.id, "Grade 8", "East", 3, self.year)
        r1 = next(r for r in rep["rows"] if r["admission_number"] == self.l1.admission_number)
        self.assertEqual(r1["scores"]["Mathematics"]["percent"], 62.0)
        self.assertEqual(r1["scores"]["Mathematics"]["basis"], "weighted")
        self.assertTrue(r1["scores"]["Mathematics"]["complete"])
        self.assertEqual(r1["scores"]["English"]["basis"], "average")
        self.assertEqual(r1["overall"]["percent"], 56.0)              # (62 + 50) / 2
        self.assertEqual(r1["overall"]["level"], "ME2")               # 56% is ME2 (41-57) in the eight-level scale used from Grade 7

    def test_missing_assessment_is_flagged_and_weights_renormalised(self):
        rep = term_report(self.a.id, "Grade 8", "East", 3, self.year)
        r2 = next(r for r in rep["rows"] if r["admission_number"] == self.l2.admission_number)
        self.assertEqual(r2["scores"]["Mathematics"]["percent"], 50.0)
        self.assertFalse(r2["scores"]["Mathematics"]["complete"])

    def test_positions_and_ties(self):
        rep = term_report(self.a.id, "Grade 8", "East", 3, self.year)
        pos = {r["admission_number"]: r["position"] for r in rep["rows"]}
        self.assertEqual(pos[self.l3.admission_number], 1)
        self.assertEqual(pos[self.l1.admission_number], 2)
        self.assertEqual(pos[self.l2.admission_number], 3)

    def test_learner_without_marks_has_no_overall(self):
        l4 = learner(self.a, 4)
        r = next(r for r in term_report(self.a.id, "Grade 8", "East", 3, self.year)["rows"] if r["learner_id"] == str(l4.id))
        self.assertIsNone(r["overall"]); self.assertIsNone(r["position"])

    def test_staff_access_rules(self):
        url = f"/api/v1/marks/report/?grade=Grade 8&stream=East&term=3&year={self.year}"
        ct = make_user("ct"); make_member(ct, self.a, TM.Role.TEACHER)
        other = make_user("ot"); make_member(other, self.a, TM.Role.TEACHER)
        hod = make_user("hod"); make_member(hod, self.a, TM.Role.HOD)
        ClassAssignment.objects.create(tenant=self.a, user=ct, grade="Grade 8", stream="East")
        self.assertEqual(client_for(ct, self.a).get(url).status_code, 200)
        self.assertEqual(client_for(hod, self.a).get(url).status_code, 200)
        self.assertEqual(client_for(other, self.a).get(url).status_code, 403)


class ParentTests(TestCase):
    def setUp(self):
        self.year = timezone.localdate().year
        self.a = paid_tenant(name="A", knec_code="A1")
        self.mum = make_user("mum"); make_member(self.mum, self.a, TM.Role.PARENT)
        self.other = make_user("other"); make_member(self.other, self.a, TM.Role.PARENT)
        self.kid, self.stranger = learner(self.a, 1), learner(self.a, 2)
        ParentLink.objects.create(tenant=self.a, user=self.mum, learner=self.kid, relationship="Mother")
        FeeItem.objects.create(tenant=self.a, name="Tuition", grade="Grade 8", term=3, year=self.year, amount_kes=10000)
        FeeItem.objects.create(tenant=self.a, name="Transport", grade="Grade 8", term=3, year=self.year, amount_kes=2000, optional=True)
        self.pay = FeePayment.objects.create(tenant=self.a, learner=self.kid, term=3, year=self.year, amount_kes=4000, source="MPESA",
                                             reference="TL94K82MPQ", received_on=timezone.localdate())
        FeePayment.objects.create(tenant=self.a, learner=self.stranger, term=3, year=self.year, amount_kes=500, source="CASH",
                                  received_on=timezone.localdate())
        self.c = client_for(self.mum, self.a)

    def fees(self, lid, client=None):
        return (client or self.c).get(f"/api/v1/parent/fees/?learner_id={lid}&term=3&year={self.year}")

    def test_parent_sees_own_child_fees_without_staff_details(self):
        r = self.fees(self.kid.id)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual([i["name"] for i in d["items"]], ["Tuition"])          # optional item not taken is hidden
        self.assertEqual(d["terms"], [{"term": 3, "charged": 10000.0, "paid": 4000.0, "balance": 6000.0}])
        self.assertEqual(d["payments"][0]["reference"], "TL94K82MPQ")
        self.assertNotIn("by", d["payments"][0]); self.assertNotIn("recorded_by", d["payments"][0])

    def test_parent_cannot_see_someone_elses_child(self):
        self.assertEqual(self.fees(self.stranger.id).status_code, 404)
        self.assertEqual(self.fees("not-a-uuid").status_code, 404)
        self.assertEqual(self.fees(self.kid.id, client_for(self.other, self.a)).status_code, 404)

    def test_children_list_and_report_for_linked_child_only(self):
        kids = self.c.get("/api/v1/parent/children/").json()["results"]
        self.assertEqual([k["admission_number"] for k in kids], [self.kid.admission_number])
        self.assertEqual(self.c.get(f"/api/v1/parent/report/?learner_id={self.kid.id}&term=3&year={self.year}").status_code, 200)
        self.assertEqual(self.c.get(f"/api/v1/parent/report/?learner_id={self.stranger.id}&term=3&year={self.year}").status_code, 404)

    def test_staff_and_parents_stay_apart(self):
        teacher = make_user("t"); make_member(teacher, self.a, TM.Role.TEACHER)
        self.assertEqual(self.fees(self.kid.id, client_for(teacher, self.a)).status_code, 403)
        self.assertEqual(self.c.get(f"/api/v1/fees/ledger/?grade=Grade 8&term=3&year={self.year}").status_code, 403)
        self.assertEqual(self.c.get(f"/api/v1/marks/report/?grade=Grade 8&stream=East&term=3&year={self.year}").status_code, 403)

    def test_link_needs_parent_membership_and_same_school(self):
        b = paid_tenant(name="B", knec_code="B1")
        with self.assertRaises(ValidationError):
            ParentLink(tenant=self.a, user=make_user("nobody"), learner=self.kid).full_clean()
        with self.assertRaises(ValidationError):
            ParentLink(tenant=b, user=self.mum, learner=self.kid).full_clean()