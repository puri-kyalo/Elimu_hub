import datetime as dt

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from elimu.models import (AuditLog, ClassAssignment, LearnerLink, LearnerProfile, ParentLink, Subject, SubjectAssignment, TenantMembership as TM)

from .base import client_for, make_member, make_user, paid_tenant

User = get_user_model()
B = "/api/v1/principal/manage"


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


@override_settings(REQUIRE_OTP=False)
class ManageBase(TestCase):
    def setUp(self):
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.head = make_user("head"); make_member(self.head, self.a, TM.Role.PRINCIPAL)
        self.teacher = make_user("tch"); make_member(self.teacher, self.a, TM.Role.TEACHER)
        self.parent = make_user("mum"); make_member(self.parent, self.a, TM.Role.PARENT)
        self.l1 = learner(self.a, 1)
        self.foreign = learner(self.b, 90)
        self.maths = Subject.objects.create(tenant=self.a, name="Mathematics")
        self.c = client_for(self.head, self.a)

    def post(self, path, body=None, client=None):
        return (client or self.c).post(f"{B}/{path}", body or {}, format="json")


class ManageTests(ManageBase):
    def test_only_principal(self):
        for u in (self.teacher, self.parent):
            self.assertEqual(client_for(u, self.a).get(f"{B}/setup/").status_code, 403)
            self.assertEqual(self.post("class-teachers/", {"username": "tch", "grade": "Grade 8", "stream": "East"}, client_for(u, self.a)).status_code, 403)

    def test_create_account_returns_one_time_password_that_works(self):
        r = self.post("users/", {"username": "bursar1", "first_name": "Jane", "last_name": "Wanjiku", "role": "BURSAR"})
        self.assertEqual(r.status_code, 201)
        pw = r.json()["temporary_password"]
        u = User.objects.get(username="bursar1")
        self.assertTrue(u.check_password(pw))
        self.assertTrue(TM.objects.filter(user=u, tenant=self.a, role="BURSAR").exists())
        self.assertNotIn(pw, str(list(AuditLog.objects.values_list("metadata", flat=True))))   # never written to the audit log
        self.assertNotIn("temporary_password", str(self.c.get(f"{B}/setup/").json()))

    def test_cannot_create_principal_or_duplicate_or_bad_names(self):
        base = {"username": "xyz1", "first_name": "A", "last_name": "B", "role": "TEACHER"}
        self.assertEqual(self.post("users/", {**base, "role": "PRINCIPAL"}).status_code, 400)
        self.assertEqual(self.post("users/", {**base, "role": "LEARNER"}).status_code, 400)
        self.assertEqual(self.post("users/", {**base, "username": "Bad Name!"}).status_code, 400)
        self.assertEqual(self.post("users/", {**base, "first_name": "<script>"}).status_code, 400)
        self.assertEqual(self.post("users/", {**base, "username": "TCH"}).status_code, 400)       # same as existing tch, any case
        self.assertEqual(self.post("users/", base).status_code, 201)

    def test_reset_and_deactivate_only_inside_own_school(self):
        old = self.teacher.password
        r = self.post("users/tch/reset-password/")
        self.assertEqual(r.status_code, 200)
        self.teacher.refresh_from_db()
        self.assertNotEqual(self.teacher.password, old)
        self.assertTrue(self.teacher.check_password(r.json()["temporary_password"]))
        self.assertEqual(self.post("users/tch/deactivate/").json()["active"], False)
        self.assertFalse(TM.objects.get(user=self.teacher, tenant=self.a).is_active)
        self.assertEqual(self.post("users/tch/activate/").json()["active"], True)
        shared = make_user("shared"); make_member(shared, self.a, TM.Role.TEACHER); make_member(shared, self.b, TM.Role.TEACHER)
        self.assertEqual(self.post("users/shared/reset-password/").status_code, 400)             # also in school B
        outsider = make_user("out"); make_member(outsider, self.b, TM.Role.TEACHER)
        self.assertEqual(self.post("users/out/reset-password/").status_code, 404)
        self.assertEqual(self.post("users/head/reset-password/").status_code, 400)               # not yourself
        admin = make_user("boss"); make_member(admin, self.a, TM.Role.TEACHER); admin.is_staff = True; admin.save()
        self.assertEqual(self.post("users/boss/reset-password/").status_code, 400)

    def test_class_teacher_assign_and_remove(self):
        r = self.post("class-teachers/", {"username": "tch", "grade": "Grade 8", "stream": "East"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.post("class-teachers/", {"username": "tch", "grade": "Grade 8", "stream": "East"}).status_code, 200)   # no duplicate
        self.assertEqual(ClassAssignment.objects.count(), 1)
        self.assertEqual(self.post("class-teachers/", {"username": "tch", "grade": "Grade 8", "stream": "West"}).status_code, 400)   # no such class
        self.assertEqual(self.post("class-teachers/", {"username": "mum", "grade": "Grade 8", "stream": "East"}).status_code, 400)    # a parent cannot be one
        self.assertEqual(self.c.delete(f"{B}/class-teachers/{r.json()['id']}/").status_code, 204)
        self.assertEqual(ClassAssignment.objects.count(), 0)
        self.assertEqual(self.c.delete(f"{B}/class-teachers/").status_code, 405)

    def test_subject_teacher_and_subjects(self):
        self.assertEqual(self.post("subjects/", {"name": "Science"}).status_code, 201)
        self.assertEqual(self.post("subjects/", {"name": "science"}).status_code, 400)
        r = self.post("subject-teachers/", {"username": "tch", "subject_id": self.maths.id, "grade": "Grade 8", "stream": "East"})
        self.assertEqual(r.status_code, 201)
        foreign_subject = Subject.objects.create(tenant=self.b, name="Other")
        self.assertEqual(self.post("subject-teachers/", {"username": "tch", "subject_id": foreign_subject.id, "grade": "Grade 8", "stream": "East"}).status_code, 400)
        self.assertEqual(self.c.delete(f"{B}/subject-teachers/{r.json()['id']}/").status_code, 204)
        self.assertEqual(SubjectAssignment.objects.count(), 0)

    def test_assignment_takes_effect_for_the_teacher_immediately(self):
        t = client_for(self.teacher, self.a)
        self.assertEqual(t.get("/api/v1/attendance/classes/").json()["results"], [])
        self.post("class-teachers/", {"username": "tch", "grade": "Grade 8", "stream": "East"})
        self.assertEqual(len(t.get("/api/v1/attendance/classes/").json()["results"]), 1)

    def test_parent_link_rules(self):
        r = self.post("parent-links/", {"username": "mum", "admission_number": self.l1.admission_number, "relationship": "Mother"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.post("parent-links/", {"username": "mum", "admission_number": self.foreign.admission_number}).status_code, 400)   # other school's learner
        self.assertEqual(self.post("parent-links/", {"username": "tch", "admission_number": self.l1.admission_number}).status_code, 400)        # not a parent
        kids = client_for(self.parent, self.a).get("/api/v1/parent/children/").json()["results"]
        self.assertEqual(len(kids), 1)
        self.assertEqual(self.c.delete(f"{B}/parent-links/{r.json()['id']}/").status_code, 204)
        self.assertEqual(client_for(self.parent, self.a).get("/api/v1/parent/children/").json()["results"], [])
        self.assertTrue(AuditLog.objects.filter(action="PARENT_UNLINKED").exists())

    def test_other_school_rows_cannot_be_removed(self):
        other_head = make_user("head2"); make_member(other_head, self.b, TM.Role.PRINCIPAL)
        r = self.post("class-teachers/", {"username": "tch", "grade": "Grade 8", "stream": "East"})
        self.assertEqual(client_for(other_head, self.b).delete(f"{B}/class-teachers/{r.json()['id']}/").status_code, 404)
        self.assertEqual(ClassAssignment.objects.count(), 1)


class ManageEditRemoveTests(ManageBase):
    def test_rename_changes_name_not_username(self):
        r = self.post("users/tch/rename/", {"first_name": "Peter", "last_name": "Otieno"})
        self.assertEqual(r.status_code, 200)
        self.teacher.refresh_from_db()
        self.assertEqual((self.teacher.username, self.teacher.first_name, self.teacher.last_name), ("tch", "Peter", "Otieno"))
        self.assertEqual(self.post("users/tch/rename/", {"first_name": "<b>", "last_name": "X"}).status_code, 400)
        self.assertEqual(self.post("users/head/rename/", {"first_name": "A", "last_name": "B"}).status_code, 400)   # not the principal

    def test_remove_clears_assignments_and_links_and_never_a_foreign_person(self):
        ClassAssignment.objects.create(tenant=self.a, user=self.teacher, grade="Grade 8", stream="East")
        SubjectAssignment.objects.create(tenant=self.a, user=self.teacher, subject=self.maths, grade="Grade 8", stream="East")
        ParentLink.objects.create(tenant=self.a, user=self.parent, learner=self.l1)
        self.assertEqual(self.post("users/tch/remove/").json()["removed"], True)
        self.assertFalse(TM.objects.filter(user=self.teacher).exists())
        self.assertFalse(ClassAssignment.objects.filter(user=self.teacher).exists())
        self.assertFalse(SubjectAssignment.objects.filter(user=self.teacher).exists())
        self.assertEqual(self.post("users/mum/remove/").status_code, 200)
        self.assertFalse(ParentLink.objects.filter(user=self.parent).exists())
        self.assertTrue(LearnerProfile.objects.filter(pk=self.l1.pk).exists())                    # the child's record stays
        used = make_user("used"); make_member(used, self.a, TM.Role.TEACHER)
        from django.utils import timezone
        used.last_login = timezone.now(); used.save()
        self.post("users/used/remove/")
        used.refresh_from_db(); self.assertFalse(used.is_active)                                  # has history, so switched off not deleted
        shared = make_user("shared"); make_member(shared, self.a, TM.Role.TEACHER); make_member(shared, self.b, TM.Role.TEACHER)
        self.assertEqual(self.post("users/shared/remove/").status_code, 400)
        self.assertEqual(self.post("users/head/remove/").status_code, 400)
        self.assertTrue(AuditLog.objects.filter(action="USER_REMOVED").exists())

class BulkLoginsTests(ManageBase):
    URL = f"{B}/bulk-logins/"

    def setUp(self):
        super().setUp()
        self.l2 = learner(self.a, 2)                                         # same guardian phone as l1 (siblings)
        self.l3 = learner(self.a, 3); self.l3.guardian_phone = "+254722000111"; self.l3.save()
        self.other_class = learner(self.a, 4, stream="West")

    def run_bulk(self, parents=True, client=None, **over):
        return (client or self.c).post(self.URL, {"grade": "Grade 8", "stream": "East", "include_parents": parents, **over}, format="json")

    def test_every_learner_in_the_class_gets_a_working_login_that_must_be_changed(self):
        r = self.run_bulk(parents=False)
        self.assertEqual(r.status_code, 201, r.content)
        rows = r.json()["learners"]
        self.assertEqual(sorted(x["admission_number"] for x in rows), ["ADM-2026-0001", "ADM-2026-0002", "ADM-2026-0003"])
        for x in rows:
            u = User.objects.get(username=x["username"])
            self.assertEqual(x["username"], x["admission_number"].lower())
            self.assertTrue(u.check_password(x["temporary_password"]))
            self.assertTrue(u.password_flag.must_change)
            self.assertTrue(TM.objects.filter(user=u, tenant=self.a, role="LEARNER").exists())
            self.assertEqual(u.learner_link.learner.admission_number, x["admission_number"])
        self.assertEqual(len({x["temporary_password"] for x in rows}), 3)                      # each person has their own
        self.assertFalse(hasattr(self.other_class, "login_link"))                              # another class untouched
        self.assertEqual(r.json()["parents"], [])

    def test_running_it_twice_creates_nothing_new_and_passwords_are_not_logged(self):
        first = self.run_bulk().json()
        second = self.run_bulk()
        self.assertEqual(second.status_code, 200)
        self.assertEqual((second.json()["learners"], second.json()["parents"]), ([], []))
        logged = str(list(AuditLog.objects.values_list("metadata", flat=True)))
        for x in first["learners"] + first["parents"]:
            self.assertNotIn(x["temporary_password"], logged)
        self.assertTrue(AuditLog.objects.filter(action="BULK_LOGINS_CREATED").exists())
        self.assertNotIn("temporary_password", str(self.c.get(f"{B}/setup/").json()))

    def test_siblings_share_one_parent_login_that_sees_both_children_only(self):
        r = self.run_bulk().json()
        self.assertEqual(len(r["parents"]), 2)                                                 # two different phone numbers
        sib = next(p for p in r["parents"] if len(p["children"]) == 2)
        user = User.objects.get(username=sib["username"])
        self.assertTrue(user.check_password(sib["temporary_password"]))
        self.assertTrue(user.password_flag.must_change)
        user.password_flag.must_change = False      # the parent has now chosen a new password
        user.password_flag.save()
        kids = client_for(user, self.a).get("/api/v1/parent/children/").json()["results"]
        self.assertEqual(sorted(k["full_name"] for k in kids), ["Learner 1", "Learner 2"])
        self.assertEqual(ParentLink.objects.filter(user=user).count(), 2)

    def test_existing_learner_login_is_left_alone(self):
        self.post("learner-accounts/", {"admission_number": self.l1.admission_number})
        pw_before = User.objects.get(username="adm-2026-0001").password
        r = self.run_bulk().json()
        self.assertEqual(sorted(x["admission_number"] for x in r["learners"]), ["ADM-2026-0002", "ADM-2026-0003"])
        self.assertEqual(User.objects.get(username="adm-2026-0001").password, pw_before)

    def test_username_taken_by_another_school_falls_back_to_a_school_prefix(self):
        User.objects.create_user(username="adm-2026-0001", password="Zx9!kLm2Qw")
        r = self.run_bulk(parents=False).json()
        mine = next(x for x in r["learners"] if x["admission_number"] == "ADM-2026-0001")
        self.assertEqual(mine["username"], "a1.adm-2026-0001")

    def test_missing_guardian_phone_is_reported_not_guessed(self):
        self.l3.guardian_phone = "12"; self.l3.save()
        r = self.run_bulk().json()
        self.assertEqual(len(r["parents"]), 1)
        self.assertTrue(any("Learner 3" in s["who"] for s in r["skipped"]))

    def test_principal_only_own_school_only_real_class(self):
        self.assertEqual(self.run_bulk(client=client_for(self.teacher, self.a)).status_code, 403)
        self.assertEqual(self.run_bulk(grade="Grade 9").status_code, 400)
        other_head = make_user("head2"); make_member(other_head, self.b, TM.Role.PRINCIPAL)
        r = self.run_bulk(client=client_for(other_head, self.b))                                    # school B's own Grade 8 East
        self.assertEqual([x["admission_number"] for x in r.json()["learners"]], [self.foreign.admission_number])
        self.assertEqual(LearnerLink.objects.filter(learner__tenant=self.a).count(), 0)             # nothing in school A changed