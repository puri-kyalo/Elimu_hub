import tempfile
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings

from elimu import store_views
from elimu.models import AuditLog, PaymentIntent, Resource, ResourceEntitlement

from .base import PDF, client_for, make_user

SIM = override_settings(DEBUG=True, MPESA_SIMULATE=True)


class StoreTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(store_views, "LIBRARY_ROOT", Path(self.tmp.name).resolve())
        patcher.start()
        self.addCleanup(patcher.stop)
        (Path(self.tmp.name) / "a.pdf").write_bytes(PDF)
        (Path(self.tmp.name) / "b.pdf").write_bytes(PDF)
        self.r1 = Resource.objects.create(code="G8-MATH", title="Grade 8 Maths", category="Schemes of Work", grade="Grade 8",
                                          subject="Mathematics", pages=12, excerpt="Preview text", price_kes=Decimal("20"), file_path="a.pdf")
        self.r2 = Resource.objects.create(code="G8-ENG", title="Grade 8 English", category="Homework Booklets", grade="Grade 8",
                                          price_kes=Decimal("35"), file_path="b.pdf")
        self.student = make_user("student1")
        self.other = make_user("student2")

    def test_catalog_requires_login_and_hides_file_paths(self):
        from rest_framework.test import APIClient
        self.assertIn(APIClient().get("/api/v1/store/resources/").status_code, (401, 403))
        rows = client_for(self.student).get("/api/v1/store/resources/").json()["results"]
        self.assertEqual({r["id"] for r in rows}, {"G8-MATH", "G8-ENG"})
        self.assertNotIn("file_path", rows[0])
        self.assertNotIn("a.pdf", str(rows))
        self.assertEqual(rows[0]["level"], "Junior Secondary")

    def test_inactive_resources_not_listed(self):
        Resource.objects.filter(code="G8-ENG").update(is_active=False)
        rows = client_for(self.student).get("/api/v1/store/resources/").json()["results"]
        self.assertEqual([r["id"] for r in rows], ["G8-MATH"])

    @SIM
    def test_full_purchase_flow_unlocks_and_allows_download(self):
        c = client_for(self.student)
        r = c.post("/api/v1/store/checkout/", {"resource_codes": ["G8-MATH", "G8-ENG"], "phone": "0712345678",
                                               "amount": "1"}, format="json")  # a client-sent amount must be ignored
        self.assertEqual(r.status_code, 202)
        self.assertEqual(r.json()["amount_kes"], "55.00")
        pid = r.json()["payment_id"]
        # nothing unlocked before payment
        self.assertEqual(c.post("/api/v1/store/resources/G8-MATH/download-link/").status_code, 403)
        self.assertEqual(c.get(f"/api/v1/store/payments/{pid}/").json()["status"], "PENDING")
        self.assertEqual(c.post(f"/api/v1/store/dev/simulate-payment/{pid}/", {"outcome": "pay"}, format="json").json()["outcome"], "PAID")
        self.assertEqual(c.get(f"/api/v1/store/payments/{pid}/").json()["status"], "PAID")
        self.assertEqual(ResourceEntitlement.objects.filter(user=self.student).count(), 2)
        link = c.post("/api/v1/store/resources/G8-MATH/download-link/").json()["url"]
        d = c.get(link)
        self.assertEqual(d.status_code, 200)
        self.assertEqual(d["Content-Type"], "application/pdf")
        self.assertEqual(d["X-Content-Type-Options"], "nosniff")
        self.assertTrue(AuditLog.objects.filter(action="LIBRARY_DOWNLOAD").exists())
        owned = {r["id"]: r["owned"] for r in c.get("/api/v1/store/resources/").json()["results"]}
        self.assertEqual(owned, {"G8-MATH": True, "G8-ENG": True})

    @SIM
    def test_cancelled_payment_unlocks_nothing(self):
        c = client_for(self.student)
        pid = c.post("/api/v1/store/checkout/", {"resource_codes": ["G8-MATH"], "phone": "0712345678"}, format="json").json()["payment_id"]
        c.post(f"/api/v1/store/dev/simulate-payment/{pid}/", {"outcome": "cancel"}, format="json")
        self.assertEqual(c.get(f"/api/v1/store/payments/{pid}/").json()["status"], "FAILED")
        self.assertFalse(ResourceEntitlement.objects.exists())

    @SIM
    def test_other_users_cannot_see_pay_or_download(self):
        c = client_for(self.student)
        pid = c.post("/api/v1/store/checkout/", {"resource_codes": ["G8-MATH"], "phone": "0712345678"}, format="json").json()["payment_id"]
        o = client_for(self.other)
        self.assertEqual(o.get(f"/api/v1/store/payments/{pid}/").status_code, 404)
        self.assertEqual(o.post(f"/api/v1/store/dev/simulate-payment/{pid}/", {}, format="json").status_code, 404)
        c.post(f"/api/v1/store/dev/simulate-payment/{pid}/", {"outcome": "pay"}, format="json")
        link = c.post("/api/v1/store/resources/G8-MATH/download-link/").json()["url"]
        self.assertEqual(o.get(link).status_code, 403)  # a link issued to someone else is useless
        self.assertEqual(o.post("/api/v1/store/resources/G8-MATH/download-link/").status_code, 403)

    @SIM
    def test_already_owned_items_are_not_charged_twice(self):
        c = client_for(self.student)
        pid = c.post("/api/v1/store/checkout/", {"resource_codes": ["G8-MATH"], "phone": "0712345678"}, format="json").json()["payment_id"]
        c.post(f"/api/v1/store/dev/simulate-payment/{pid}/", {"outcome": "pay"}, format="json")
        r = c.post("/api/v1/store/checkout/", {"resource_codes": ["G8-MATH", "G8-ENG"], "phone": "0712345678"}, format="json")
        self.assertEqual(r.json()["amount_kes"], "35.00")

    @override_settings(DEBUG=True, MPESA_SIMULATE=False)
    def test_simulation_endpoint_is_dead_when_switched_off(self):
        c = client_for(self.student)
        intent = PaymentIntent.objects.create(user=self.student, resource_codes=["G8-MATH"], amount_kes=Decimal("20"),
                                              msisdn="+254712345678", checkout_request_id="SIM-x")
        self.assertEqual(c.post(f"/api/v1/store/dev/simulate-payment/{intent.pk}/", {"outcome": "pay"}, format="json").status_code, 404)

    def test_entitlement_cannot_be_created_without_a_paid_payment(self):
        from django.core.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):
            ResourceEntitlement.objects.create(user=self.student, resource_code="G8-MATH", mpesa_receipt="X")