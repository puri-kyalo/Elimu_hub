"""e-Records daily roll-call. Teachers tap only the exceptions; everyone else defaults to PRESENT."""
import datetime as dt
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import log_event
from .models import AttendanceRecord, ClassAssignment, GradeLevel, LearnerProfile, TenantMembership
from .permissions import otp_ok, resolve_membership
from .sms import queue_absent_alerts
from .tenancy import set_current_tenant

R = TenantMembership.Role
STAFF_ROLES = {R.TEACHER, R.HOD, R.PRINCIPAL}
BACKDATE_DAYS = 7  # teachers and HODs may record or correct up to a week back; the Principal any past date
STREAM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]{0,31}$")
GRADE_ORDER = {g: i for i, g in enumerate(GradeLevel.values)}
S = AttendanceRecord.Status
NEEDS_REASON = {S.ABSENT, S.EXCUSED}


class IsTeachingStaff(BasePermission):
    message = "Roll-call is for teachers, heads of department and the principal of this school."

    def has_permission(self, request, view):
        membership = resolve_membership(request)
        if getattr(request, "subscription_expired", False):
            self.message = "This school's monthly subscription has ended. Renew it to regain access."
        if membership is None or membership.role not in STAFF_ROLES:
            if getattr(request.user, "is_authenticated", False):
                log_event(action="ACCESS_DENIED", object_type="attendance", request=request,
                          metadata={"path": request.path, "role": getattr(membership, "role", None)})
            return False
        if membership.role in settings.OTP_REQUIRED_ROLES and not otp_ok(request):
            return False
        request.active_membership = membership
        set_current_tenant(membership.tenant_id)
        return True


def _class_params(src):
    grade = str(src.get("grade", "")).strip()
    stream = str(src.get("stream", "")).strip()
    if grade not in GradeLevel.values:
        raise ValidationError({"grade": "Unknown grade."})
    if not STREAM_RE.match(stream):
        raise ValidationError({"stream": "Invalid stream."})
    return grade, stream


def _parse_date(value, membership):
    try:
        day = dt.date.fromisoformat(str(value))
    except ValueError:
        raise ValidationError({"date": "Use the format YYYY-MM-DD."})
    today = timezone.localdate()
    if day > today:
        raise ValidationError({"date": "You cannot take the roll for a future date."})
    if membership.role != R.PRINCIPAL and (today - day).days > BACKDATE_DAYS:
        raise ValidationError({"date": f"Only the Principal can record or correct a roll older than {BACKDATE_DAYS} days."})
    return day


def _may_take_class(membership, grade, stream) -> bool:
    if membership.role in {R.HOD, R.PRINCIPAL}:
        return True
    return ClassAssignment.objects.filter(
        tenant_id=membership.tenant_id, user=membership.user, grade=grade, stream=stream).exists()


class ClassListView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        learners = LearnerProfile.objects.filter(tenant_id=m.tenant_id)
        if m.role == R.TEACHER:
            pairs = set(ClassAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("grade", "stream"))
        else:
            pairs = set(learners.values_list("grade", "stream").distinct())
        counts = {}
        for grade, stream in learners.values_list("grade", "stream"):
            counts[(grade, stream)] = counts.get((grade, stream), 0) + 1
        rows = [{"grade": g, "stream": st, "learners": counts.get((g, st), 0)} for g, st in pairs]
        rows.sort(key=lambda r: (GRADE_ORDER.get(r["grade"], 99), r["stream"]))
        return Response({"results": rows, "role": m.role, "today": timezone.localdate().isoformat()})


class RollCallView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def _class_learners(self, m, grade, stream):
        return list(LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=grade, stream=stream).order_by("full_name"))

    def get(self, request):
        m = request.active_membership
        grade, stream = _class_params(request.query_params)
        if not _may_take_class(m, grade, stream):
            raise PermissionDenied("You are not assigned to this class.")
        day = _parse_date(request.query_params.get("date") or timezone.localdate().isoformat(), m)
        learners = self._class_learners(m, grade, stream)
        existing = {r.learner_id: r for r in AttendanceRecord.objects.filter(tenant_id=m.tenant_id, date=day, learner__in=learners)}
        rows = []
        for l in learners:
            rec = existing.get(l.id)
            rows.append({"learner_id": str(l.id), "admission_number": l.admission_number, "full_name": l.full_name,
                         "status": rec.status if rec else S.PRESENT, "reason": rec.reason if rec else ""})
        return Response({"date": day.isoformat(), "grade": grade, "stream": stream,
                         "submitted": bool(existing), "rows": rows})

    def post(self, request):
        m = request.active_membership
        grade, stream = _class_params(request.data)
        if not _may_take_class(m, grade, stream):
            raise PermissionDenied("You are not assigned to this class.")
        day = _parse_date(request.data.get("date"), m)
        entries = request.data.get("entries")
        if not isinstance(entries, list) or len(entries) > 200:
            raise ValidationError({"entries": "Send a list of learners (at most 200)."})

        learners = {str(l.id): l for l in self._class_learners(m, grade, stream)}
        wanted = {}  # learner_id -> (status, reason)
        for e in entries:
            if not isinstance(e, dict):
                raise ValidationError({"entries": "Each entry must be an object."})
            lid = str(e.get("learner_id", ""))
            status = str(e.get("status", ""))
            reason = str(e.get("reason", "") or "")
            if lid not in learners:
                raise ValidationError({"entries": "A learner in the list does not belong to this class."})
            if lid in wanted:
                raise ValidationError({"entries": "A learner appears twice."})
            if status not in S.values:
                raise ValidationError({"entries": f"Invalid status '{status[:20]}'."})
            if status in NEEDS_REASON:
                reason = reason or AttendanceRecord.Reason.UNKNOWN
                if reason not in AttendanceRecord.Reason.values:
                    raise ValidationError({"entries": "Invalid reason."})
            elif reason:
                raise ValidationError({"entries": "A reason is only for Absent or Excused."})
            wanted[lid] = (status, reason)

        counts = {k: 0 for k in S.values}
        created = changed = 0
        corrections = []
        newly_absent = []
        with transaction.atomic():
            existing = {str(r.learner_id): r for r in AttendanceRecord.objects.select_for_update()
                        .filter(tenant_id=m.tenant_id, date=day, learner_id__in=list(learners))}
            for lid, learner in learners.items():
                status, reason = wanted.get(lid, (S.PRESENT, ""))  # not mentioned means present
                counts[status] += 1
                rec = existing.get(lid)
                if rec is None:
                    AttendanceRecord.objects.create(tenant_id=m.tenant_id, learner=learner, date=day, status=status,
                                                    reason=reason, marked_by=request.user, updated_by=request.user)
                    created += 1
                    if status == S.ABSENT:
                        newly_absent.append(learner)
                elif (rec.status, rec.reason) != (status, reason):
                    corrections.append((learner.admission_number, rec.status, rec.reason, status, reason))
                    rec.status, rec.reason, rec.updated_by = status, reason, request.user
                    rec.save(update_fields=["status", "reason", "updated_by", "updated_at"])
                    changed += 1
                    if status == S.ABSENT:
                        newly_absent.append(learner)
            sms_queued = queue_absent_alerts(tenant=m.tenant, learners=newly_absent, day=day) if newly_absent else 0
        for adm, old_s, old_r, new_s, new_r in corrections:
            log_event(action="ATTENDANCE_CORRECTED", object_type="AttendanceRecord", object_id=adm, request=request,
                      tenant_id=m.tenant_id, metadata={"date": day.isoformat(), "from": [old_s, old_r], "to": [new_s, new_r]})
        log_event(action="ATTENDANCE_SUBMITTED", object_type="Class", object_id=f"{grade}/{stream}", request=request,
                  tenant_id=m.tenant_id, metadata={"date": day.isoformat(), "counts": counts, "created": created, "changed": changed,
                                                          "sms_queued": sms_queued})
        return Response({"date": day.isoformat(), "counts": counts, "created": created, "changed": changed,
                         "sms_queued": sms_queued})