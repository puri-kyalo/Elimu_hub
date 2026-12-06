"""CBC rubrics. A teacher writes a few criteria for a task and scores each learner EE/ME/AE/BE on each one."""
from django.db import transaction
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER, IsTeachingStaff, R, _class_params, _may_take_class
from .audit import log_event
from .grading import RATING_POINTS
from .models import ClassAssignment, LearnerProfile, Rubric, RubricCriterion, RubricRating, Subject, SubjectAssignment

LEVELS = set(RATING_POINTS)
MAX_CRITERIA = 8


def overall_level(levels):
    """Average the 4-3-2-1 points of the rated criteria and name the level. None when nothing is rated."""
    pts = [RATING_POINTS[l] for l in levels if l in RATING_POINTS]
    if not pts:
        return None
    mean = sum(pts) / len(pts)
    return "EE" if mean >= 3.5 else "ME" if mean >= 2.5 else "AE" if mean >= 1.5 else "BE"


def _may_use_class(m, grade, stream):
    return _may_take_class(m, grade, stream) or SubjectAssignment.objects.filter(
        tenant_id=m.tenant_id, user=m.user, grade=grade, stream=stream).exists()


def _row(r):
    return {"id": r.pk, "title": r.title, "grade": r.grade, "stream": r.stream,
            "subject": r.subject.name if r.subject_id else "", "criteria": r.criteria.count(),
            "created_by": (r.created_by.get_full_name() or r.created_by.username) if r.created_by_id else "",
            "created_at": r.created_at.isoformat()}


def _get_rubric(request, pk):
    m = request.active_membership
    r = Rubric.objects.filter(tenant_id=m.tenant_id, pk=pk).select_related("subject", "created_by").first()
    if r is None:
        raise NotFound("No such rubric.")
    if m.role == R.TEACHER and r.created_by_id != request.user.pk:
        raise NotFound("No such rubric.")
    return r


class RubricListView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        qs = Rubric.objects.filter(tenant_id=m.tenant_id).select_related("subject", "created_by")
        if m.role == R.TEACHER:
            qs = qs.filter(created_by=request.user)
        subjects = [s.name for s in Subject.objects.filter(tenant_id=m.tenant_id)]
        if m.role == R.TEACHER:
            pairs = set(ClassAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("grade", "stream"))
            pairs |= set(SubjectAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("grade", "stream"))
        else:
            pairs = set(LearnerProfile.objects.filter(tenant_id=m.tenant_id).values_list("grade", "stream"))
        classes = [{"grade": g, "stream": st} for g, st in sorted(pairs, key=lambda p: (GRADE_ORDER.get(p[0], 99), p[1]))]
        return Response({"results": [_row(r) for r in qs[:60]], "subjects": subjects, "classes": classes})

    def post(self, request):
        m = request.active_membership
        title = str(request.data.get("title", "")).strip()
        if not 3 <= len(title) <= 120:
            raise ValidationError({"title": "Give the rubric a name (3 to 120 characters)."})
        grade, stream = _class_params(request.data)
        if not _may_use_class(m, grade, stream):
            raise PermissionDenied("You are not assigned to this class.")
        crit = request.data.get("criteria")
        if not isinstance(crit, list) or not 1 <= len(crit) <= MAX_CRITERIA:
            raise ValidationError({"criteria": f"Add 1 to {MAX_CRITERIA} criteria."})
        texts = [str(c).strip() for c in crit]
        if any(not 3 <= len(t) <= 200 for t in texts):
            raise ValidationError({"criteria": "Each criterion needs 3 to 200 characters."})
        subject = None
        sname = str(request.data.get("subject", "")).strip()
        if sname:
            subject = Subject.objects.filter(tenant_id=m.tenant_id, name=sname).first()
            if subject is None:
                raise ValidationError({"subject": "Choose a subject from the list."})
        with transaction.atomic():
            r = Rubric.objects.create(tenant_id=m.tenant_id, title=title, subject=subject, grade=grade, stream=stream,
                                      created_by=request.user)
            RubricCriterion.objects.bulk_create([RubricCriterion(rubric=r, order=i, text=t) for i, t in enumerate(texts, 1)])
        log_event(action="RUBRIC_CREATED", object_type="Rubric", object_id=str(r.pk), request=request,
                  tenant_id=m.tenant_id, metadata={"criteria": len(texts)})
        return Response(_row(r), status=201)


class RubricDetailView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request, pk):
        m = request.active_membership
        r = _get_rubric(request, pk)
        crit = list(r.criteria.all())
        learners = list(LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=r.grade, stream=r.stream).order_by("full_name"))
        have = {}
        for lid, cid, level in RubricRating.objects.filter(criterion__rubric=r).values_list("learner_id", "criterion_id", "level"):
            have.setdefault(lid, {})[str(cid)] = level
        rows = []
        for l in learners:
            ratings = have.get(l.id, {})
            rows.append({"learner_id": str(l.id), "admission_number": l.admission_number, "full_name": l.full_name,
                         "ratings": ratings, "overall": overall_level(ratings.values()),
                         "complete": len(ratings) == len(crit)})
        return Response({**_row(r), "criteria_list": [{"id": c.pk, "text": c.text} for c in crit], "rows": rows})

    def post(self, request, pk):
        m = request.active_membership
        r = _get_rubric(request, pk)
        entries = request.data.get("entries")
        if not isinstance(entries, list) or len(entries) > 200:
            raise ValidationError({"entries": "Send a list of learners (at most 200)."})
        crit = {str(c.pk): c for c in r.criteria.all()}
        learners = {str(l.id): l for l in LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=r.grade, stream=r.stream)}
        wanted, seen = [], set()
        for e in entries:
            if not isinstance(e, dict) or str(e.get("learner_id", "")) not in learners or not isinstance(e.get("ratings"), dict):
                raise ValidationError({"entries": "A learner in the list does not belong to this class."})
            lid = str(e["learner_id"])
            if lid in seen:
                raise ValidationError({"entries": "A learner appears twice."})
            seen.add(lid)
            for cid, level in e["ratings"].items():
                if str(cid) not in crit:
                    raise ValidationError({"entries": "Unknown criterion."})
                if level not in LEVELS and level not in (None, ""):
                    raise ValidationError({"entries": "A rating must be EE, ME, AE or BE."})
                wanted.append((lid, str(cid), level or None))
        saved = cleared = 0
        with transaction.atomic():
            existing = {(str(x.learner_id), str(x.criterion_id)): x for x in RubricRating.objects.select_for_update().filter(
                criterion__rubric=r, learner_id__in=list(seen))}
            for lid, cid, level in wanted:
                rec = existing.get((lid, cid))
                if level is None:
                    if rec:
                        rec.delete(); cleared += 1
                elif rec is None:
                    RubricRating.objects.create(criterion=crit[cid], learner=learners[lid], level=level, rated_by=request.user)
                    saved += 1
                elif rec.level != level:
                    rec.level, rec.rated_by = level, request.user
                    rec.save(update_fields=["level", "rated_by", "updated_at"]); saved += 1
        log_event(action="RUBRIC_SCORED", object_type="Rubric", object_id=str(r.pk), request=request,
                  tenant_id=m.tenant_id, metadata={"saved": saved, "cleared": cleared})
        return Response({"saved": saved, "cleared": cleared})

    def delete(self, request, pk):
        r = _get_rubric(request, pk)
        if RubricRating.objects.filter(criterion__rubric=r).exists() and request.active_membership.role != R.PRINCIPAL:
            raise ValidationError({"detail": "This rubric already has scores. Ask the principal to remove it."})
        r.delete()
        return Response(status=204)