"""e-Records competency ratings. The class teacher rates each learner on the six core competencies once a term (EE/ME/AE/BE)."""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER, IsTeachingStaff, R, _class_params, _may_take_class
from .audit import log_event
from .grading import COMPETENCIES, COMPETENCY_CODES
from .models import ClassAssignment, CompetencyRating, LearnerProfile

LEVELS = set(CompetencyRating.Level.values)


def _term_year(src):
    today = timezone.localdate()
    try:
        term, year = int(src.get("term", 0)), int(src.get("year", today.year))
    except (TypeError, ValueError):
        raise ValidationError({"detail": "Term and year must be numbers."})
    if term not in (1, 2, 3) or not (today.year - 1 <= year <= today.year):
        raise ValidationError({"detail": "Choose term 1, 2 or 3 of this year or last year."})
    return term, year


class CompetencyClassesView(APIView):
    """The classes this person may rate: a teacher's own classes, or every class for HOD and Principal."""
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        learners = LearnerProfile.objects.filter(tenant_id=m.tenant_id)
        counts = {}
        for g, s in learners.values_list("grade", "stream"):
            counts[(g, s)] = counts.get((g, s), 0) + 1
        if m.role == R.TEACHER:
            pairs = set(ClassAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("grade", "stream"))
        else:
            pairs = set(counts)
        rows = [{"grade": g, "stream": s, "learners": counts.get((g, s), 0)} for g, s in pairs]
        rows.sort(key=lambda r: (GRADE_ORDER.get(r["grade"], 99), r["stream"]))
        today = timezone.localdate()
        return Response({"results": rows, "year": today.year, "competencies": [{"code": c, "name": n} for c, n in COMPETENCIES]})


class CompetencyRatingView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        grade, stream = _class_params(request.query_params)
        if not _may_take_class(m, grade, stream):
            raise PermissionDenied("You are not assigned to this class.")
        term, year = _term_year(request.query_params)
        learners = list(LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=grade, stream=stream).order_by("full_name"))
        have = {}
        for lid, comp, level in CompetencyRating.objects.filter(
                tenant_id=m.tenant_id, learner__in=learners, term=term, year=year).values_list("learner_id", "competency", "level"):
            have.setdefault(lid, {})[comp] = level
        rows = [{"learner_id": str(l.id), "admission_number": l.admission_number, "full_name": l.full_name,
                 "ratings": have.get(l.id, {})} for l in learners]
        return Response({"grade": grade, "stream": stream, "term": term, "year": year, "rows": rows,
                         "competencies": [{"code": c, "name": n} for c, n in COMPETENCIES]})

    def post(self, request):
        m = request.active_membership
        grade, stream = _class_params(request.data)
        if not _may_take_class(m, grade, stream):
            raise PermissionDenied("You are not assigned to this class.")
        term, year = _term_year(request.data)
        entries = request.data.get("entries")
        if not isinstance(entries, list) or len(entries) > 200:
            raise ValidationError({"entries": "Send a list of learners (at most 200)."})
        learners = {str(l.id): l for l in LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=grade, stream=stream)}
        wanted, seen = [], set()
        for e in entries:
            if not isinstance(e, dict):
                raise ValidationError({"entries": "Each entry must be an object."})
            lid = str(e.get("learner_id", ""))
            ratings = e.get("ratings")
            if lid not in learners:
                raise ValidationError({"entries": "A learner in the list does not belong to this class."})
            if lid in seen:
                raise ValidationError({"entries": "A learner appears twice."})
            if not isinstance(ratings, dict):
                raise ValidationError({"entries": "Ratings must be an object."})
            seen.add(lid)
            for comp, level in ratings.items():
                if comp not in COMPETENCY_CODES:
                    raise ValidationError({"entries": f"Unknown competency '{str(comp)[:20]}'."})
                if level not in LEVELS and level not in (None, ""):
                    raise ValidationError({"entries": "A rating must be EE, ME, AE or BE."})
                wanted.append((lid, comp, level or None))
        created = changed = cleared = 0
        with transaction.atomic():
            existing = {(str(r.learner_id), r.competency): r for r in CompetencyRating.objects.select_for_update().filter(
                tenant_id=m.tenant_id, learner_id__in=list(seen), term=term, year=year)}
            for lid, comp, level in wanted:
                rec = existing.get((lid, comp))
                if level is None:
                    if rec:
                        rec.delete(); cleared += 1
                elif rec is None:
                    CompetencyRating.objects.create(tenant_id=m.tenant_id, learner=learners[lid], competency=comp,
                                                    term=term, year=year, level=level, rated_by=request.user)
                    created += 1
                elif rec.level != level:
                    rec.level, rec.rated_by = level, request.user
                    rec.save(update_fields=["level", "rated_by", "updated_at"]); changed += 1
        log_event(action="COMPETENCIES_RATED", object_type="Class", object_id=f"{grade}/{stream}", request=request,
                  tenant_id=m.tenant_id, metadata={"term": term, "year": year, "created": created, "changed": changed, "cleared": cleared})
        return Response({"created": created, "changed": changed, "cleared": cleared})