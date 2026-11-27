from django.test import TestCase, override_settings
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient

from elimu.models import SchoolTenant, TenantMembership

from .base import make_member, make_user

PW = "correct-horse-battery-9"


@override_settings(REQUIRE_OTP=True)
class LoginTests(TestCase):
    def setUp(self):
        self.t = SchoolTenant.objects.create(name="A", knec_code="A1")
        self.officer = make_user("officer"); make_member(self.officer, self.t, TenantMembership.Role.ADMISSIONS_OFFICER)
        self.teacher = make_user("teacher"); make_member(self.teacher, self.t, TenantMembership.Role.TEACHER)

    def login(self, user, pw=PW, **extra):
        return APIClient().post("/api/v1/auth/login/", {"username": user, "password": pw, **extra}, format="json")

    def test_wrong_password_is_generic_401(self):
        self.assertEqual(self.login("officer", "nope").status_code, 401)
        self.assertEqual(self.login("ghost", "nope").status_code, 401)  # identical answer for unknown users

    def test_teacher_logs_in_without_otp(self):
        self.assertEqual(self.login("teacher").status_code, 200)

    def test_officer_without_device_must_enrol_and_is_not_verified(self):
        r = self.login("officer")
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.json()["otp_enrollment_required"])

    def test_officer_with_device_needs_code(self):
        TOTPDevice.objects.create(user=self.officer, name="primary", confirmed=True)
        r = self.login("officer")
        self.assertEqual(r.status_code, 401)
        self.assertTrue(r.json()["otp_required"])
        self.assertEqual(self.login("officer", otp="000000").status_code, 401)

    def test_login_response_never_returns_a_token(self):
        self.assertNotIn("token", self.login("teacher").json())


@override_settings(REQUIRE_OTP=False, AXES_ENABLED=True)
class LockoutTests(TestCase):
    def test_account_locks_after_five_failures(self):
        make_user("victim")
        c = APIClient()
        for _ in range(5):
            c.post("/api/v1/auth/login/", {"username": "victim", "password": "bad"}, format="json")
        r = c.post("/api/v1/auth/login/", {"username": "victim", "password": PW}, format="json")
        self.assertEqual(r.status_code, 429)  # even the CORRECT password is refused while locked out
