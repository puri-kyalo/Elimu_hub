import datetime as dt
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from elimu.models import (AuditLog, FeeItem, FeePayment, FeeStkRequest, LearnerProfile, MpesaFeeReceipt, ParentLink, SchoolMpesaAccount,
                          TenantMembership as TM)

from .base import client_for, make_member, make_user, paid_tenant

YEAR = dt.date.today().year
SIM = dict(DEBUG=True, MPESA_SIMULATE=True, REQUIRE_OTP=False)


def learner(tenant, n, phone="+254712345678"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2014, 1, 1),
        grade="Grade 6", stream="East", guardian_name="G", guardian_phone=phone, kdpa_consent_signed=True)


@override_settings(**SIM)
class StkBase(TestCase):
    def setUp(self):
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.acct = SchoolMpesaAccount.objects.create(tenant=self.a, shortcode="600111", stk_consumer_key="k", stk_consumer_secret="s", stk_passkey="p")
        self.kid, self.other_kid = learner(self.a, 1), learner(self.a, 2)
        self.foreign = learner(self.b, 90)
        FeeItem.objects.create(tenant=self.a, grade="Grade 6", name="Tuition", amount_kes=10000, term=3, year=YEAR)
        self.bursar = make_user("burs"); make_member(self.bursar, self.a, TM.Role.BURSAR)
        self.teacher = make_user("tr"); make_member(self.teacher, self.a, TM.Role.TEACHER)
        self.parent = make_user("par"); make_member(self.parent, self.a, TM.Role.PARENT)
        self.parent2 = make_user("par2"); make_member(self.parent2, self.a, TM.Role.PARENT)
        ParentLink.objects.create(tenant=self.a, user=self.parent, learner=self.kid)
        ParentLink.objects.create(tenant=self.a, user=self.parent2, learner=self.other_kid)
        self.cb, self.cp = client_for(self.bursar, self.a), client_for(self.parent, self.a)

    def ask(self, client, learner_obj=None, amount=4000, **over):
        body = {"learner_id": str((learner_obj or self.kid).id), "term": 3, "year": YEAR, "amount": amount, "phone": "0712345678", **over}
        return client.post("/api/v1/fees/stk/", body, format="json")


@override_settings(**SIM)
class StkSimulatedTests(StkBase):
    def test_request_then_pay_records_one_payment(self):
        r = self.ask(self.cb)
        self.assertEqual(r.status_code, 202, r.content)
        rid = r.json()["id"]
        self.assertEqual(self.cb.get(f"/api/v1/fees/stk/{rid}/").json()["status"], "PENDING")
        self.assertEqual(self.cb.post(f"/api/v1/fees/stk/{rid}/simulate/", {"outcome": "pay"}, format="json").json()["status"], "PAID")
        self.cb.post(f"/api/v1/fees/stk/{rid}/simulate/", {"outcome": "pay"}, format="json")      # a second press changes nothing
        pays = FeePayment.objects.filter(tenant=self.a, learner=self.kid)
        self.assertEqual((pays.count(), pays.first().amount_kes, pays.first().source), (1, 4000, "MPESA"))
        self.assertTrue(AuditLog.objects.filter(action="FEE_STK_PAID").exists())

    def test_cancelled_request_records_nothing(self):
        rid = self.ask(self.cb).json()["id"]
        self.assertEqual(self.cb.post(f"/api/v1/fees/stk/{rid}/simulate/", {"outcome": "cancel"}, format="json").json()["status"], "FAILED")
        self.assertFalse(FeePayment.objects.exists())

    def test_parent_pays_only_for_their_own_child(self):
        self.assertEqual(self.ask(self.cp).status_code, 202)
        self.assertEqual(self.ask(self.cp, self.other_kid).status_code, 404)
        self.assertEqual(self.ask(self.cp, self.foreign).status_code, 404)

    def test_parent_cannot_see_someone_elses_request(self):
        rid = self.ask(self.cb).json()["id"]
        self.assertEqual(client_for(self.parent, self.a).get(f"/api/v1/fees/stk/{rid}/").status_code, 404)

    def test_teacher_refused_and_checks(self):
        cache.clear()
        self.assertEqual(self.ask(client_for(self.teacher, self.a)).status_code, 403)
        cache.clear()
        self.assertEqual(self.ask(self.cb, amount=10001).status_code, 400)         # more than the balance
        cache.clear()
        self.assertEqual(self.ask(self.cb, amount="12.5").status_code, 400)        # whole shillings only
        cache.clear()
        self.assertEqual(self.ask(self.cb, amount=0).status_code, 400)
        cache.clear()
        self.assertEqual(self.ask(self.cb, phone="12345").status_code, 400)
        self.assertEqual(self.ask(self.cb).status_code, 202)
        self.assertEqual(self.ask(self.cb).status_code, 400)                      # one waiting request at a time


@override_settings(DEBUG=False, MPESA_SIMULATE=False, REQUIRE_OTP=False, MPESA_VERIFY_WITH_QUERY=False, MPESA_CALLBACK_IPS=[])
class StkCallbackTests(StkBase):
    def make(self, amount=4000, term=3):
        return FeeStkRequest.objects.create(tenant=self.a, learner=self.kid, term=term, year=YEAR, amount_kes=amount, msisdn="254712345678",
                                            checkout_request_id="ws_CO_123", requested_by=self.bursar)

    def body(self, code=0, amount=4000, receipt="TL94K82MPQ", checkout="ws_CO_123"):
        cb = {"CheckoutRequestID": checkout, "ResultCode": code, "ResultDesc": "x"}
        if code == 0:
            cb["CallbackMetadata"] = {"Item": [{"Name": "Amount", "Value": amount}, {"Name": "MpesaReceiptNumber", "Value": receipt},
                                               {"Name": "TransactionDate", "Value": int(timezone.localtime().strftime("%Y%m%d%H%M%S"))}]}
        return {"Body": {"stkCallback": cb}}

    def post(self, body, token=None):
        return APIClient().post(f"/api/v1/fees/mpesa/stk-callback/{token or self.acct.token}/", body, format="json")

    def test_without_the_school_secret_nothing_happens(self):
        req = self.make()
        self.assertEqual(self.post(self.body(), token="nope").status_code, 403)
        req.refresh_from_db(); self.assertEqual(req.status, "PENDING")

    def test_paid_callback_records_once_in_the_chosen_term(self):
        req = self.make(term=3)
        self.assertEqual(self.post(self.body()).status_code, 200)
        self.assertEqual(self.post(self.body()).status_code, 200)                  # Safaricom may call twice
        req.refresh_from_db()
        self.assertEqual((req.status, req.receipt), ("PAID", "TL94K82MPQ"))
        self.assertEqual(FeePayment.objects.filter(tenant=self.a, learner=self.kid, term=3).count(), 1)

    def test_declined_callback_marks_failed(self):
        req = self.make()
        self.post(self.body(code=1032))
        req.refresh_from_db(); self.assertEqual(req.status, "FAILED")
        self.assertFalse(FeePayment.objects.exists())

    def test_a_plain_notice_that_arrived_first_is_placed_not_duplicated(self):
        req = self.make()
        MpesaFeeReceipt.objects.create(tenant=self.a, trans_id="TL94K82MPQ", amount_kes=4000, bill_ref="ADM-2026-00", paid_at=timezone.now(), status="UNMATCHED")
        self.post(self.body())
        req.refresh_from_db()
        self.assertEqual(req.status, "PAID")
        self.assertEqual(FeePayment.objects.filter(tenant=self.a, reference="TL94K82MPQ").count(), 1)

    def test_a_school_without_online_payment_gets_a_clear_message(self):
        self.acct.stk_passkey = ""; self.acct.save()
        r = self.ask(self.cb)
        self.assertEqual(r.status_code, 400)
        self.assertIn("not switched on", str(r.json()))


@override_settings(DEBUG=False, MPESA_SIMULATE=False, REQUIRE_OTP=False)
class StkInfoTests(StkBase):
    def test_what_a_school_offers(self):
        info = self.cp.get("/api/v1/fees/stk/info/").json()
        self.assertEqual((info["online"], info["mpesa"], info["number"]), (True, True, "600111"))
        self.acct.stk_passkey = ""; self.acct.save()                      # till known, but no online requests
        info = self.cp.get("/api/v1/fees/stk/info/").json()
        self.assertEqual((info["online"], info["mpesa"]), (False, True))
        self.acct.is_active = False; self.acct.save()                     # no M-Pesa at all: pay at the office
        info = self.cp.get("/api/v1/fees/stk/info/").json()
        self.assertEqual((info["online"], info["mpesa"], info["number"]), (False, False, ""))
        self.assertEqual(client_for(self.teacher, self.a).get("/api/v1/fees/stk/info/").status_code, 403)