import datetime as dt

from django.contrib.auth import get_user_model
from django.test import TestCase

from elimu.models import (AuditLog, ClassAssignment, LearnerProfile, ParentLink, Subject, SubjectAssignment, TenantMembership as TM)

from .base import client_for, make_member, make_user, paid_tenant

User = get_user_model()
B = "/api/v1/principal/manage"


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class ManageTests(TestCase):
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
        base = {"username": "x1", "first_name": "A", "last_name": "B", "role": "TEACHER"}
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