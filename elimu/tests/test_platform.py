import datetime as dt
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.utils import timezone

from elimu.models import LearnerProfile, SubscriptionPayment, TenantMembership as TM
from elimu.platform_console import console, school_rows

from .base import client_for, make_member, make_user, paid_tenant

User = get_user_model()


class AdminMembershipRuleTests(TestCase):
    def setUp(self):
        self.t = paid_tenant(name="A", knec_code="A1")
        self.boss = User.objects.create_superuser("boss", password="correct-horse-battery-9")

    def test_new_membership_for_an_administrator_is_refused(self):
        with self.assertRaises(ValidationError):
            TM.objects.create(user=self.boss, tenant=self.t, role=TM.Role.PRINCIPAL)
        staff = make_user("clerk"); staff.is_staff = True; staff.save()
        with self.assertRaises(ValidationError):
            TM.objects.create(user=staff, tenant=self.t, role=TM.Role.TEACHER)

    def test_admin_form_validation_also_refuses(self):
        with self.assertRaises(ValidationError):
            TM(user=self.boss, tenant=self.t, role=TM.Role.TEACHER).full_clean()

    def test_existing_membership_is_ignored_by_the_app(self):
        user = make_user("oldadmin"); m = make_member(user, self.t, TM.Role.PRINCIPAL)
        user.is_superuser = user.is_staff = True; user.save()            # became an administrator after joining
        c = client_for(user, self.t)
        self.assertEqual(c.get("/api/v1/principal/overview/").status_code, 403)
        self.assertEqual(c.get("/api/v1/auth/me/").json().get("memberships"), [])
        m.is_active = False; m.save()                                    # old rows can still be switched off

    def test_ordinary_principal_is_unaffected(self):
        head = make_user("head"); make_member(head, self.t, TM.Role.PRINCIPAL)
        self.assertEqual(client_for(head, self.t).get("/api/v1/principal/overview/").status_code, 200)

    def test_check_command_reports_and_deactivates(self):
        user = make_user("legacy"); m = make_member(user, self.t, TM.Role.PRINCIPAL)
        user.is_superuser = True; user.save()
        out = StringIO(); call_command("check_admin_memberships", stdout=out)
        self.assertIn("legacy", out.getvalue())
        self.assertTrue(TM.objects.get(pk=m.pk).is_active)
        call_command("check_admin_memberships", "--deactivate", stdout=StringIO())
        self.assertFalse(TM.objects.get(pk=m.pk).is_active)
        out = StringIO(); call_command("check_admin_memberships", stdout=out)
        self.assertIn("already off", out.getvalue())


class PlatformConsoleTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.paid = paid_tenant(name="Paid School", knec_code="P1")
        self.paid.paid_until = now + dt.timedelta(days=20); self.paid.save()
        self.soon = paid_tenant(name="Soon School", knec_code="S1"); self.soon.paid_until = now + dt.timedelta(days=3); self.soon.save()
        self.dead = paid_tenant(name="Dead School", knec_code="D1"); self.dead.paid_until = now - dt.timedelta(days=2); self.dead.save()
        self.never = paid_tenant(name="Never School", knec_code="N1"); self.never.paid_until = None; self.never.save()
        head = make_user("head"); make_member(head, self.paid, TM.Role.PRINCIPAL)
        LearnerProfile.objects.create(tenant=self.paid, admission_number="A1", full_name="Secret Name", date_of_birth=dt.date(2012, 1, 1), grade="Grade 8",
                                      stream="East", guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)
        self.boss = User.objects.create_superuser("boss", password="correct-horse-battery-9")

    def test_statuses_order_and_counts(self):
        rows = school_rows()
        self.assertEqual([r["name"] for r in rows], ["Dead School", "Never School", "Soon School", "Paid School"])
        by = {r["name"]: r for r in rows}
        self.assertEqual(by["Dead School"]["status"], "EXPIRED")
        self.assertEqual(by["Never School"]["status"], "NEVER")
        self.assertEqual(by["Soon School"]["status"], "SOON")
        self.assertEqual(by["Paid School"]["status"], "ACTIVE")
        self.assertEqual(by["Paid School"]["learners"], 1)
        self.assertEqual([p["username"] for p in by["Paid School"]["principals"]], ["head"])
        self.assertEqual(by["Dead School"]["principals"], [])

    def test_page_renders_without_any_learner_details(self):
        req = RequestFactory().get("/platform/")
        req.user = self.boss
        req.user.is_verified = lambda: True
        req.session = {}
        from django.contrib.messages.storage.fallback import FallbackStorage
        req._messages = FallbackStorage(req)
        resp = console(req); resp.render()
        html = resp.content.decode()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Paid School", html); self.assertIn("Never paid", html); self.assertIn("Expiring soon", html)
        self.assertNotIn("Secret Name", html); self.assertNotIn("254712345678", html)
        self.assertIn("Schools with no active principal", html)