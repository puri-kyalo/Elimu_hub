from django.test import TestCase

from elimu.models import PasswordFlag, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant

OLD = "correct-horse-battery-9"
NEW = "A-much-longer-Passphrase-77"


class PasswordChangeTests(TestCase):
    def setUp(self):
        self.a = paid_tenant(name="A", knec_code="A1")
        self.principal = make_user("boss"); make_member(self.principal, self.a, TM.Role.PRINCIPAL)
        self.u = make_user("par"); make_member(self.u, self.a, TM.Role.PARENT)

    def change(self, cur=OLD, new=NEW):
        return client_for(self.u, self.a).post("/api/v1/auth/password/", {"current_password": cur, "new_password": new}, format="json")

    def test_changes_and_logs_in_with_new(self):
        self.assertEqual(self.change().status_code, 200)
        self.u.refresh_from_db()
        self.assertTrue(self.u.check_password(NEW))

    def test_wrong_current_refused(self):
        self.assertEqual(self.change(cur="nope-nope-nope-1").status_code, 400)
        self.u.refresh_from_db()
        self.assertTrue(self.u.check_password(OLD))

    def test_weak_or_same_refused(self):
        self.assertEqual(self.change(new="short1").status_code, 400)
        self.assertEqual(self.change(new="password1234").status_code, 400)
        self.assertEqual(self.change(new=OLD).status_code, 400)

    def test_temporary_password_blocks_everything_until_changed(self):
        PasswordFlag.objects.create(user=self.u, must_change=True)
        c = client_for(self.u, self.a)
        self.assertTrue(c.get("/api/v1/auth/me/").json()["must_change_password"])
        self.assertEqual(c.get("/api/v1/parent/children/").status_code, 403)
        self.assertEqual(self.change().status_code, 200)
        self.u.refresh_from_db()   # the password changed, so a fresh sign-in must use the new hash
        self.assertFalse(client_for(self.u, self.a).get("/api/v1/auth/me/").json()["must_change_password"])
        self.assertEqual(client_for(self.u, self.a).get("/api/v1/parent/children/").status_code, 200)

    def test_new_and_reset_accounts_get_the_flag(self):
        c = client_for(self.principal, self.a)
        r = c.post("/api/v1/principal/manage/users/", {"username": "newpar", "first_name": "Ann", "last_name": "Mwangi", "role": "PARENT"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertTrue(PasswordFlag.objects.get(user__username="newpar").must_change)
        PasswordFlag.objects.filter(user__username="newpar").update(must_change=False)
        c.post("/api/v1/principal/manage/users/newpar/reset-password/")
        self.assertTrue(PasswordFlag.objects.get(user__username="newpar").must_change)