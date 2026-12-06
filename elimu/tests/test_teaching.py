from django.test import TestCase
from django.utils import timezone

from elimu.models import AuditLog, Subject, SubjectAssignment, TeachingDocument as TD, TenantMembership as TM

from .base import client_for, make_member, make_user, paid_tenant

B = "/api/v1/teaching"


class TeachingTests(TestCase):
    def setUp(self):
        self.year = timezone.localdate().year
        self.a, self.b = paid_tenant(name="A", knec_code="A1"), paid_tenant(name="B", knec_code="B1")
        self.t1 = make_user("t1"); make_member(self.t1, self.a, TM.Role.TEACHER)
        self.t2 = make_user("t2"); make_member(self.t2, self.a, TM.Role.TEACHER)
        self.hod = make_user("hod"); make_member(self.hod, self.a, TM.Role.HOD)
        self.head = make_user("head"); make_member(self.head, self.a, TM.Role.PRINCIPAL)
        self.par = make_user("par"); make_member(self.par, self.a, TM.Role.PARENT)
        self.maths = Subject.objects.create(tenant=self.a, name="Mathematics")
        self.eng = Subject.objects.create(tenant=self.a, name="English")
        SubjectAssignment.objects.create(tenant=self.a, user=self.t1, subject=self.maths, grade="Grade 8", stream="East")
        SubjectAssignment.objects.create(tenant=self.a, user=self.t2, subject=self.eng, grade="Grade 8", stream="East")
        self.c1, self.c2 = client_for(self.t1, self.a), client_for(self.t2, self.a)
        self.ch, self.cp = client_for(self.hod, self.a), client_for(self.head, self.a)

    def body(self, kind="LESSON", **over):
        content = {"topic": "Fractions", "outcomes": "Add fractions", "development": "Use pizza slices", "assessment": "Quiz",
                   "competencies": ["CRITICAL", "CREATIVITY"], "week": 2, "duration_min": 40} if kind == "LESSON" else \
                  {"weeks": [{"week": 1, "topic": "Numbers", "outcomes": "Count to 1000"}]}
        return {"kind": kind, "subject_id": self.maths.id, "grade": "Grade 8", "term": 3, "year": self.year, "title": "Fractions lesson", "content": content, **over}

    def make(self, client=None, **kw):
        r = (client or self.c1).post(f"{B}/docs/", self.body(**kw), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def act(self, doc, action, client, **body):
        return client.post(f"{B}/docs/{doc}/{action}/", body, format="json")

    def test_full_cycle_with_stamp(self):
        d = self.make()
        self.assertEqual(self.act(d, "submit", self.c1).status_code, 200)
        r = self.act(d, "approve", self.ch)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "APPROVED")
        det = self.c1.get(f"{B}/docs/{d}/").json()
        self.assertEqual(len(det["stamp"]), 64)
        self.assertTrue(det["stamp_ok"])
        self.assertTrue(self.c1.get(f"{B}/docs/{d}/verify/").json()["valid"])
        self.assertTrue(AuditLog.objects.filter(action="TEACHING_DOC_APPROVED").exists())

    def test_tampering_with_an_approved_plan_is_detected(self):
        d = self.make(); self.act(d, "submit", self.c1); self.act(d, "approve", self.cp)
        doc = TD.objects.get(pk=d); doc.content["topic"] = "Changed behind the scenes"; doc.save()
        self.assertFalse(self.c1.get(f"{B}/docs/{d}/verify/").json()["valid"])

    def test_approved_plan_is_locked_and_revision_creates_a_new_draft(self):
        d = self.make(); self.act(d, "submit", self.c1); self.act(d, "approve", self.ch)
        self.assertEqual(self.c1.put(f"{B}/docs/{d}/", self.body(), format="json").status_code, 403)
        self.assertEqual(self.c1.delete(f"{B}/docs/{d}/").status_code, 403)
        r = self.act(d, "revise", self.c1)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(TD.objects.get(pk=r.json()["id"]).version, 2)
        self.assertEqual(self.act(d, "revise", self.c1).status_code, 400)        # one revision at a time
        self.assertEqual(TD.objects.get(pk=d).status, "APPROVED")                # the approved one stays valid

    def test_return_with_note_then_edit_and_resubmit(self):
        d = self.make(); self.act(d, "submit", self.c1)
        self.assertEqual(self.act(d, "return", self.ch, note="no").status_code, 400)
        self.assertEqual(self.act(d, "return", self.ch, note="Add assessment methods").status_code, 200)
        self.assertEqual(self.c1.get(f"{B}/docs/{d}/").json()["review_note"], "Add assessment methods")
        self.assertEqual(self.c1.put(f"{B}/docs/{d}/", self.body(title="Fractions v2"), format="json").status_code, 200)
        self.assertEqual(self.act(d, "submit", self.c1).status_code, 200)

    def test_only_reviewers_review_and_never_their_own(self):
        d = self.make(); self.act(d, "submit", self.c1)
        self.assertEqual(self.act(d, "approve", self.c2).status_code, 404)       # another teacher cannot even see it
        mine = self.make(client=self.ch); self.act(mine, "submit", self.ch)
        self.assertEqual(self.act(mine, "approve", self.ch).status_code, 403)    # HOD cannot approve their own
        self.assertEqual(self.act(mine, "approve", self.cp).status_code, 200)    # the principal can

    def test_teacher_only_for_assigned_subject_and_principal_does_not_author(self):
        self.assertEqual(self.c1.post(f"{B}/docs/", self.body(subject_id=self.eng.id), format="json").status_code, 403)
        self.assertEqual(self.c1.post(f"{B}/docs/", self.body(grade="Grade 9"), format="json").status_code, 403)
        self.assertEqual(self.cp.post(f"{B}/docs/", self.body(), format="json").status_code, 403)

    def test_privacy_between_teachers_and_drafts(self):
        d = self.make()
        self.assertEqual(self.c2.get(f"{B}/docs/{d}/").status_code, 404)
        self.assertEqual(self.ch.get(f"{B}/docs/{d}/").status_code, 404)         # drafts are private even from the HOD
        self.act(d, "submit", self.c1)
        self.assertEqual(self.ch.get(f"{B}/docs/{d}/").status_code, 200)
        self.assertEqual(len(self.ch.get(f"{B}/docs/?scope=review").json()["results"]), 1)
        self.assertEqual(client_for(self.par, self.a).get(f"{B}/docs/").status_code, 403)

    def test_other_school_cannot_see_or_touch(self):
        d = self.make(); self.act(d, "submit", self.c1)
        other = make_user("hodb"); make_member(other, self.b, TM.Role.HOD)
        c = client_for(other, self.b)
        self.assertEqual(c.get(f"{B}/docs/{d}/").status_code, 404)
        self.assertEqual(self.act(d, "approve", c).status_code, 404)

    def test_content_validation(self):
        bad = lambda **c: self.c1.post(f"{B}/docs/", self.body(content=c), format="json").status_code
        self.assertEqual(bad(topic="x", surprise="y"), 400)
        self.assertEqual(bad(topic="x", competencies=["MAGIC"]), 400)
        self.assertEqual(bad(topic="x" * 500), 400)
        self.assertEqual(bad(topic="x", week=99), 400)
        self.assertEqual(bad(topic="x", lesson_date="02/03/2026"), 400)
        self.assertEqual(bad(topic=5), 400)
        sch = lambda weeks: self.c1.post(f"{B}/docs/", self.body(kind="SCHEME", content={"weeks": weeks}), format="json").status_code
        self.assertEqual(sch([{"week": 1}, {"week": 1}]), 400)
        self.assertEqual(sch([{"week": 0}]), 400)
        self.assertEqual(sch([{"week": n} for n in range(1, 22)]), 400)
        self.assertEqual(sch([{"week": 1, "topic": "ok"}]), 201)

    def test_cannot_submit_an_empty_plan(self):
        d = self.make(content={"topic": "only a topic"})
        self.assertEqual(self.act(d, "submit", self.c1).status_code, 400)

    def test_html_is_stored_as_plain_text(self):
        d = self.make(content={"topic": "<script>alert(1)</script>", "outcomes": "o", "development": "d", "assessment": "a"})
        self.assertEqual(self.c1.get(f"{B}/docs/{d}/").json()["content"]["topic"], "<script>alert(1)</script>")   # kept as text; the screen shows it as text

    def test_coverage(self):
        d = self.make(kind="SCHEME", content={"weeks": [{"week": 1, "topic": "T", "outcomes": "O"}]}, title="Maths scheme")
        self.act(d, "submit", self.c1); self.act(d, "approve", self.ch)
        l = self.make(); self.act(l, "submit", self.c1); self.act(l, "approve", self.ch)
        r = self.ch.get(f"{B}/coverage/?term=3&year={self.year}").json()
        self.assertEqual(r["summary"]["assignments"], 2)
        self.assertEqual(r["summary"]["scheme_coverage_pct"], 50.0)
        self.assertEqual(r["summary"]["lessons_approved"], 1)
        mine = self.c2.get(f"{B}/coverage/?term=3&year={self.year}").json()
        self.assertEqual([x["username"] for x in mine["rows"]], ["t2"])           # a teacher sees only their own line
        self.assertEqual(mine["rows"][0]["scheme"], "NONE")

    def test_options(self):
        o = self.c1.get(f"{B}/options/").json()
        self.assertEqual([(c["subject"], c["grade"]) for c in o["choices"]], [("Mathematics", "Grade 8")])
        self.assertTrue(self.ch.get(f"{B}/options/").json()["can_review"])
        self.assertFalse(self.cp.get(f"{B}/options/").json()["can_author"])