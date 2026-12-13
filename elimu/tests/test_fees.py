import datetime as dt

from django.test import TestCase
from django.utils import timezone

from elimu.audit import log_event  # noqa: F401  (ensures the audit module imports cleanly)
from elimu.models import AuditLog, FeeItem, FeePayment, LearnerProfile, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class FeeBase(TestCase):
    def setUp(self):
        self.year = timezone.localdate().year
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.bursar = make_user("bursar"); make_member(self.bursar, self.a, TM.Role.BURSAR)
        self.principal = make_user("head"); make_member(self.principal, self.a, TM.Role.PRINCIPAL)
        self.teacher = make_user("tch"); make_member(self.teacher, self.a, TM.Role.TEACHER)
        self.parent = make_user("par"); make_member(self.parent, self.a, TM.Role.PARENT)
        self.l1, self.l2 = learner(self.a, 1), learner(self.a, 2)
        self.foreign = learner(self.b, 90)
        self.c = client_for(self.bursar, self.a)
        # tuition 10000 compulsory, transport 2000 optional
        self.item("Tuition", 10000, False)
        self.transport = self.item("Transport", 2000, True)

    def item(self, name, amount, optional):
        r = self.c.post("/api/v1/fees/items/", {"grade": "Grade 8", "name": name, "amount": amount, "optional": optional,
                                                "term": 3, "year": self.year}, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        return r.json()["id"]

    def pay(self, lid, amount, source="MPESA", reference="TL94K82MPQ", client=None, **over):
        body = {"learner_id": str(lid), "term": 3, "year": self.year, "amount": amount, "source": source, "reference": reference, **over}
        return (client or self.c).post("/api/v1/fees/payments/", body, format="json")

    def ledger(self, client=None):
        return (client or self.c).get(f"/api/v1/fees/ledger/?grade=Grade 8&term=3&year={self.year}").json()

    def row(self, adm):
        return next(r for r in self.ledger()["rows"] if r["admission_number"] == adm)


class FeeTests(FeeBase):
    def test_only_bursar_and_principal(self):
        for u in (self.teacher, self.parent):
            self.assertEqual(client_for(u, self.a).get(f"/api/v1/fees/ledger/?grade=Grade 8&term=3&year={self.year}").status_code, 403)
        self.assertEqual(self.ledger(client_for(self.principal, self.a))["totals"]["charged"], 20000.0)

    def test_compulsory_charged_and_optional_only_when_opted_in(self):
        self.assertEqual(self.row(self.l1.admission_number)["charged"], 10000.0)
        r = self.c.post("/api/v1/fees/optin/", {"learner_id": str(self.l1.id), "term": 3, "year": self.year, "fee_item_ids": [self.transport]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.row(self.l1.admission_number)["charged"], 12000.0)
        self.assertEqual(self.row(self.l2.admission_number)["charged"], 10000.0)
        self.c.post("/api/v1/fees/optin/", {"learner_id": str(self.l1.id), "term": 3, "year": self.year, "fee_item_ids": []}, format="json")
        self.assertEqual(self.row(self.l1.admission_number)["charged"], 10000.0)

    def test_payments_reduce_balance_and_sponsors_are_separate(self):
        self.assertEqual(self.pay(self.l1.id, 4000).status_code, 201)
        self.assertEqual(self.pay(self.l1.id, 3000, source="CDF", reference="CDF-2026-001").status_code, 201)
        row = self.row(self.l1.admission_number)
        self.assertEqual((row["paid"], row["sponsored"], row["balance"]), (4000.0, 3000.0, 3000.0))
        self.assertEqual(self.ledger()["collected_pct"], 35.0)   # 7000 of 20000

    def test_validation(self):
        self.assertEqual(self.pay(self.l1.id, 100, reference="bad").status_code, 400)               # M-Pesa code shape
        self.assertEqual(self.pay(self.l1.id, 0).status_code, 400)
        self.assertEqual(self.pay(self.l1.id, -5).status_code, 400)
        self.assertEqual(self.pay(self.l1.id, 10.005).status_code, 400)
        self.assertEqual(self.pay(self.l1.id, 20000).status_code, 400)                              # more than owed
        self.assertEqual(self.pay(self.l1.id, 100, source="BANK", reference="").status_code, 400)   # bank needs a slip number
        self.assertEqual(self.pay(self.l1.id, 100, source="CASH", reference="").status_code, 201)   # cash may have none
        self.assertEqual(self.pay(self.l1.id, 100, source="XX").status_code, 400)
        self.assertEqual(self.pay(self.foreign.id, 100).status_code, 404)                           # other school's learner
        self.assertEqual(self.pay("not-a-uuid", 100).status_code, 404)
        self.assertEqual(self.pay(self.l1.id, 100, received_on=(timezone.localdate() + dt.timedelta(days=2)).isoformat()).status_code, 400)

    def test_same_mpesa_code_cannot_be_used_twice(self):
        self.assertEqual(self.pay(self.l1.id, 500).status_code, 201)
        r = self.pay(self.l2.id, 500, reference="tl94k82mpq")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(FeePayment.objects.count(), 1)

    def test_reversal_restores_balance_and_frees_code(self):
        pid = self.pay(self.l1.id, 4000).json()["id"]
        self.assertEqual(self.c.post(f"/api/v1/fees/payments/{pid}/reverse/", {"reason": "x"}, format="json").status_code, 400)
        self.assertEqual(self.c.post(f"/api/v1/fees/payments/{pid}/reverse/", {"reason": "Wrong learner"}, format="json").status_code, 200)
        self.assertEqual(self.row(self.l1.admission_number)["balance"], 10000.0)
        self.assertEqual(self.c.post(f"/api/v1/fees/payments/{pid}/reverse/", {"reason": "Again please"}, format="json").status_code, 400)
        self.assertEqual(FeePayment.objects.count(), 2)                       # nothing deleted
        self.assertTrue(AuditLog.objects.filter(action="FEE_PAYMENT_REVERSED").exists())
        st = self.c.get(f"/api/v1/fees/statement/?learner_id={self.l1.id}&term=3&year={self.year}").json()
        self.assertEqual(st["balance"], 10000.0)
        self.assertTrue(any(p["reversed"] for p in st["payments"]))

    def test_payments_cannot_be_edited_or_deleted(self):
        pid = self.pay(self.l1.id, 100).json()["id"]
        p = FeePayment.objects.get(pk=pid)
        p.amount_kes = 1
        with self.assertRaises(ValueError):
            p.save()
        with self.assertRaises(ValueError):
            p.delete()

    def test_fee_item_change_is_audited_and_other_school_unaffected(self):
        self.item("Tuition", 11000, False)
        self.assertEqual(FeeItem.objects.filter(tenant=self.a, name="Tuition").count(), 1)
        self.assertEqual(FeeItem.objects.get(tenant=self.a, name="Tuition").amount_kes, 11000)
        self.assertTrue(AuditLog.objects.filter(action="FEE_ITEM_SET").exists())
        other = client_for(make_member(make_user("b2"), self.b, TM.Role.BURSAR).user, self.b)
        self.assertEqual(other.get(f"/api/v1/fees/ledger/?grade=Grade 8&term=3&year={self.year}").json()["totals"]["charged"], 0.0)

    def test_analytics_fee_chart_for_principal_only(self):
        self.pay(self.l1.id, 4000)
        url = f"/api/v1/analytics/overview/?scope=GRADE&grade=Grade 8&term=3&year={self.year}"
        f = client_for(self.principal, self.a).get(url).json()["fees"]
        self.assertEqual(f["charged"], 20000.0)
        self.assertEqual(f["values"], [4000.0, 0.0, 0.0, 16000.0])
        self.assertEqual(f["collected_pct"], 20.0)
        hod = make_user("hod"); make_member(hod, self.a, TM.Role.HOD)
        self.assertIsNone(client_for(hod, self.a).get(url).json()["fees"])


class FeeItemChangeTests(FeeBase):
    """Edit and remove a fee item."""

    def test_edit_and_remove(self):
        tuition = FeeItem.objects.get(tenant=self.a, name="Tuition").id
        r = self.c.patch(f"/api/v1/fees/items/{tuition}/", {"name": "Tuition fee", "amount": "9000"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.row(self.l1.admission_number)["charged"], 9000.0)
        self.assertTrue(AuditLog.objects.filter(action="FEE_ITEM_EDITED").exists())
        self.assertEqual(self.c.delete(f"/api/v1/fees/items/{self.transport}/").status_code, 204)
        self.assertFalse(FeeItem.objects.filter(pk=self.transport).exists())
        self.assertTrue(AuditLog.objects.filter(action="FEE_ITEM_REMOVED").exists())

    def test_cannot_leave_a_learner_overpaid(self):
        self.pay(self.l1.id, 8000)
        tuition = FeeItem.objects.get(tenant=self.a, name="Tuition").id
        self.assertEqual(self.c.patch(f"/api/v1/fees/items/{tuition}/", {"amount": "5000"}, format="json").status_code, 400)
        self.assertEqual(self.c.delete(f"/api/v1/fees/items/{tuition}/").status_code, 400)
        self.assertEqual(FeeItem.objects.get(pk=tuition).amount_kes, 10000)      # nothing changed

    def test_other_school_and_other_roles(self):
        tuition = FeeItem.objects.get(tenant=self.a, name="Tuition").id
        other = client_for(make_member(make_user("b2"), self.b, TM.Role.BURSAR).user, self.b)
        self.assertEqual(other.delete(f"/api/v1/fees/items/{tuition}/").status_code, 404)
        self.assertEqual(client_for(self.teacher, self.a).delete(f"/api/v1/fees/items/{tuition}/").status_code, 403)
        self.assertEqual(self.c.patch(f"/api/v1/fees/items/{tuition}/", {"name": "Transport"}, format="json").status_code, 400)