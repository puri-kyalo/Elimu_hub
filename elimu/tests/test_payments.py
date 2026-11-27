import json
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from elimu.models import PaymentIntent, Resource, ResourceEntitlement
from elimu.payments import reconcile

from .base import make_user

SAF_IP = "196.201.214.200"


def callback_body(checkout_id, code=0, amount=40, receipt="QGH7ABCD12"):
    items = [{"Name": "Amount", "Value": amount}, {"Name": "MpesaReceiptNumber", "Value": receipt}] if code == 0 else []
    return {"Body": {"stkCallback": {"CheckoutRequestID": checkout_id, "ResultCode": code,
                                     "CallbackMetadata": {"Item": items}}}}


@override_settings(MPESA_CALLBACK_SECRET="s3cret", MPESA_CALLBACK_IPS=[SAF_IP], MPESA_VERIFY_WITH_QUERY=False)
class MpesaReconciliationTests(TestCase):
    def setUp(self):
        self.user = make_user("learner")
        self.r1 = Resource.objects.create(code="R1", title="One", category="Notes", price_kes=Decimal("20"), file_path="r1.pdf")
        self.r2 = Resource.objects.create(code="R2", title="Two", category="Notes", price_kes=Decimal("20"), file_path="r2.pdf")
        self.intent = self.new_intent("CHK1", ["R1", "R2"], "40")
        self.url = "/api/v1/store/mpesa/callback/s3cret/"

    def new_intent(self, checkout, codes, amount):
        return PaymentIntent.objects.create(user=self.user, resource_codes=codes, amount_kes=Decimal(amount),
                                            msisdn="+254712345678", checkout_request_id=checkout)

    def post(self, body, ip=SAF_IP, url=None):
        return APIClient().post(url or self.url, json.dumps(body), content_type="application/json", REMOTE_ADDR=ip)

    # ---- authenticity -----------------------------------------------------------------------
    def test_wrong_secret_rejected(self):
        r = self.post(callback_body("CHK1"), url="/api/v1/store/mpesa/callback/wrong/")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(ResourceEntitlement.objects.count(), 0)

    def test_wrong_source_ip_rejected(self):
        self.assertEqual(self.post(callback_body("CHK1"), ip="8.8.8.8").status_code, 403)
        self.assertEqual(ResourceEntitlement.objects.count(), 0)

    def test_malformed_body_rejected(self):
        self.assertEqual(self.post({"nope": 1}).status_code, 400)

    # ---- grant rules ------------------------------------------------------------------------
    def test_valid_payment_unlocks_exactly_the_purchased_items(self):
        self.assertEqual(self.post(callback_body("CHK1")).status_code, 200)
        self.assertEqual(set(ResourceEntitlement.objects.values_list("resource_code", flat=True)), {"R1", "R2"})
        self.intent.refresh_from_db()
        self.assertEqual(self.intent.status, PaymentIntent.Status.PAID)

    def test_replayed_callback_is_idempotent(self):
        for _ in range(3):
            self.post(callback_body("CHK1"))
        self.assertEqual(ResourceEntitlement.objects.count(), 2)

    def test_underpayment_grants_nothing(self):
        self.post(callback_body("CHK1", amount=1))
        self.assertEqual(ResourceEntitlement.objects.count(), 0)
        self.intent.refresh_from_db()
        self.assertEqual(self.intent.status, PaymentIntent.Status.AMOUNT_MISMATCH)

    def test_failed_payment_grants_nothing(self):
        self.post(callback_body("CHK1", code=1032))
        self.assertEqual(ResourceEntitlement.objects.count(), 0)

    def test_unknown_checkout_id_grants_nothing(self):
        self.post(callback_body("DOES-NOT-EXIST"))
        self.assertEqual(ResourceEntitlement.objects.count(), 0)

    def test_same_receipt_cannot_pay_two_intents(self):
        self.post(callback_body("CHK1", receipt="QGH7ABCD12"))
        second = self.new_intent("CHK2", ["R1"], "20")
        out = reconcile(checkout_request_id="CHK2", result_code=0, amount=20, receipt="QGH7ABCD12")
        self.assertEqual(out, "DUPLICATE_RECEIPT")
        second.refresh_from_db()
        self.assertNotEqual(second.status, PaymentIntent.Status.PAID)

    def test_bad_receipt_format_rejected(self):
        self.assertEqual(reconcile(checkout_request_id="CHK1", result_code=0, amount=40, receipt="x; DROP"), "BAD_RECEIPT")

    def test_entitlement_cannot_be_created_without_a_paid_payment(self):
        with self.assertRaises(PermissionDenied):
            ResourceEntitlement.objects.create(user=self.user, resource_code="R1", mpesa_receipt="FAKE123456")
        with self.assertRaises(PermissionDenied):  # a pending (unpaid) intent is not enough either
            ResourceEntitlement.objects.create(user=self.user, resource_code="R1", mpesa_receipt="FAKE123456", payment=self.intent)

    # ---- downloads --------------------------------------------------------------------------
    def test_download_link_requires_entitlement(self):
        c = APIClient(); c.force_login(self.user)
        self.assertEqual(c.post("/api/v1/store/resources/R1/download-link/").status_code, 403)
        self.post(callback_body("CHK1"))
        self.assertEqual(c.post("/api/v1/store/resources/R1/download-link/").status_code, 200)
