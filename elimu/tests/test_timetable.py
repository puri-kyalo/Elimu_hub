import datetime as dt

from django.test import TestCase

from elimu.models import LearnerProfile, ParentLink, Subject, SubjectAssignment, TenantMembership as TM, TimetableSlot

from .base import client_for, make_member, make_user, paid_tenant


def learner(tenant, n, grade="Grade 6", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2014, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class TimetableTests(TestCase):
    def setUp(self):
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.hod = make_user("hod"); make_member(self.hod, self.a, TM.Role.HOD)
        self.t1 = make_user("t1"); make_member(self.t1, self.a, TM.Role.TEACHER)
        self.t2 = make_user("t2"); make_member(self.t2, self.a, TM.Role.TEACHER)
        self.par = make_user("par"); make_member(self.par, self.a, TM.Role.PARENT)
        self.par_other = make_user("par2"); make_member(self.par_other, self.a, TM.Role.PARENT)
        self.math, self.eng = Subject.objects.create(tenant=self.a, name="Maths"), Subject.objects.create(tenant=self.a, name="English")
        for t, s in ((self.t1, self.math), (self.t2, self.eng)):
            for stream in ("East", "West"):
                SubjectAssignment.objects.create(tenant=self.a, user=t, subject=s, grade="Grade 6", stream=stream)
        self.kid = learner(self.a, 1); self.kid_w = learner(self.a, 2, stream="West")
        ParentLink.objects.create(tenant=self.a, user=self.par, learner=self.kid)
        ParentLink.objects.create(tenant=self.a, user=self.par_other, learner=self.kid_w)

    def put(self, user=None, **over):
        body = {"grade": "Grade 6", "stream": "East", "day": 1, "period": 1, "subject_id": self.math.pk, "username": "t1", **over}
        return client_for(user or self.hod, self.a).post("/api/v1/timetable/slot/", body, format="json")

    def test_hod_sets_and_replaces(self):
        self.assertEqual(self.put().status_code, 201)
        self.assertEqual(self.put(subject_id=self.eng.pk, username="t2").status_code, 201)
        self.assertEqual(TimetableSlot.objects.count(), 1)
        self.assertEqual(TimetableSlot.objects.get().teacher, self.t2)

    def test_saturday_lessons_can_be_set_and_are_seen(self):
        self.assertEqual(self.put(day=6).status_code, 201)
        week = client_for(self.par, self.a).get("/api/v1/timetable/class/?grade=Grade 6&stream=East").json()
        self.assertEqual(week["days"][5], "Saturday")
        self.assertEqual([s["day"] for s in week["slots"]], [6])
        self.assertEqual(client_for(self.t1, self.a).get("/api/v1/timetable/mine/").json()["slots"][0]["day"], 6)

    def test_teacher_and_parent_cannot_edit(self):
        self.assertEqual(self.put(self.t1).status_code, 403)
        self.assertEqual(self.put(self.par).status_code, 403)

    def test_teacher_must_be_assigned_the_subject(self):
        self.assertEqual(self.put(username="t2").status_code, 400)  # t2 teaches English, not Maths

    def test_teacher_cannot_be_in_two_classes_at_once(self):
        self.assertEqual(self.put().status_code, 201)
        r = self.put(stream="West")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already teaching", r.json()["username"][0] if isinstance(r.json()["username"], list) else r.json()["username"])
        self.assertEqual(self.put(stream="West", period=2).status_code, 201)

    def test_validation(self):
        self.assertEqual(self.put(day=7).status_code, 400)
        self.assertEqual(self.put(day=0).status_code, 400)
        self.assertEqual(self.put(period=11).status_code, 400)
        self.assertEqual(self.put(subject_id=99999).status_code, 400)
        self.assertEqual(self.put(grade="Grade 99").status_code, 400)

    def test_teacher_sees_own_week_only(self):
        self.put(); self.put(subject_id=self.eng.pk, username="t2", day=2)
        mine = client_for(self.t1, self.a).get("/api/v1/timetable/mine/").json()
        self.assertEqual([s["username"] for s in mine["slots"]], ["t1"])
        self.assertEqual(client_for(self.t1, self.a).get("/api/v1/timetable/mine/?username=t2").status_code, 403)
        self.assertEqual(len(client_for(self.hod, self.a).get("/api/v1/timetable/mine/?username=t2").json()["slots"]), 1)

    def test_parent_sees_only_their_childs_class(self):
        self.put()
        c = client_for(self.par, self.a)
        self.assertEqual(len(c.get("/api/v1/timetable/class/?grade=Grade 6&stream=East").json()["slots"]), 1)
        self.assertEqual(c.get("/api/v1/timetable/class/?grade=Grade 6&stream=West").status_code, 404)
        self.assertEqual(c.get("/api/v1/timetable/mine/").status_code, 403)

    def test_clear_and_other_school_blocked(self):
        sid = self.put().json()["id"]
        other = make_user("hodb"); make_member(other, self.b, TM.Role.HOD)
        self.assertEqual(client_for(other, self.b).delete(f"/api/v1/timetable/slot/{sid}/").status_code, 404)
        self.assertEqual(client_for(self.t1, self.a).delete(f"/api/v1/timetable/slot/{sid}/").status_code, 403)
        self.assertEqual(client_for(self.hod, self.a).delete(f"/api/v1/timetable/slot/{sid}/").status_code, 204)

    def test_options_for_editor_list_classes_teachers_assignments(self):
        o = client_for(self.hod, self.a).get("/api/v1/timetable/options/").json()
        self.assertTrue(o["can_edit"])
        self.assertEqual({(c["grade"], c["stream"]) for c in o["classes"]}, {("Grade 6", "East"), ("Grade 6", "West")})
        self.assertEqual({t["username"] for t in o["teachers"]}, {"hod", "t1", "t2"})
        self.assertFalse(client_for(self.t1, self.a).get("/api/v1/timetable/options/").json()["can_edit"])