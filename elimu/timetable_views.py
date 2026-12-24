"""Master timetable. The principal and HODs build it; teachers read their own week; parents read their child's class."""
import datetime as dt

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView
from django.conf import settings

from .attendance_views import GRADE_ORDER, STREAM_RE
from .audit import log_event
from .models import GradeLevel, LearnerLink, LearnerProfile, ParentLink, PeriodTime, Subject, SubjectAssignment, TenantMembership, TimetableSlot
from .permissions import otp_ok, resolve_membership
from .tenancy import set_current_tenant

R = TenantMembership.Role
EDITORS = {R.PRINCIPAL, R.HOD}
READERS = {R.PRINCIPAL, R.HOD, R.TEACHER, R.PARENT, R.LEARNER}
FAMILY = {R.PARENT, R.LEARNER}
STAFF = {R.PRINCIPAL, R.HOD, R.TEACHER}
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
MAX_PERIOD = 10


class IsTimetableReader(BasePermission):
    message = "The timetable is for this school's teachers and parents."

    def has_permission(self, request, view):
        m = resolve_membership(request)
        if m is None or m.role not in READERS:
            return False
        if m.role in settings.OTP_REQUIRED_ROLES and not otp_ok(request):
            return False
        request.active_membership = m
        set_current_tenant(m.tenant_id)
        return True


def _name(u):
    return u.get_full_name() or u.get_username()


def _slot(s):
    return {"id": s.pk, "grade": s.grade, "stream": s.stream, "day": s.day, "period": s.period,
            "subject": s.subject.name, "subject_id": s.subject_id, "teacher": _name(s.teacher), "username": s.teacher.get_username()}


def _times(tid):
    return {str(t.period): [t.start.strftime("%H:%M"), t.end.strftime("%H:%M")] for t in PeriodTime.objects.filter(tenant_id=tid)}


def _own_classes(m):
    """The classes a parent (children) or learner (themselves) may see."""
    if m.role == R.PARENT:
        rows = ParentLink.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("learner__grade", "learner__stream")
    else:
        rows = LearnerLink.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("learner__grade", "learner__stream")
    return sorted(set(rows), key=lambda p: (GRADE_ORDER.get(p[0], 99), p[1]))


def _class_pairs(tid):
    pairs = set(LearnerProfile.objects.filter(tenant_id=tid).values_list("grade", "stream"))
    pairs |= set(SubjectAssignment.objects.filter(tenant_id=tid).values_list("grade", "stream"))
    return sorted(pairs, key=lambda p: (GRADE_ORDER.get(p[0], 99), p[1]))


def _class_params(src):
    grade, stream = str(src.get("grade", "")).strip(), str(src.get("stream", "")).strip()
    if grade not in GradeLevel.values:
        raise ValidationError({"grade": "Unknown grade."})
    if not STREAM_RE.match(stream):
        raise ValidationError({"stream": "Invalid stream."})
    return grade, stream


class TimetableOptionsView(APIView):
    permission_classes = [IsTimetableReader]
    throttle_scope = "analytics"

    def get(self, request):
        m = request.active_membership
        tid = m.tenant_id
        out = {"role": m.role, "can_edit": m.role in EDITORS, "can_set_times": m.role == R.PRINCIPAL, "days": DAYS, "periods": MAX_PERIOD,
               "period_times": _times(tid)}
        if m.role in FAMILY:
            out["classes"] = _own_classes(m)
        elif m.role in EDITORS:
            out["classes"] = _class_pairs(tid)
            out["subjects"] = [{"id": s.pk, "name": s.name} for s in Subject.objects.filter(tenant_id=tid)]
            staff = TenantMembership.objects.filter(tenant_id=tid, is_active=True, role__in=STAFF, user__is_superuser=False, user__is_staff=False).select_related("user")
            out["teachers"] = [{"username": x.user.get_username(), "name": _name(x.user)} for x in staff.order_by("user__first_name", "user__username")]
            out["assignments"] = [{"username": a.user.get_username(), "subject_id": a.subject_id, "grade": a.grade, "stream": a.stream}
                                  for a in SubjectAssignment.objects.filter(tenant_id=tid).select_related("user")]
        else:
            out["classes"] = []
        out["classes"] = [{"grade": g, "stream": s} for g, s in out["classes"]]
        return Response(out)


class TimetableClassView(APIView):
    permission_classes = [IsTimetableReader]
    throttle_scope = "analytics"

    def get(self, request):
        m = request.active_membership
        grade, stream = _class_params(request.query_params)
        if m.role in FAMILY and (grade, stream) not in _own_classes(m):
            raise NotFound("No timetable for that class.")
        slots = TimetableSlot.objects.filter(tenant_id=m.tenant_id, grade=grade, stream=stream).select_related("subject", "teacher")
        return Response({"grade": grade, "stream": stream, "days": DAYS, "periods": MAX_PERIOD, "period_times": _times(m.tenant_id),
                         "slots": [_slot(s) for s in slots]})


class TimetableMineView(APIView):
    """A teacher's own week. HODs and the principal may look at any teacher with ?username=."""
    permission_classes = [IsTimetableReader]
    throttle_scope = "analytics"

    def get(self, request):
        m = request.active_membership
        if m.role in FAMILY:
            raise PermissionDenied("You see your class timetable instead.")
        who = m.user
        uname = str(request.query_params.get("username", "")).strip()
        if uname and uname != m.user.get_username():
            if m.role not in EDITORS:
                raise PermissionDenied("You can only see your own timetable.")
            tm = TenantMembership.objects.filter(tenant_id=m.tenant_id, user__username=uname, role__in=STAFF, is_active=True).select_related("user").first()
            if tm is None:
                raise NotFound("No such teacher in your school.")
            who = tm.user
        slots = TimetableSlot.objects.filter(tenant_id=m.tenant_id, teacher=who).select_related("subject", "teacher")
        return Response({"teacher": _name(who), "days": DAYS, "periods": MAX_PERIOD, "period_times": _times(m.tenant_id),
                         "slots": [_slot(s) for s in slots]})


class TimetableSlotView(APIView):
    permission_classes = [IsTimetableReader]
    throttle_scope = "analytics"

    def _editor(self, request):
        m = request.active_membership
        if m.role not in EDITORS:
            raise PermissionDenied("Only the principal and heads of department change the timetable.")
        return m

    def post(self, request):
        """Put a lesson in a slot (replaces whatever was there)."""
        m = self._editor(request)
        tid = m.tenant_id
        d = request.data
        grade, stream = _class_params(d)
        try:
            day, period = int(d.get("day")), int(d.get("period"))
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Choose a day and a period."})
        if not 1 <= day <= len(DAYS) or not 1 <= period <= MAX_PERIOD:
            raise ValidationError({"detail": "Day must be Monday to Saturday and period 1 to 10."})
        subject = Subject.objects.filter(tenant_id=tid, pk=d.get("subject_id")).first() if str(d.get("subject_id", "")).isdigit() else None
        if subject is None:
            raise ValidationError({"subject_id": "Choose a subject from the list."})
        tm = TenantMembership.objects.filter(tenant_id=tid, user__username=str(d.get("username", "")), role__in=STAFF, is_active=True,
                                             user__is_superuser=False, user__is_staff=False).select_related("user").first()
        if tm is None:
            raise ValidationError({"username": "Choose a teacher from your school."})
        if not SubjectAssignment.objects.filter(tenant_id=tid, user=tm.user, subject=subject, grade=grade, stream=stream).exists():
            raise ValidationError({"username": f"{_name(tm.user)} is not assigned to teach {subject.name} to {grade} {stream}. Assign it in Manage first."})
        clash = TimetableSlot.objects.filter(tenant_id=tid, teacher=tm.user, day=day, period=period).exclude(grade=grade, stream=stream).first()
        if clash:
            raise ValidationError({"username": f"{_name(tm.user)} is already teaching {clash.grade} {clash.stream} at that time."})
        try:
            with transaction.atomic():
                slot, _ = TimetableSlot.objects.update_or_create(
                    tenant_id=tid, grade=grade, stream=stream, day=day, period=period,
                    defaults={"subject": subject, "teacher": tm.user, "updated_by": request.user})
        except IntegrityError:
            raise ValidationError({"username": "That teacher is already teaching another class at that time."})
        log_event(action="TIMETABLE_SET", object_type="Class", object_id=f"{grade}/{stream}", request=request, tenant_id=tid,
                  metadata={"day": day, "period": period, "subject": subject.name})
        return Response(_slot(slot), status=201)

    def delete(self, request, pk):
        m = self._editor(request)
        slot = TimetableSlot.objects.filter(tenant_id=m.tenant_id, pk=pk).first()
        if slot is None:
            raise NotFound("No such lesson.")
        slot.delete()
        log_event(action="TIMETABLE_CLEARED", object_type="Class", object_id=f"{slot.grade}/{slot.stream}", request=request, tenant_id=m.tenant_id,
                  metadata={"day": slot.day, "period": slot.period})
        return Response(status=204)


class PeriodTimesView(APIView):
    """The principal sets the school's period clock times once; every timetable then shows them."""
    permission_classes = [IsTimetableReader]
    throttle_scope = "analytics"

    def put(self, request):
        m = request.active_membership
        if m.role != R.PRINCIPAL:
            raise PermissionDenied("Only the principal sets the period times.")
        raw = request.data.get("times")
        if not isinstance(raw, list) or len(raw) > MAX_PERIOD:
            raise ValidationError({"times": "Send a list of periods."})
        seen = set()
        parsed = []
        for e in raw:
            if not isinstance(e, dict):
                raise ValidationError({"times": "Each period must be an object."})
            try:
                period = int(e.get("period"))
                start = dt.time.fromisoformat(str(e.get("start")))
                end = dt.time.fromisoformat(str(e.get("end")))
            except (TypeError, ValueError):
                raise ValidationError({"times": "Use times like 08:00 and 08:40."})
            if not 1 <= period <= MAX_PERIOD or period in seen:
                raise ValidationError({"times": "Periods must be 1 to 10, each once."})
            if end <= start:
                raise ValidationError({"times": f"Period {period} must end after it starts."})
            seen.add(period)
            parsed.append((period, start.replace(second=0, microsecond=0), end.replace(second=0, microsecond=0)))
        parsed.sort()
        for (p1, _, e1), (p2, s2, _) in zip(parsed, parsed[1:]):
            if s2 < e1:
                raise ValidationError({"times": f"Period {p2} starts before period {p1} ends."})
        with transaction.atomic():
            PeriodTime.objects.filter(tenant_id=m.tenant_id).delete()
            PeriodTime.objects.bulk_create([PeriodTime(tenant_id=m.tenant_id, period=p, start=s, end=e) for p, s, e in parsed])
        log_event(action="PERIOD_TIMES_SET", object_type="School", object_id=str(m.tenant_id), request=request, tenant_id=m.tenant_id, metadata={"periods": len(parsed)})
        return Response({"period_times": _times(m.tenant_id)})


class LearnerMeView(APIView):
    """Who is this learner and which class are they in."""
    permission_classes = [IsTimetableReader]
    throttle_scope = "analytics"

    def get(self, request):
        m = request.active_membership
        link = LearnerLink.objects.filter(tenant_id=m.tenant_id, user=m.user).select_related("learner").first() if m.role == R.LEARNER else None
        if link is None:
            raise NotFound("No learner record is linked to this account.")
        l = link.learner
        return Response({"learner_id": str(l.id), "full_name": l.full_name, "admission_number": l.admission_number, "grade": l.grade, "stream": l.stream})