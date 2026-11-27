from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from elimu import views
from elimu.models import AdmissionApplication, AuditLog, TenantMembership
from elimu.models import SchoolTenant

from .base import PDF, TempProtectedRoot, application_payload, client_for, make_member, make_user

R = TenantMembership.Role


@override_settings(REQUIRE_OTP=False)
class AdmissionSecurityTests(TempProtectedRoot, TestCase):
    def setUp(self):
        super().setUp()
        self.a = SchoolTenant.objects.create(name="School A", knec_code="A1")
        self.b = SchoolTenant.objects.create(name="School B", knec_code="B1")
        self.officer_a = make_user("officer_a"); make_member(self.officer_a, self.a, R.ADMISSIONS_OFFICER)
        self.officer_b = make_user("officer_b"); make_member(self.officer_b, self.b, R.ADMISSIONS_OFFICER)
        self.teacher_a = make_user("teacher_a"); make_member(self.teacher_a, self.a, R.TEACHER)
        self.parent_a = make_user("parent_a"); make_member(self.parent_a, self.a, R.PARENT)

    def create_app(self, user=None, tenant=None, **over):
        c = client_for(user or self.officer_a, tenant or self.a)
        return c, c.post("/api/v1/admissions/", application_payload(**over), format="multipart")

    # ---- RBAC -----------------------------------------------------------------------------
    def test_non_admissions_roles_get_403_everywhere(self):
        for user in (self.teacher_a, self.parent_a):
            c = client_for(user, self.a)
            self.assertEqual(c.get("/api/v1/admissions/").status_code, 403)
            self.assertEqual(c.post("/api/v1/admissions/", application_payload(), format="multipart").status_code, 403)

    def test_missing_or_garbage_tenant_header_is_403(self):
        c = client_for(self.officer_a)
        self.assertEqual(c.get("/api/v1/admissions/").status_code, 403)
        c.credentials(HTTP_X_TENANT_ID="not-a-uuid")
        self.assertEqual(c.get("/api/v1/admissions/").status_code, 403)

    def test_anonymous_is_rejected(self):
        from rest_framework.test import APIClient
        self.assertIn(APIClient().get("/api/v1/admissions/").status_code, (401, 403))

    def test_denied_attempt_is_audited(self):
        client_for(self.teacher_a, self.a).get("/api/v1/admissions/")
        self.assertTrue(AuditLog.objects.filter(action="ACCESS_DENIED").exists())

    # ---- tenant isolation -------------------------------------------------------------------
    def test_officer_cannot_claim_another_school_via_header(self):
        c = client_for(self.officer_a, self.b)  # officer_a is NOT a member of school B
        self.assertEqual(c.get("/api/v1/admissions/").status_code, 403)

    def test_officer_never_sees_other_schools_applications(self):
        _, r = self.create_app(self.officer_b, self.b)
        self.assertEqual(r.status_code, 201)
        app_id = r.json()["id"]
        c = client_for(self.officer_a, self.a)
        self.assertEqual(c.get("/api/v1/admissions/").json()["count"], 0)
        self.assertEqual(c.get(f"/api/v1/admissions/{app_id}/").status_code, 404)
        self.assertEqual(c.post(f"/api/v1/admissions/{app_id}/approve-enroll/").status_code, 404)

    # ---- uploads ----------------------------------------------------------------------------
    def test_fake_pdf_rejected_by_magic_bytes(self):
        bad = SimpleUploadedFile("x.pdf", b"MZ\x90\x00 not a pdf", content_type="application/pdf")
        _, r = self.create_app(document=bad)
        self.assertEqual(r.status_code, 400)

    def test_pdf_with_javascript_rejected(self):
        evil = SimpleUploadedFile("x.pdf", PDF + b"\n/JavaScript (app.alert(1))", content_type="application/pdf")
        _, r = self.create_app(document=evil)
        self.assertEqual(r.status_code, 400)

    def test_oversize_rejected(self):
        big = SimpleUploadedFile("x.pdf", PDF + b"0" * (5 * 1024 * 1024), content_type="application/pdf")
        _, r = self.create_app(document=big)
        self.assertEqual(r.status_code, 400)

    def test_malware_found_rejected_and_nothing_stored(self):
        from elimu.malware import MalwareFound
        with mock.patch("elimu.views.scan_upload", side_effect=MalwareFound("Eicar")):
            _, r = self.create_app()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(AdmissionApplication.objects.count(), 0)

    def test_scanner_down_fails_closed_with_503(self):
        from elimu.malware import ScanUnavailable
        with mock.patch("elimu.views.scan_upload", side_effect=ScanUnavailable("down")):
            _, r = self.create_app()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(AdmissionApplication.objects.count(), 0)

    def test_missing_kdpa_consent_rejected(self):
        _, r = self.create_app(kdpa_consent_signed="false")
        self.assertEqual(r.status_code, 400)

    def test_grade_rules_enforced(self):
        _, r = self.create_app(target_grade="Grade 7")  # needs KPSEA + NEMIS
        self.assertEqual(r.status_code, 400)
        _, r = self.create_app(target_grade="Grade 10", kjsea_assessment_index="K1", senior_pathway="STEM")
        self.assertEqual(r.status_code, 201)

    # ---- masking + audit --------------------------------------------------------------------
    def test_list_is_masked_and_detail_is_audited(self):
        c, r = self.create_app()
        app_id = r.json()["id"]
        row = c.get("/api/v1/admissions/").json()["results"][0]
        self.assertNotIn("0712345678", str(row)); self.assertNotIn("254712345678", str(row))
        self.assertNotIn("protected_document_path", row)
        detail = c.get(f"/api/v1/admissions/{app_id}/").json()
        self.assertEqual(detail["guardian_phone"], "+254712345678")
        self.assertNotIn("protected_document_path", detail)
        self.assertTrue(AuditLog.objects.filter(action="SENSITIVE_RECORD_ACCESS", object_id=app_id).exists())

    def test_phone_is_encrypted_at_rest(self):
        from django.db import connection
        _, r = self.create_app()
        with connection.cursor() as cur:
            cur.execute("SELECT guardian_phone FROM elimu_admissionapplication")
            raw = cur.fetchone()[0]
        self.assertTrue(raw.startswith("enc1:")); self.assertNotIn("712345678", raw)

    def test_audit_log_is_append_only(self):
        from django.core.exceptions import PermissionDenied
        client_for(self.teacher_a, self.a).get("/api/v1/admissions/")
        row = AuditLog.objects.first()
        row.action = "tampered"
        with self.assertRaises(PermissionDenied):
            row.save()
        with self.assertRaises(PermissionDenied):
            AuditLog.objects.all().delete()
        with self.assertRaises(PermissionDenied):
            AuditLog.objects.all().update(action="x")

    def test_audit_hash_chain_detects_tampering(self):
        from django.db import connection
        from elimu.audit import log_event, verify_chain
        log_event(action="A", object_type="t"); log_event(action="B", object_type="t")
        self.assertTrue(verify_chain())
        with connection.cursor() as cur:  # simulate someone editing the DB directly
            cur.execute("UPDATE elimu_auditlog SET action='forged' WHERE action='A'")
        self.assertFalse(verify_chain())

    # ---- workflow ---------------------------------------------------------------------------
    def test_cannot_enrol_before_verification_then_enrol_is_idempotent(self):
        c, r = self.create_app()
        app_id = r.json()["id"]
        self.assertEqual(c.post(f"/api/v1/admissions/{app_id}/approve-enroll/").status_code, 400)
        self.assertEqual(c.post(f"/api/v1/admissions/{app_id}/verify-documents/").status_code, 200)
        first = c.post(f"/api/v1/admissions/{app_id}/approve-enroll/")
        second = c.post(f"/api/v1/admissions/{app_id}/approve-enroll/")
        self.assertEqual(first.status_code, 200); self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["admission_number"], second.json()["admission_number"])
        self.assertEqual(self.a.__class__.objects.get(pk=self.a.pk).next_admission_seq, 416)  # counter moved once only

    # ---- two-factor -------------------------------------------------------------------------
    def test_unverified_session_blocked_when_otp_required(self):
        with override_settings(REQUIRE_OTP=True):
            c = client_for(self.officer_a, self.a)
            self.assertEqual(c.get("/api/v1/admissions/").status_code, 403)


@override_settings(REQUIRE_OTP=False)
class ProtectedFileTests(TempProtectedRoot, TestCase):
    def setUp(self):
        super().setUp()
        self.a = SchoolTenant.objects.create(name="School A", knec_code="A1")
        self.b = SchoolTenant.objects.create(name="School B", knec_code="B1")
        self.officer = make_user("o"); make_member(self.officer, self.a, R.ADMISSIONS_OFFICER)
        self.other_officer = make_user("o2"); make_member(self.other_officer, self.a, R.ADMISSIONS_OFFICER)
        self.officer_b = make_user("ob"); make_member(self.officer_b, self.b, R.ADMISSIONS_OFFICER)
        self.c = client_for(self.officer, self.a)
        r = self.c.post("/api/v1/admissions/", application_payload(), format="multipart")
        self.app_id = r.json()["id"]

    def link(self):
        return self.c.post(f"/api/v1/admissions/{self.app_id}/document-link/").json()["url"]

    def test_valid_link_streams_with_safe_headers(self):
        r = self.c.get(self.link())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertNotIn("protected_media", r["Content-Disposition"])

    def test_link_is_bound_to_the_user_who_requested_it(self):
        url = self.link()
        self.assertEqual(client_for(self.other_officer, self.a).get(url).status_code, 403)

    def test_other_school_cannot_use_link(self):
        url = self.link()
        self.assertEqual(client_for(self.officer_b, self.b).get(url).status_code, 403)

    def test_tampered_and_expired_links_rejected(self):
        url = self.link()
        self.assertEqual(self.c.get(url[:-3] + "xyz/").status_code, 403)
        with mock.patch.object(views, "LINK_MAX_AGE_SECONDS", -1):
            self.assertEqual(self.c.get(url).status_code, 403)

    def test_path_traversal_in_stored_path_is_blocked(self):
        AdmissionApplication.objects.filter(pk=self.app_id).update(protected_document_path="../../../etc/passwd")
        self.assertEqual(self.c.get(self.link()).status_code, 403)
        self.assertTrue(AuditLog.objects.filter(action="PATH_TRAVERSAL_BLOCKED").exists())

    def test_file_changed_to_non_document_is_not_served(self):
        app = AdmissionApplication.objects.get(pk=self.app_id)
        (views.PROTECTED_ROOT / app.protected_document_path).write_bytes(b"<html>script</html>")
        self.assertEqual(self.c.get(self.link()).status_code, 403)
