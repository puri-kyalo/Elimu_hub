import datetime as dt

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from elimu.models import FeeItem, FeePayment, LearnerProfile, MpesaFeeReceipt, SchoolMpesaAccount, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant

YEAR = dt.date.today().year


def learner(tenant, n, phone="+254712345678", grade="Grade 6"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2014, 1, 1),
        grade=grade, stream="East", guardian_name="G", guardian_phone=phone, kdpa_consent_signed=True)


def notice(**over):
    body = {"TransID": "TL94K82MPQ", "TransAmount": "5000", "BusinessShortCode": "600111", "BillRefNumber": "ADM-2026-0001",
            "MSISDN": "254712345678", "FirstName": "Grace", "TransTime": timezone.localtime().strftime("%Y%m%d%H%M%S")}
    body.update(over)
    return body


class MpesaFeeTests(TestCase):
    def setUp(self):
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.acct = SchoolMpesaAccount.objects.create(tenant=self.a, shortcode="600111")
        self.acct_b = SchoolMpesaAccount.objects.create(tenant=self.b, shortcode="600222")
        self.kid = learner(self.a, 1)
        for term in (1, 2, 3):
            FeeItem.objects.create(tenant=self.a, grade="Grade 6", name="Tuition", amount_kes=10000, term=term, year=YEAR)
        self.bursar = make_user("burs"); make_member(self.bursar, self.a, TM.Role.BURSAR)
        self.teacher = make_user("tr"); make_member(self.teacher, self.a, TM.Role.TEACHER)
        self.api = APIClient()

    def post(self, token=None, **over):
        return self.api.post(f"/api/v1/fees/mpesa/confirm/{token or self.acct.token}/", notice(**over), format="json")

    def test_payment_by_admission_number_is_recorded(self):
        r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["ResultCode"], 0)
        rc = MpesaFeeReceipt.objects.get()
        self.assertEqual(rc.status, "MATCHED")
        p = FeePayment.objects.get()
        self.assertEqual((p.source, p.reference, str(p.amount_kes), p.learner), ("MPESA", "TL94K82MPQ", "5000.00", self.kid))
        self.assertIsNone(p.recorded_by)

    def test_same_notice_twice_records_once(self):
        self.post(); self.post()
        self.assertEqual(FeePayment.objects.count(), 1)
        self.assertEqual(MpesaFeeReceipt.objects.count(), 1)

    def test_admission_number_typed_loosely_still_matches(self):
        self.post(BillRefNumber="adm20260001")
        self.assertEqual(MpesaFeeReceipt.objects.get().status, "MATCHED")

    def test_till_payment_matches_by_guardian_phone_when_unique(self):
        self.post(BillRefNumber="", MSISDN="0712345678")
        self.assertEqual(MpesaFeeReceipt.objects.get().status, "MATCHED")

    def test_siblings_sharing_a_phone_wait_for_the_bursar(self):
        learner(self.a, 2)  # same guardian phone
        self.post(BillRefNumber="")
        self.assertEqual(MpesaFeeReceipt.objects.get().status, "UNMATCHED")
        self.assertEqual(FeePayment.objects.count(), 0)

    def test_unknown_account_number_and_unknown_phone_wait(self):
        self.post(BillRefNumber="NOPE", MSISDN="254799000111")
        self.assertEqual(MpesaFeeReceipt.objects.get().status, "UNMATCHED")

    def test_overpayment_waits_and_nothing_is_recorded(self):
        self.post(TransAmount="25000")
        rc = MpesaFeeReceipt.objects.get()
        self.assertEqual(rc.status, "UNMATCHED")
        self.assertEqual(rc.learner, self.kid)
        self.assertEqual(FeePayment.objects.count(), 0)

    def test_wrong_token_or_shortcode_refused_and_other_school_untouched(self):
        self.assertEqual(self.post(token="x" * 32).status_code, 403)
        self.assertEqual(self.post(BusinessShortCode="999").status_code, 400)
        self.assertEqual(self.post(token=self.acct_b.token).status_code, 400)   # school B's address, school A's shortcode
        self.assertEqual(MpesaFeeReceipt.objects.count(), 0)

    def test_a_payment_for_school_b_cannot_land_in_school_a(self):
        self.post(token=self.acct_b.token, BusinessShortCode="600222")
        rc = MpesaFeeReceipt.objects.get()
        self.assertEqual(rc.tenant, self.b)
        self.assertEqual(rc.status, "UNMATCHED")   # the admission number belongs to school A, so school B cannot match it
        self.assertEqual(FeePayment.objects.count(), 0)

    def test_malformed_notices_refused(self):
        self.assertEqual(self.post(TransID="bad").status_code, 400)
        self.assertEqual(self.post(TransAmount="-5").status_code, 400)
        self.assertEqual(self.post(TransAmount="abc").status_code, 400)

    @override_settings(MPESA_CALLBACK_IPS=["196.201.214.0/24"])
    def test_ip_allowlist_enforced(self):
        self.assertEqual(self.post().status_code, 403)

    def test_inbox_only_for_bursar_and_principal(self):
        self.post(BillRefNumber="NOPE", MSISDN="")
        d = client_for(self.bursar, self.a).get("/api/v1/fees/mpesa/inbox/").json()
        self.assertEqual(d["counts"]["UNMATCHED"], 1)
        self.assertEqual(d["attention"][0]["trans_id"], "TL94K82MPQ")
        self.assertEqual(client_for(self.teacher, self.a).get("/api/v1/fees/mpesa/inbox/").status_code, 403)
        other = make_user("burs_b"); make_member(other, self.b, TM.Role.BURSAR)
        self.assertEqual(client_for(other, self.b).get("/api/v1/fees/mpesa/inbox/").json()["counts"]["UNMATCHED"], 0)

    def test_bursar_resolves_an_unmatched_payment(self):
        self.post(BillRefNumber="NOPE", MSISDN="")
        rid = MpesaFeeReceipt.objects.get().pk
        c = client_for(self.bursar, self.a)
        bad = c.post(f"/api/v1/fees/mpesa/inbox/{rid}/resolve/", {"admission_number": "ZZZ", "term": 1, "year": YEAR}, format="json")
        self.assertEqual(bad.status_code, 400)
        ok = c.post(f"/api/v1/fees/mpesa/inbox/{rid}/resolve/", {"admission_number": "ADM-2026-0001", "term": 2, "year": YEAR}, format="json")
        self.assertEqual(ok.status_code, 200)
        p = FeePayment.objects.get()
        self.assertEqual((p.term, p.recorded_by), (2, self.bursar))
        self.assertEqual(c.post(f"/api/v1/fees/mpesa/inbox/{rid}/resolve/", {"admission_number": "ADM-2026-0001", "term": 2, "year": YEAR}, format="json").status_code, 400)

    def test_resolve_refuses_more_than_balance(self):
        self.post(TransAmount="25000")
        rid = MpesaFeeReceipt.objects.get().pk
        r = client_for(self.bursar, self.a).post(f"/api/v1/fees/mpesa/inbox/{rid}/resolve/", {"admission_number": "ADM-2026-0001", "term": 1, "year": YEAR}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(FeePayment.objects.count(), 0)

    def test_dismiss_needs_a_reason(self):
        self.post(BillRefNumber="NOPE", MSISDN="")
        rid = MpesaFeeReceipt.objects.get().pk
        c = client_for(self.bursar, self.a)
        self.assertEqual(c.post(f"/api/v1/fees/mpesa/inbox/{rid}/dismiss/", {"reason": "no"}, format="json").status_code, 400)
        self.assertEqual(c.post(f"/api/v1/fees/mpesa/inbox/{rid}/dismiss/", {"reason": "Refunded to the parent"}, format="json").status_code, 200)
        self.assertEqual(MpesaFeeReceipt.objects.get().status, "DISMISSED")

    def test_already_recorded_by_hand_is_not_doubled(self):
        FeePayment.objects.create(tenant=self.a, learner=self.kid, term=3, year=YEAR, amount_kes=5000, source="MPESA", reference="TL94K82MPQ",
                                  received_on=dt.date.today(), recorded_by=self.bursar)
        self.post()
        self.assertEqual(FeePayment.objects.count(), 1)
        self.assertEqual(MpesaFeeReceipt.objects.get().status, "UNMATCHED")

    @override_settings(DEBUG=True, MPESA_SIMULATE=True)
    def test_simulation_goes_through_the_real_path(self):
        r = client_for(self.bursar, self.a).post("/api/v1/fees/mpesa/simulate/", {"bill_ref": "ADM-2026-0001", "amount": "3000"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["status"], "MATCHED")
        self.assertTrue(FeePayment.objects.get().reference.startswith("SIM"))

    def test_simulation_is_off_by_default(self):
        self.assertEqual(client_for(self.bursar, self.a).post("/api/v1/fees/mpesa/simulate/", {"bill_ref": "x", "amount": "1"}, format="json").status_code, 404)