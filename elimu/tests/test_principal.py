import datetime as dt
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from elimu.audit import log_event
from elimu.models import (Assessment, AttendanceRecord, ClassAssignment, FeeItem, FeePayment, LearnerProfile, Mark, ParentLink, SmsOutbox,
                          Subject, TenantMembership as TM)

from .base import client_for, make_member, make_user, paid_tenant


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="Guardian", guardian_phone="+254712345678", kdpa_consent_signed=True)


class PrincipalBase(TestCase):
    def setUp(self):
        self.year = timezone.localdate().year
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.head = make_user("head"); make_member(self.head, self.a, TM.Role.PRINCIPAL)
        self.teacher = make_user("tch"); make_member(self.teacher, self.a, TM.Role.TEACHER)
        self.bursar = make_user("bur"); make_member(self.bursar, self.a, TM.Role.BURSAR)
        self.l1, self.l2 = learner(self.a, 1), learner(self.a, 2, stream="West")
        self.foreign = learner(self.b, 90)
        ClassAssignment.objects.create(tenant=self.a, user=self.teacher, grade="Grade 8", stream="East")
        AttendanceRecord.objects.create(tenant=self.a, learner=self.l1, date=timezone.localdate(), status="ABSENT")
        FeeItem.objects.create(tenant=self.a, name="Tuition", grade="Grade 8", term=3, year=self.year, amount_kes=10000)
        FeePayment.objects.create(tenant=self.a, learner=self.l1, term=3, year=self.year, amount_kes=4000, source="CASH", received_on=timezone.localdate())
        maths = Subject.objects.create(tenant=self.a, name="Maths")
        self.empty = Assessment.objects.create(tenant=self.a, subject=maths, grade="Grade 8", name="CAT 1", term=3, year=self.year, out_of=50, weight=30)
        SmsOutbox.objects.create(tenant=self.a, learner=self.l1, date=timezone.localdate(), msisdn="+254712345678", message="Absent today", status="SIMULATED")
        self.c = client_for(self.head, self.a)

    def get(self, name, **q):
        qs = "&".join(f"{k}={v}" for k, v in q.items())
        return self.c.get(f"/api/v1/principal/{name}/?{qs}")


class PrincipalTests(PrincipalBase):
    def test_only_the_principal(self):
        for u in (self.teacher, self.bursar):
            self.assertEqual(client_for(u, self.a).get("/api/v1/principal/overview/").status_code, 403)

    def test_overview_shows_the_whole_school(self):
        d = self.get("overview").json()
        self.assertEqual(d["people"]["learners"], 2)                       # the other school's learner is not counted
        self.assertEqual(d["roll_call"]["missing"], ["Grade 8 West"])      # East was submitted, West was not
        east = next(c for c in d["roll_call"]["classes"] if c["stream"] == "East")
        self.assertEqual((east["absent"], east["class_teacher"]), (1, "tch"))
        self.assertEqual(d["fees"]["charged"], 20000.0)
        self.assertEqual(d["fees"]["collected"], 4000.0)
        self.assertEqual(d["fees"]["top_balances"][0]["balance"], 10000.0)  # learner 2 owes the most
        self.assertEqual(d["marks"]["without_marks"][0]["name"], "CAT 1")
        self.assertEqual(d["marks"]["weights_not_100"][0]["total"], 30)
        self.assertEqual(d["sms"]["today"], {"SIMULATED": 1})
        self.assertEqual(d["people"]["learners_without_parent"], 2)
        self.assertTrue(d["school"]["active"])

    def test_staff_list_excludes_parents(self):
        make_member(make_user("mum"), self.a, TM.Role.PARENT)
        names = [r["username"] for r in self.get("staff").json()["results"]]
        self.assertIn("tch", names); self.assertNotIn("mum", names)
        t = next(r for r in self.get("staff").json()["results"] if r["username"] == "tch")
        self.assertEqual(t["class_teacher_of"], ["Grade 8 East"])

    def test_activity_is_school_scoped_and_redacted(self):
        log_event(action="FEE_PAYMENT_RECORDED", object_type="FeePayment", object_id="1", tenant_id=self.a.id, user=self.bursar,
                  metadata={"amount": "100", "guardian_phone": "+254700000000", "nested": {"nemis_upi": "X1"}})
        log_event(action="FEE_PAYMENT_RECORDED", object_type="FeePayment", object_id="2", tenant_id=self.b.id, metadata={})
        rows = self.get("activity", category="FEES").json()["results"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["who"], "bur")
        self.assertEqual(rows[0]["details"]["guardian_phone"], "hidden")
        self.assertEqual(rows[0]["details"]["nested"]["nemis_upi"], "hidden")
        self.assertEqual(rows[0]["details"]["amount"], "100")
        self.assertEqual(self.get("activity", category="NOPE").status_code, 400)

    def test_own_staff_logins_appear_but_other_schools_do_not(self):
        log_event(action="LOGIN_OK", object_type="User", user=self.teacher)
        outsider = make_user("outsider"); make_member(outsider, self.b, TM.Role.TEACHER)
        log_event(action="LOGIN_OK", object_type="User", user=outsider)
        who = [r["who"] for r in self.get("activity", category="SECURITY").json()["results"]]
        self.assertIn("tch", who); self.assertNotIn("outsider", who)

    def test_activity_paging(self):
        for i in range(5):
            log_event(action="ATTENDANCE_SUBMITTED", object_type="Class", object_id=str(i), tenant_id=self.a.id)
        first = self.get("activity", limit=2).json()
        self.assertEqual(len(first["results"]), 2)
        nxt = self.get("activity", limit=2, before=first["next_before"]).json()
        self.assertTrue(set(r["seq"] for r in first["results"]).isdisjoint(r["seq"] for r in nxt["results"]))

    def test_sms_log_hides_phone_numbers(self):
        row = self.get("sms").json()["results"][0]
        self.assertNotIn("msisdn", row)
        self.assertEqual(row["learner"], "Learner 1")

    def test_learners_list_masks_guardian_phone(self):
        rows = self.get("learners").json()["results"]
        self.assertEqual(len(rows), 2)
        self.assertNotIn("254712345678", str(rows))
        self.assertTrue(rows[0]["guardian_phone"].startswith("+254"))
        self.assertTrue(rows[0]["guardian_phone"].endswith("678"))
        self.assertEqual(len(self.get("learners", q="Learner 2").json()["results"]), 1)

    def test_learners_list_shows_gender_and_a_masked_nemis_upi(self):
        a = LearnerProfile.objects.filter(tenant=self.a).order_by("admission_number")
        first, second = a[0], a[1]
        first.gender, first.nemis_upi = "F", "UPI123456789"
        first.save(update_fields=["gender", "nemis_upi"])
        second.nemis_upi = "UPI-QUEUED-7"
        second.save(update_fields=["nemis_upi"])
        rows = {r["admission_number"]: r for r in self.get("learners").json()["results"]}
        r1, r2 = rows[first.admission_number], rows[second.admission_number]
        self.assertEqual(r1["gender"], "Female")
        self.assertNotEqual(r1["nemis_upi"], "UPI123456789")             # partly hidden, like the phone number
        self.assertTrue(r1["nemis_upi"].startswith("UP") and r1["nemis_upi"].endswith("89"))
        self.assertEqual(r2["nemis_upi"], "")                            # a queued placeholder is not shown as a real UPI
        self.assertEqual(r2["gender"], "")


class LearnerEditTests(PrincipalBase):
    """Setting gender and UPI by hand, one learner or a whole class."""

    def test_edit_one_learner(self):
        r = self.c.post(f"/api/v1/principal/learners/{self.l1.admission_number}/edit/", {"gender": "F", "nemis_upi": "UPI-998877"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.l1.refresh_from_db()
        self.assertEqual((self.l1.gender, self.l1.nemis_upi), ("F", "UPI-998877"))

    def test_bad_values_and_other_school_and_other_roles(self):
        url = f"/api/v1/principal/learners/{self.l1.admission_number}/edit/"
        self.assertEqual(self.c.post(url, {"gender": "X"}, format="json").status_code, 400)
        self.assertEqual(self.c.post(url, {"nemis_upi": "a b!"}, format="json").status_code, 400)
        self.assertEqual(self.c.post(f"/api/v1/principal/learners/{self.foreign.admission_number}/edit/", {"gender": "M"}, format="json").status_code, 400)
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.gender, "")
        t = client_for(self.teacher, self.a)
        self.assertEqual(t.post(url, {"gender": "M"}, format="json").status_code, 403)

    def test_class_gender_fills_only_blanks(self):
        extra = learner(self.a, 3)
        extra.gender = "M"; extra.save(update_fields=["gender"])
        r = self.c.post("/api/v1/principal/learners/class-gender/", {"grade": "Grade 8", "stream": "East", "gender": "F"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["updated"], 1)
        self.l1.refresh_from_db(); extra.refresh_from_db(); self.l2.refresh_from_db()
        self.assertEqual((self.l1.gender, extra.gender, self.l2.gender), ("F", "M", ""))