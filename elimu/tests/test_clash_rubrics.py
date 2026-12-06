import datetime as dt

from django.test import TestCase

from elimu.models import ClashAnswer, ClashSession, ClassAssignment, LearnerProfile, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant

QS = [{"text": "2 + 2 = ?", "options": ["3", "4"], "correct_index": 1, "time_limit_s": 10},
      {"text": "Capital of Kenya?", "options": ["Nairobi", "Kisumu", "Mombasa"], "correct_index": 0}]


def learner(tenant, n, grade="Grade 8", stream="East"):
    return LearnerProfile.objects.create(
        tenant=tenant, admission_number=f"ADM-2026-{n:04d}", full_name=f"Learner {n}", date_of_birth=dt.date(2012, 1, 1),
        grade=grade, stream=stream, guardian_name="G", guardian_phone="+254712345678", kdpa_consent_signed=True)


class ClashHttpTests(TestCase):
    def setUp(self):
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.t = make_user("t"); make_member(self.t, self.a, TM.Role.TEACHER)
        self.t2 = make_user("t2"); make_member(self.t2, self.a, TM.Role.TEACHER)
        self.kid = make_user("kid"); self.kid.first_name, self.kid.last_name = "Wanjiru", "Kamau"; self.kid.save(); make_member(self.kid, self.a, TM.Role.LEARNER)
        self.kid2 = make_user("kid2"); self.kid2.first_name, self.kid2.last_name = "Otieno", "Odhiambo"; self.kid2.save(); make_member(self.kid2, self.a, TM.Role.LEARNER)
        self.far = make_user("far"); make_member(self.far, self.b, TM.Role.LEARNER)

    def make(self):
        r = client_for(self.t, self.a).post("/api/v1/clash/sessions/", {"title": "Maths blitz", "questions": QS}, format="json")
        self.assertEqual(r.status_code, 201)
        return r.json()

    def test_create_and_learner_cannot(self):
        s = self.make()
        self.assertEqual(len(s["pin"]), 6)
        self.assertEqual(s["question_list"][0]["correct_index"], 1)
        self.assertEqual(client_for(self.kid, self.a).post("/api/v1/clash/sessions/", {"title": "x", "questions": QS}, format="json").status_code, 403)

    def test_validation(self):
        c = client_for(self.t, self.a)
        bad = [{"text": "Q?", "options": ["a"], "correct_index": 0}]
        self.assertEqual(c.post("/api/v1/clash/sessions/", {"title": "Quiz", "questions": bad}, format="json").status_code, 400)
        bad = [{"text": "Question", "options": ["a", "b"], "correct_index": 5}]
        self.assertEqual(c.post("/api/v1/clash/sessions/", {"title": "Quiz", "questions": bad}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/v1/clash/sessions/", {"title": "", "questions": QS}, format="json").status_code, 400)

    def test_join_is_school_scoped(self):
        s = self.make()
        self.assertEqual(client_for(self.kid, self.a).get(f"/api/v1/clash/join/{s['pin']}/").status_code, 200)
        self.assertEqual(client_for(self.far, self.b).get(f"/api/v1/clash/join/{s['pin']}/").status_code, 404)

    def test_other_teacher_cannot_see_or_end(self):
        s = self.make()
        c = client_for(self.t2, self.a)
        self.assertEqual(c.get(f"/api/v1/clash/sessions/{s['pin']}/").status_code, 404)
        self.assertEqual(c.post(f"/api/v1/clash/sessions/{s['pin']}/end/").status_code, 404)

    def test_results_masked_for_learners_full_for_host(self):
        s = self.make()
        sess = ClashSession.objects.get(pin=s["pin"])
        q1, q2 = list(sess.questions.order_by("order"))
        ClashAnswer.objects.create(question=q1, user=self.kid, chosen_index=1, correct=True, elapsed_ms=1000, points=900)
        ClashAnswer.objects.create(question=q2, user=self.kid, chosen_index=0, correct=True, elapsed_ms=2000, points=800)
        ClashAnswer.objects.create(question=q1, user=self.kid2, chosen_index=0, correct=False, elapsed_ms=2000, points=0)
        r = client_for(self.kid2, self.a).get(f"/api/v1/clash/results/{s['pin']}/").json()
        self.assertEqual(r["results"][0]["name"], "Wanjiru K.")
        self.assertNotIn("user_id", r["results"][0])
        self.assertEqual(r["me"]["rank"], 2)
        h = client_for(self.t, self.a).get(f"/api/v1/clash/results/{s['pin']}/").json()
        self.assertEqual(h["results"][0]["name"], "Wanjiru Kamau")
        self.assertEqual(h["per_question"][0]["answered"], 2)

    def test_end_and_delete_rules(self):
        s = self.make()
        c = client_for(self.t, self.a)
        self.assertEqual(c.post(f"/api/v1/clash/sessions/{s['pin']}/end/").json()["status"], "ENDED")
        self.assertEqual(c.delete(f"/api/v1/clash/sessions/{s['pin']}/").status_code, 204)


class RubricTests(TestCase):
    def setUp(self):
        self.a = paid_tenant(name="A", knec_code="A1")
        self.t = make_user("t"); make_member(self.t, self.a, TM.Role.TEACHER)
        self.o = make_user("o"); make_member(self.o, self.a, TM.Role.TEACHER)
        self.p = make_user("p"); make_member(self.p, self.a, TM.Role.PRINCIPAL)
        ClassAssignment.objects.create(tenant=self.a, user=self.t, grade="Grade 8", stream="East")
        self.l1 = learner(self.a, 1)

    def create(self, user=None):
        r = client_for(user or self.t, self.a).post("/api/v1/rubrics/", {
            "title": "Science project", "grade": "Grade 8", "stream": "East", "criteria": ["Plans the work", "Presents findings"]}, format="json")
        return r

    def test_create_score_and_overall(self):
        r = self.create()
        self.assertEqual(r.status_code, 201)
        c = client_for(self.t, self.a)
        d = c.get(f"/api/v1/rubrics/{r.json()['id']}/").json()
        c1, c2 = [x["id"] for x in d["criteria_list"]]
        res = c.post(f"/api/v1/rubrics/{d['id']}/", {"entries": [{"learner_id": str(self.l1.id), "ratings": {str(c1): "EE", str(c2): "ME"}}]}, format="json")
        self.assertEqual(res.json()["saved"], 2)
        row = c.get(f"/api/v1/rubrics/{d['id']}/").json()["rows"][0]
        self.assertEqual(row["overall"], "EE")  # mean 3.5
        self.assertTrue(row["complete"])

    def test_unassigned_teacher_cannot_create_or_see(self):
        self.assertEqual(self.create(self.o).status_code, 403)
        rid = self.create().json()["id"]
        self.assertEqual(client_for(self.o, self.a).get(f"/api/v1/rubrics/{rid}/").status_code, 404)
        self.assertEqual(client_for(self.p, self.a).get(f"/api/v1/rubrics/{rid}/").status_code, 200)

    def test_bad_rating_refused(self):
        d = client_for(self.t, self.a).get(f"/api/v1/rubrics/{self.create().json()['id']}/").json()
        cid = str(d["criteria_list"][0]["id"])
        r = client_for(self.t, self.a).post(f"/api/v1/rubrics/{d['id']}/", {"entries": [{"learner_id": str(self.l1.id), "ratings": {cid: "ZZ"}}]}, format="json")
        self.assertEqual(r.status_code, 400)