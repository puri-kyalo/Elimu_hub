"""Notices and circulars. The principal posts to the whole school or one grade (optionally also by SMS);
parents read the ones for their children's grades; staff can read them all."""
import datetime as dt

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import log_event
from .models import GradeLevel, LearnerLink, LearnerProfile, Notice, ParentLink, SmsOutbox, TenantMembership
from .permissions import otp_ok, resolve_membership
from .sms import MAX_NOTICE_RECIPIENTS, backend, queue_notice_sms
from .tenancy import set_current_tenant

R = TenantMembership.Role
READERS = {R.PRINCIPAL, R.HOD, R.TEACHER, R.BURSAR, R.ADMISSIONS_OFFICER, R.PARENT, R.LEARNER}
MAX_SMS_BROADCASTS_PER_DAY = 5


class IsSchoolReader(BasePermission):
    message = "Notices are for this school's staff and parents."

    def has_permission(self, request, view):
        m = resolve_membership(request)
        if m is None or m.role not in READERS:
            return False
        if m.role in settings.OTP_REQUIRED_ROLES and not otp_ok(request):
            return False
        request.active_membership = m
        set_current_tenant(m.tenant_id)
        return True


def _row(n, principal=False):
    row = {"id": n.pk, "title": n.title, "body": n.body, "body_sw": n.body_sw, "grade": n.grade,
           "audience": n.grade or "Whole school", "event_date": n.event_date.isoformat() if n.event_date else None,
           "posted_by": (n.posted_by.get_full_name() or n.posted_by.get_username()) if n.posted_by_id else "",
           "created_at": n.created_at.isoformat()}
    if principal:
        rows = list(n.sms.values_list("status", flat=True))
        row["sms"] = {"total": len(rows), "failed": rows.count("FAILED"), "simulated": rows.count("SIMULATED")}
    return row


class NoticeListView(APIView):
    permission_classes = [IsSchoolReader]
    throttle_scope = "analytics"

    def get(self, request):
        m = request.active_membership
        qs = Notice.objects.filter(tenant_id=m.tenant_id).select_related("posted_by")
        if m.role == R.PARENT:
            grades = set(ParentLink.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("learner__grade", flat=True))
            qs = qs.filter(grade__in=list(grades) + [""])
        elif m.role == R.LEARNER:
            grades = set(LearnerLink.objects.filter(tenant_id=m.tenant_id, user=m.user).values_list("learner__grade", flat=True))
            qs = qs.filter(grade__in=list(grades) + [""])
        rows = list(qs[:50])
        return Response({"results": [_row(n, principal=m.role == R.PRINCIPAL) for n in rows], "sms_backend": backend()})

    def post(self, request):
        m = request.active_membership
        if m.role != R.PRINCIPAL:
            raise PermissionDenied("Only the principal posts notices.")
        d = request.data
        title, body, body_sw = str(d.get("title", "")).strip(), str(d.get("body", "")).strip(), str(d.get("body_sw", "")).strip()
        grade = str(d.get("grade", "")).strip()
        if not 3 <= len(title) <= 120:
            raise ValidationError({"title": "Give the notice a title (3 to 120 characters)."})
        if not 5 <= len(body) <= 2000 or len(body_sw) > 2000:
            raise ValidationError({"body": "Write the notice (5 to 2000 characters)."})
        if grade and grade not in GradeLevel.values:
            raise ValidationError({"grade": "Unknown grade."})
        event = None
        if d.get("event_date"):
            try:
                event = dt.date.fromisoformat(str(d["event_date"]))
            except ValueError:
                raise ValidationError({"event_date": "Use the format YYYY-MM-DD."})
        sms_text = str(d.get("sms_text", "")).strip()
        send_sms = bool(d.get("send_sms"))
        learners = []
        if send_sms:
            if backend() == "off":
                raise ValidationError({"send_sms": "SMS is switched off for this system. Post the notice without SMS."})
            if not 5 <= len(sms_text) <= 300:
                raise ValidationError({"sms_text": "Write the SMS text (5 to 300 characters)."})
            today = timezone.localdate()
            used = Notice.objects.filter(tenant_id=m.tenant_id, created_at__date=today, sms__isnull=False).distinct().count()
            if used >= MAX_SMS_BROADCASTS_PER_DAY:
                raise ValidationError({"send_sms": f"You have already sent {MAX_SMS_BROADCASTS_PER_DAY} SMS circulars today."})
            lq = LearnerProfile.objects.filter(tenant_id=m.tenant_id)
            if grade:
                lq = lq.filter(grade=grade)
            learners = list(lq.order_by("pk")[:MAX_NOTICE_RECIPIENTS + 1])
            if len(learners) > MAX_NOTICE_RECIPIENTS:
                raise ValidationError({"send_sms": f"That is more than {MAX_NOTICE_RECIPIENTS} learners. Send it grade by grade."})
        with transaction.atomic():
            n = Notice.objects.create(tenant_id=m.tenant_id, title=title, body=body, body_sw=body_sw, grade=grade,
                                      event_date=event, posted_by=request.user)
            queued = queue_notice_sms(notice=n, text=sms_text, learners=learners) if send_sms else 0
        log_event(action="NOTICE_POSTED", object_type="Notice", object_id=str(n.pk), request=request, tenant_id=m.tenant_id,
                  metadata={"audience": grade or "school", "sms": queued})
        return Response({**_row(n, principal=True), "sms_queued": queued}, status=201)


class NoticeDetailView(APIView):
    permission_classes = [IsSchoolReader]
    throttle_scope = "analytics"

    def delete(self, request, pk):
        m = request.active_membership
        if m.role != R.PRINCIPAL:
            raise PermissionDenied("Only the principal removes notices.")
        n = Notice.objects.filter(tenant_id=m.tenant_id, pk=pk).first()
        if n is None:
            raise NotFound("No such notice.")
        n.delete()  # texts already sent stay in the SMS log
        log_event(action="NOTICE_REMOVED", object_type="Notice", object_id=str(pk), request=request, tenant_id=m.tenant_id, metadata={})
        return Response(status=204)