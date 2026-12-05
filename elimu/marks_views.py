"""e-Records marks: subjects, assessments and marks entry. Teachers can enter marks only for subjects and classes assigned to them."""
import datetime as dt
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER, STREAM_RE, IsTeachingStaff, R, _class_params
from .audit import log_event
from .grading import cbc_level
from .models import Assessment, GradeLevel, LearnerProfile, Mark, Subject, SubjectAssignment

MAX_OUT_OF = 1000


def _class_rows(m):
    """(subject, grade, stream) combinations the caller may enter marks for."""
    learners = list(LearnerProfile.objects.filter(tenant_id=m.tenant_id).values_list("grade", "stream"))
    counts = {}
    for key in learners:
        counts[key] = counts.get(key, 0) + 1
    if m.role == R.TEACHER:
        mine = SubjectAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user).select_related("subject")
        return [(a.subject, a.grade, a.stream, counts.get((a.grade, a.stream), 0)) for a in mine]
    subjects = list(Subject.objects.filter(tenant_id=m.tenant_id))
    return [(s, g, st, n) for s in subjects for (g, st), n in counts.items()]


def _may_mark(m, subject_id, grade, stream=None) -> bool:
    if m.role in {R.HOD, R.PRINCIPAL}:
        return Subject.objects.filter(pk=subject_id, tenant_id=m.tenant_id).exists()
    q = SubjectAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user, subject_id=subject_id, grade=grade)
    return (q.filter(stream=stream) if stream else q).exists()


def _fmt(score) -> str:
    """68.00 -> '68', 68.50 -> '68.5' (never scientific notation)."""
    text = format(score, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _score(value):
    """None means 'did not sit'. Otherwise a number with at most 2 decimals."""
    if value is None or str(value).strip() == "":
        return None
    try:
        d = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValidationError({"entries": "Marks must be numbers."})
    if not d.is_finite() or d != d.quantize(Decimal("0.01")):
        raise ValidationError({"entries": "Marks can have at most 2 decimal places."})
    return d


class MarkClassesView(APIView):
    """GET /marks/classes/ : what the signed-in teacher can enter marks for."""

    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        rows = [{"subject_id": s.id, "subject": s.name, "grade": g, "stream": st, "learners": n}
                for s, g, st, n in _class_rows(m)]
        rows.sort(key=lambda r: (r["subject"], GRADE_ORDER.get(r["grade"], 99), r["stream"]))
        return Response({"results": rows, "year": timezone.localdate().year})


class AssessmentView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        grade, _ = _class_params({"grade": request.query_params.get("grade"), "stream": "x"})
        subject_id = request.query_params.get("subject")
        if not str(subject_id or "").isdigit() or not _may_mark(m, int(subject_id), grade):
            raise PermissionDenied("You do not teach this subject in this grade.")
        rows = Assessment.objects.filter(tenant_id=m.tenant_id, subject_id=subject_id, grade=grade)[:100]
        return Response({"results": [{"id": a.id, "name": a.name, "term": a.term, "year": a.year, "out_of": a.out_of,
                                      "kind": a.kind, "weight": a.weight} for a in rows]})

    def post(self, request):
        m = request.active_membership
        d = request.data
        grade, _ = _class_params({"grade": d.get("grade"), "stream": "x"})
        subject_id = d.get("subject_id")
        if not isinstance(subject_id, int) or not _may_mark(m, subject_id, grade):
            raise PermissionDenied("You do not teach this subject in this grade.")
        name = str(d.get("name", "")).strip()
        if not (3 <= len(name) <= 100):
            raise ValidationError({"name": "Give the assessment a name of 3 to 100 characters."})
        try:
            term, year, out_of = int(d.get("term")), int(d.get("year")), int(d.get("out_of"))
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Term, year and 'out of' must be whole numbers."})
        if term not in (1, 2, 3):
            raise ValidationError({"term": "Term must be 1, 2 or 3."})
        if not (2000 <= year <= timezone.localdate().year + 1):
            raise ValidationError({"year": "Year looks wrong."})
        if not (1 <= out_of <= MAX_OUT_OF):
            raise ValidationError({"out_of": f"'Out of' must be between 1 and {MAX_OUT_OF}."})
        kind = str(d.get("kind", "OTHER"))
        if kind not in {"CAT", "MIDTERM", "SBA", "ENDTERM", "OTHER"}:
            raise ValidationError({"kind": "Unknown assessment type."})
        try:
            weight = int(d.get("weight", 0) or 0)
        except (TypeError, ValueError):
            raise ValidationError({"weight": "Weight must be a whole number."})
        if not (0 <= weight <= 100):
            raise ValidationError({"weight": "Weight must be between 0 and 100."})
        used = sum(Assessment.objects.filter(tenant_id=m.tenant_id, subject_id=subject_id, grade=grade, term=term, year=year)
                   .values_list("weight", flat=True))
        if used + weight > 100:
            raise ValidationError({"weight": f"The weights for this subject and term would add up to {used + weight}%. The limit is 100% ({used}% already used)."})
        try:
            a = Assessment.objects.create(tenant_id=m.tenant_id, subject_id=subject_id, grade=grade, name=name,
                                          term=term, year=year, out_of=out_of, kind=kind, weight=weight, created_by=request.user)
        except IntegrityError:
            raise ValidationError({"name": "This assessment already exists for that subject, grade, term and year."})
        log_event(action="ASSESSMENT_CREATED", object_type="Assessment", object_id=a.pk, request=request,
                  tenant_id=m.tenant_id, metadata={"name": name, "grade": grade, "term": term, "year": year, "out_of": out_of, "kind": kind, "weight": weight})
        return Response({"id": a.id, "name": a.name, "term": a.term, "year": a.year, "out_of": a.out_of,
                         "kind": a.kind, "weight": a.weight}, status=201)


class MarksEntryView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def _load(self, request, src):
        m = request.active_membership
        aid = src.get("assessment")
        if not str(aid or "").isdigit():
            raise ValidationError({"assessment": "Choose an assessment."})
        a = Assessment.objects.select_related("subject").filter(pk=int(aid), tenant_id=m.tenant_id).first()
        stream = str(src.get("stream", "")).strip()
        if a is None or not STREAM_RE.match(stream):
            raise ValidationError({"assessment": "Unknown assessment or stream."})
        if not _may_mark(m, a.subject_id, a.grade, stream):
            raise PermissionDenied("You do not teach this subject in this class.")
        return m, a, stream

    def get(self, request):
        m, a, stream = self._load(request, request.query_params)
        learners = list(LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=a.grade, stream=stream).order_by("full_name"))
        marks = {mk.learner_id: mk for mk in Mark.objects.filter(assessment=a, learner__in=learners)}
        rows = []
        for l in learners:
            mk = marks.get(l.id)
            row = {"learner_id": str(l.id), "admission_number": l.admission_number, "full_name": l.full_name, "score": None, "level": "", "percent": None}
            if mk:
                info = cbc_level(mk.score, a.out_of, a.grade)
                row.update(score=_fmt(mk.score),
                           level=info["level"], percent=info["percent"])
            rows.append(row)
        return Response({"assessment": {"id": a.id, "name": a.name, "subject": a.subject.name, "grade": a.grade,
                                        "term": a.term, "year": a.year, "out_of": a.out_of}, "stream": stream, "rows": rows})

    def post(self, request):
        m, a, stream = self._load(request, request.data)
        entries = request.data.get("entries")
        if not isinstance(entries, list) or len(entries) > 200:
            raise ValidationError({"entries": "Send a list of learners (at most 200)."})
        learners = {str(l.id): l for l in LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=a.grade, stream=stream)}
        wanted = {}
        for e in entries:
            if not isinstance(e, dict):
                raise ValidationError({"entries": "Each entry must be an object."})
            lid = str(e.get("learner_id", ""))
            if lid not in learners:
                raise ValidationError({"entries": "A learner in the list does not belong to this class."})
            if lid in wanted:
                raise ValidationError({"entries": "A learner appears twice."})
            score = _score(e.get("score"))
            if score is not None and not (0 <= score <= a.out_of):
                raise ValidationError({"entries": f"Marks must be between 0 and {a.out_of}."})
            wanted[lid] = score

        created = changed = cleared = 0
        events = []
        with transaction.atomic():
            existing = {str(mk.learner_id): mk for mk in Mark.objects.select_for_update().filter(assessment=a, learner_id__in=list(learners))}
            for lid, score in wanted.items():
                mk = existing.get(lid)
                adm = learners[lid].admission_number
                if mk is None and score is not None:
                    Mark.objects.create(tenant_id=m.tenant_id, assessment=a, learner=learners[lid], score=score,
                                        entered_by=request.user, updated_by=request.user)
                    created += 1
                elif mk is not None and score is None:
                    events.append((adm, str(mk.score), None))
                    mk.delete()
                    cleared += 1
                elif mk is not None and mk.score != score:
                    events.append((adm, str(mk.score), str(score)))
                    mk.score, mk.updated_by = score, request.user
                    mk.save(update_fields=["score", "updated_by", "updated_at"])
                    changed += 1
        for adm, old, new in events:
            log_event(action="MARK_CORRECTED", object_type="Mark", object_id=adm, request=request, tenant_id=m.tenant_id,
                      metadata={"assessment": a.pk, "from": old, "to": new})
        log_event(action="MARKS_SUBMITTED", object_type="Assessment", object_id=a.pk, request=request, tenant_id=m.tenant_id,
                  metadata={"stream": stream, "created": created, "changed": changed, "cleared": cleared})
        return Response({"created": created, "changed": changed, "cleared": cleared})