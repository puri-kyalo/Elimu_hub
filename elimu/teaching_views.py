"""e-Teaching: schemes of work and lesson plans. Teachers write, the HOD or principal approves, approval seals with a SHA-256 e-stamp."""
import copy
import datetime as dt
from collections import defaultdict

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import MethodNotAllowed, NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER, IsTeachingStaff, R
from .audit import log_event
from .competency_views import _term_year
from .grading import COMPETENCIES, COMPETENCY_CODES
from .models import GradeLevel, Subject, SubjectAssignment, TeachingDocument as TD

REVIEWERS = {R.HOD, R.PRINCIPAL}
MAX_WEEKS = 20
SCHEME_WEEK_TEXT = {"topic": 200, "outcomes": 1500, "activities": 1500, "resources": 500, "assessment": 500}
LESSON_TEXT = {"topic": 200, "strand": 200, "sub_strand": 200, "outcomes": 2000, "inquiry_question": 300, "values": 200, "intro": 2000,
               "development": 2000, "conclusion": 2000, "resources": 1000, "assessment": 1000, "reflection": 2000}


def _text(value, limit, field):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError({"content": f"'{field}' must be text."})
    value = value.strip()
    if len(value) > limit:
        raise ValidationError({"content": f"'{field}' is too long (limit {limit} characters)."})
    return value


def clean_content(kind, raw):
    if not isinstance(raw, dict):
        raise ValidationError({"content": "Content must be an object."})
    if kind == TD.Kind.SCHEME:
        extra = set(raw) - {"weeks"}
        weeks_in = raw.get("weeks", [])
        if extra or not isinstance(weeks_in, list) or len(weeks_in) > MAX_WEEKS:
            raise ValidationError({"content": f"A scheme has a list of up to {MAX_WEEKS} weeks."})
        weeks, seen = [], set()
        for w in weeks_in:
            if not isinstance(w, dict) or set(w) - (set(SCHEME_WEEK_TEXT) | {"week"}):
                raise ValidationError({"content": "Each week must be an object with the standard fields."})
            n = w.get("week")
            if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= MAX_WEEKS or n in seen:
                raise ValidationError({"content": "Each week needs its own number from 1 to 20."})
            seen.add(n)
            weeks.append({"week": n, **{k: _text(w.get(k), lim, k) for k, lim in SCHEME_WEEK_TEXT.items()}})
        return {"weeks": sorted(weeks, key=lambda x: x["week"])}
    extra = set(raw) - (set(LESSON_TEXT) | {"competencies", "week", "lesson_date", "duration_min"})
    if extra:
        raise ValidationError({"content": "Unknown field in the lesson plan."})
    out = {k: _text(raw.get(k), lim, k) for k, lim in LESSON_TEXT.items()}
    comps = raw.get("competencies", [])
    if not isinstance(comps, list) or any(c not in COMPETENCY_CODES for c in comps):
        raise ValidationError({"content": "Unknown core competency."})
    out["competencies"] = [c for c in COMPETENCY_CODES if c in comps]
    week = raw.get("week")
    if week not in (None, ""):
        if not isinstance(week, int) or isinstance(week, bool) or not 1 <= week <= MAX_WEEKS:
            raise ValidationError({"content": "Week must be 1 to 20."})
        out["week"] = week
    day = raw.get("lesson_date")
    if day not in (None, ""):
        try:
            out["lesson_date"] = dt.date.fromisoformat(str(day)).isoformat()
        except ValueError:
            raise ValidationError({"content": "Lesson date must look like 2026-02-03."})
    mins = raw.get("duration_min")
    if mins not in (None, ""):
        if not isinstance(mins, int) or isinstance(mins, bool) or not 10 <= mins <= 240:
            raise ValidationError({"content": "Duration must be 10 to 240 minutes."})
        out["duration_min"] = mins
    return out


def _problems_for_submit(doc):
    c = doc.content
    if doc.kind == TD.Kind.SCHEME:
        ok = [w for w in c.get("weeks", []) if w.get("topic") and w.get("outcomes")]
        return [] if ok else ["Add at least one week with a topic and learning outcomes."]
    miss = [label for key, label in (("topic", "topic"), ("outcomes", "learning outcomes"), ("development", "lesson development"), ("assessment", "assessment")) if not c.get(key)]
    return [f"Fill in: {', '.join(miss)}."] if miss else []


def _may_author(m, subject, grade):
    if m.role == R.PRINCIPAL:
        raise PermissionDenied("The principal reviews plans. Teachers and heads of department write them.")
    if m.role == R.HOD:
        return
    if not SubjectAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user, subject=subject, grade=grade).exists():
        raise PermissionDenied("You are not assigned to teach this subject in this grade.")


def _visible(m):
    qs = TD.objects.filter(tenant_id=m.tenant_id)
    if m.role == R.TEACHER:
        return qs.filter(author=m.user)
    return qs.filter(Q(author=m.user) | ~Q(status=TD.Status.DRAFT))


def _get(m, pk, for_update=False):
    qs = _visible(m).select_related("subject", "author", "reviewed_by")
    if for_update:
        qs = qs.select_for_update(of=("self",))
    doc = qs.filter(pk=pk).first()
    if doc is None:
        raise NotFound("Document not found.")
    return doc


def _name(u):
    return (u.get_full_name() or u.username) if u else ""


def _summary(d):
    ok = d.stamp_ok
    return {"id": str(d.id), "kind": d.kind, "kind_name": d.get_kind_display(), "title": d.title, "subject": d.subject.name, "subject_id": d.subject_id,
            "grade": d.grade, "term": d.term, "year": d.year, "status": d.status, "status_name": d.get_status_display(), "version": d.version,
            "author": _name(d.author), "author_username": d.author.username, "review_note": d.review_note,
            "submitted_at": d.submitted_at.isoformat() if d.submitted_at else None, "reviewed_by": _name(d.reviewed_by),
            "reviewed_at": d.reviewed_at.isoformat() if d.reviewed_at else None, "stamp_code": d.stamp[:12].upper() if d.status == TD.Status.APPROVED else "",
            "stamp_ok": ok if d.status == TD.Status.APPROVED else None, "updated_at": d.updated_at.isoformat()}


def _meta(m, data):
    grade = str(data.get("grade", ""))
    if grade not in GradeLevel.values:
        raise ValidationError({"grade": "Choose a grade."})
    subject = Subject.objects.filter(tenant_id=m.tenant_id, pk=data.get("subject_id") if str(data.get("subject_id", "")).isdigit() else 0).first()
    if subject is None:
        raise ValidationError({"subject_id": "Choose a subject."})
    term, year = _term_year(data)
    title = str(data.get("title", "")).strip()
    if not 3 <= len(title) <= 150:
        raise ValidationError({"title": "Give it a title of 3 to 150 characters."})
    _may_author(m, subject, grade)
    return subject, grade, term, year, title


class TeachingOptionsView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        subjects = list(Subject.objects.filter(tenant_id=m.tenant_id))
        if m.role == R.TEACHER:
            pairs = sorted({(a.subject_id, a.grade) for a in SubjectAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user)},
                           key=lambda p: (GRADE_ORDER.get(p[1], 99), p[0]))
            names = {s.id: s.name for s in subjects}
            choices = [{"subject_id": s, "subject": names[s], "grade": g} for s, g in pairs if s in names]
        elif m.role == R.HOD:
            choices = [{"subject_id": s.id, "subject": s.name, "grade": g} for s in subjects for g in GradeLevel.values]
        else:
            choices = []
        return Response({"role": m.role, "can_author": m.role != R.PRINCIPAL, "can_review": m.role in REVIEWERS, "choices": choices,
                         "competencies": [{"code": c, "name": n} for c, n in COMPETENCIES], "year": timezone.localdate().year})


class TeachingDocListView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        qs = _visible(m).select_related("subject", "author", "reviewed_by")
        q = request.query_params
        if q.get("kind") in TD.Kind.values:
            qs = qs.filter(kind=q["kind"])
        if q.get("status") in TD.Status.values:
            qs = qs.filter(status=q["status"])
        if q.get("scope") == "mine":
            qs = qs.filter(author=m.user)
        elif q.get("scope") == "review":
            qs = qs.filter(status=TD.Status.SUBMITTED).exclude(author=m.user)
        return Response({"results": [_summary(d) for d in qs[:200]]})

    def post(self, request):
        m = request.active_membership
        kind = str(request.data.get("kind", ""))
        if kind not in TD.Kind.values:
            raise ValidationError({"kind": "Choose scheme of work or lesson plan."})
        subject, grade, term, year, title = _meta(m, request.data)
        content = clean_content(kind, request.data.get("content", {}))
        d = TD.objects.create(tenant_id=m.tenant_id, author=m.user, kind=kind, subject=subject, grade=grade, term=term, year=year, title=title, content=content)
        log_event(action="TEACHING_DOC_CREATED", object_type="TeachingDocument", object_id=str(d.id), request=request, tenant_id=m.tenant_id,
                  metadata={"kind": kind, "subject": subject.name, "grade": grade})
        return Response({"id": str(d.id)}, status=201)


class TeachingDocDetailView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request, pk):
        d = _get(request.active_membership, pk)
        return Response({**_summary(d), "content": d.content, "stamp": d.stamp if d.status == TD.Status.APPROVED else "", "mine": d.author_id == request.user.id})

    def put(self, request, pk):
        m = request.active_membership
        with transaction.atomic():
            d = _get(m, pk, for_update=True)
            if d.author_id != request.user.id or d.status not in (TD.Status.DRAFT, TD.Status.RETURNED):
                raise PermissionDenied("Only the author can edit, and only a draft or a returned document. Approved plans are locked.")
            subject, grade, term, year, title = _meta(m, request.data)
            d.subject, d.grade, d.term, d.year, d.title = subject, grade, term, year, title
            d.content = clean_content(d.kind, request.data.get("content", {}))
            d.status = TD.Status.DRAFT
            d.save()
        return Response({"id": str(d.id)})

    def delete(self, request, pk):
        m = request.active_membership
        with transaction.atomic():
            d = _get(m, pk, for_update=True)
            if d.author_id != request.user.id or d.status not in (TD.Status.DRAFT, TD.Status.RETURNED):
                raise PermissionDenied("Only the author can delete a draft or a returned document.")
            log_event(action="TEACHING_DOC_DELETED", object_type="TeachingDocument", object_id=str(d.id), request=request, tenant_id=m.tenant_id, metadata={"title": d.title})
            d.delete()
        return Response(status=204)


class TeachingDocActionView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def post(self, request, pk, action):
        m = request.active_membership
        if action not in ("submit", "approve", "return", "revise"):
            raise NotFound()
        with transaction.atomic():
            d = _get(m, pk, for_update=True)
            mine = d.author_id == request.user.id
            if action == "submit":
                if not mine or d.status not in (TD.Status.DRAFT, TD.Status.RETURNED):
                    raise PermissionDenied("Only the author can submit a draft or a returned document.")
                problems = _problems_for_submit(d)
                if problems:
                    raise ValidationError({"detail": problems[0]})
                d.status, d.submitted_at, d.review_note = TD.Status.SUBMITTED, timezone.now(), ""
                d.save()
                event = "TEACHING_DOC_SUBMITTED"
            elif action in ("approve", "return"):
                if m.role not in REVIEWERS:
                    raise PermissionDenied("Only the head of department or the principal can review.")
                if mine:
                    raise PermissionDenied("You cannot review your own document.")
                if d.status != TD.Status.SUBMITTED:
                    raise ValidationError({"detail": "This document is not waiting for approval."})
                if action == "approve":
                    d.status, d.reviewed_by, d.reviewed_at, d.review_note = TD.Status.APPROVED, request.user, timezone.now().replace(microsecond=0), ""
                    d.stamp = d.compute_stamp()
                    event = "TEACHING_DOC_APPROVED"
                else:
                    note = str(request.data.get("note", "")).strip()
                    if not 5 <= len(note) <= 300:
                        raise ValidationError({"note": "Say what needs to change, in 5 to 300 characters."})
                    d.status, d.reviewed_by, d.reviewed_at, d.review_note = TD.Status.RETURNED, request.user, timezone.now().replace(microsecond=0), note
                    event = "TEACHING_DOC_RETURNED"
                d.save()
            else:  # revise
                if not mine or d.status != TD.Status.APPROVED:
                    raise PermissionDenied("Only the author can revise their approved plan.")
                if TD.objects.filter(supersedes=d).exclude(status=TD.Status.APPROVED).exists():
                    raise ValidationError({"detail": "A revision of this plan is already in progress."})
                new = TD.objects.create(tenant_id=d.tenant_id, author=d.author, kind=d.kind, subject=d.subject, grade=d.grade, term=d.term, year=d.year,
                                        title=d.title, content=copy.deepcopy(d.content), version=d.version + 1, supersedes=d)
                log_event(action="TEACHING_DOC_REVISED", object_type="TeachingDocument", object_id=str(new.id), request=request, tenant_id=m.tenant_id, metadata={"from": str(d.id)})
                return Response({"id": str(new.id)}, status=201)
        log_event(action=event, object_type="TeachingDocument", object_id=str(d.id), request=request, tenant_id=m.tenant_id,
                  metadata={"kind": d.kind, "subject": d.subject.name, "grade": d.grade, "author": d.author.username, **({"stamp": d.stamp[:12]} if action == "approve" else {})})
        return Response(_summary(d))


class TeachingDocVerifyView(APIView):
    """Recompute the e-stamp from the stored content and compare it with the stamp issued at approval."""
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request, pk):
        d = _get(request.active_membership, pk)
        if d.status != TD.Status.APPROVED:
            raise ValidationError({"detail": "Only approved documents carry an e-stamp."})
        return Response({"valid": d.stamp_ok, "stamp": d.stamp, "stamp_code": d.stamp[:12].upper(), "approved_by": _name(d.reviewed_by),
                         "approved_at": d.reviewed_at.isoformat()})


class TeachingCoverageView(APIView):
    """Who has an approved scheme of work this term, and how many lesson plans are approved. Counts of submissions only; it is not the TSC TPAD2 appraisal."""
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"
    ORDER = {"APPROVED": 4, "SUBMITTED": 3, "RETURNED": 2, "DRAFT": 1}

    def get(self, request):
        m = request.active_membership
        term, year = _term_year(request.query_params)
        asg = SubjectAssignment.objects.filter(tenant_id=m.tenant_id).select_related("user", "subject")
        if m.role == R.TEACHER:
            asg = asg.filter(user=m.user)
        pairs = {(a.user_id, a.subject_id, a.grade): a for a in asg}
        docs = TD.objects.filter(tenant_id=m.tenant_id, term=term, year=year, author_id__in={k[0] for k in pairs})
        best, lessons = {}, defaultdict(lambda: defaultdict(int))
        for d in docs:
            key = (d.author_id, d.subject_id, d.grade)
            if d.kind == TD.Kind.SCHEME and self.ORDER[d.status] > self.ORDER.get(best.get(key, ""), 0):
                best[key] = d.status
            elif d.kind == TD.Kind.LESSON:
                lessons[key][d.status] += 1
        rows = [{"teacher": _name(a.user), "username": a.user.username, "subject": a.subject.name, "grade": a.grade,
                 "scheme": best.get(k, "NONE"), "lessons_approved": lessons[k]["APPROVED"], "lessons_waiting": lessons[k]["SUBMITTED"]}
                for k, a in sorted(pairs.items(), key=lambda kv: (_name(kv[1].user), GRADE_ORDER.get(kv[0][2], 99), kv[1].subject.name))]
        total, done = len(rows), sum(r["scheme"] == "APPROVED" for r in rows)
        return Response({"term": term, "year": year, "rows": rows, "summary": {
            "assignments": total, "schemes_approved": done, "scheme_coverage_pct": round(done * 100 / total, 1) if total else None,
            "lessons_approved": sum(r["lessons_approved"] for r in rows), "lessons_waiting": sum(r["lessons_waiting"] for r in rows)}})