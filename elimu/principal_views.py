"""Principal oversight: a read-only window onto everything happening in the principal's own school.
Nothing here changes data. Other schools' records never appear, and sensitive values are masked or left out."""
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER
from .audit import log_event
from .competency_views import _term_year
from .fee_views import _money, charges_for, paid_for
from .masking import mask_upi
from .models import (AdmissionApplication, Assessment, AttendanceRecord, AuditLog, ClassAssignment, LearnerLink, LearnerProfile, Mark,
                     ParentLink, SchoolTenant, SmsOutbox, SubjectAssignment, SubscriptionPayment, TenantMembership)
from .permissions import otp_ok, resolve_membership
from .tenancy import set_current_tenant

R = TenantMembership.Role


class IsPrincipal(BasePermission):
    message = "This page is for the principal of the school."

    def has_permission(self, request, view):
        m = resolve_membership(request)
        if getattr(request, "subscription_expired", False):
            self.message = "This school's monthly subscription has ended. Renew it to regain access."
        if m is None or m.role != R.PRINCIPAL:
            if getattr(request.user, "is_authenticated", False):
                log_event(action="ACCESS_DENIED", object_type="principal", request=request,
                          metadata={"path": request.path, "role": getattr(m, "role", None)})
            return False
        if m.role in settings.OTP_REQUIRED_ROLES and not otp_ok(request):
            return False
        request.active_membership = m
        set_current_tenant(m.tenant_id)
        return True


def _class_key(l):
    return (GRADE_ORDER.get(l[0], 99), l[1])


class PrincipalOverviewView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def get(self, request):
        m = request.active_membership
        tid = m.tenant_id
        today = timezone.localdate()
        term, year = _term_year(request.query_params) if request.query_params.get("term") else (3, today.year)
        tenant = SchoolTenant.objects.get(pk=tid)

        # --- school and subscription
        paid_until = tenant.paid_until
        days_left = max((paid_until - timezone.now()).days, 0) if paid_until else 0
        subs = [{"receipt": p.mpesa_receipt, "amount": _money(p.amount_kes), "until": p.period_end.date().isoformat()}
                for p in SubscriptionPayment.objects.filter(tenant_id=tid).order_by("-created_at")[:6]]

        # --- people
        learners = list(LearnerProfile.objects.filter(tenant_id=tid).only("id", "grade", "stream", "full_name", "admission_number"))
        by_grade = defaultdict(int)
        for l in learners:
            by_grade[l.grade] += 1
        roles = {r["role"]: r["n"] for r in TenantMembership.objects.filter(tenant_id=tid, is_active=True).values("role").annotate(n=Count("id"))}
        linked = set(ParentLink.objects.filter(tenant_id=tid).values_list("learner_id", flat=True))

        # --- today's roll-call, class by class
        class_count = defaultdict(int)
        for l in learners:
            class_count[(l.grade, l.stream)] += 1
        att = defaultdict(lambda: defaultdict(int))
        for g, s, st in AttendanceRecord.objects.filter(tenant_id=tid, date=today).values_list("learner__grade", "learner__stream", "status"):
            att[(g, s)][st] += 1
        teachers = defaultdict(list)
        for c in ClassAssignment.objects.filter(tenant_id=tid).select_related("user"):
            teachers[(c.grade, c.stream)].append(c.user.get_full_name() or c.user.username)
        classes = [{"grade": g, "stream": s, "learners": n, "class_teacher": ", ".join(teachers.get((g, s), [])) or "none assigned",
                    "submitted": bool(att.get((g, s))), "present": att[(g, s)]["PRESENT"], "absent": att[(g, s)]["ABSENT"],
                    "late": att[(g, s)]["LATE"], "excused": att[(g, s)]["EXCUSED"]} for (g, s), n in sorted(class_count.items(), key=lambda kv: _class_key(kv[0]))]

        # --- marks for the chosen term
        assessments = list(Assessment.objects.filter(tenant_id=tid, term=term, year=year).select_related("subject"))
        counts = {r["assessment_id"]: r["n"] for r in Mark.objects.filter(tenant_id=tid, assessment__in=assessments).values("assessment_id").annotate(n=Count("id"))}
        weights = defaultdict(int)
        for a in assessments:
            weights[(a.subject.name, a.grade)] += a.weight
        marks = {"assessments": len(assessments), "marks": sum(counts.values()),
                 "without_marks": [{"name": a.name, "subject": a.subject.name, "grade": a.grade} for a in assessments if not counts.get(a.id)][:10],
                 "weights_not_100": [{"subject": s, "grade": g, "total": w} for (s, g), w in sorted(weights.items()) if w != 100][:10]}

        # --- fees for the chosen term
        charged = charges_for(tid, learners, term, year)
        paid = paid_for(tid, [l.id for l in learners], term, year)
        total_charged = sum(charged.values(), Decimal("0"))
        total_paid = sum((v for per in paid.values() for v in per.values()), Decimal("0"))
        owing = sorted(((charged[l.id] - sum(paid[l.id].values(), Decimal("0")), l) for l in learners), key=lambda x: -x[0])
        fees = {"charged": _money(total_charged), "collected": _money(total_paid), "outstanding": _money(total_charged - total_paid),
                "collected_pct": round(float(total_paid * 100 / total_charged), 1) if total_charged else None,
                "top_balances": [{"name": l.full_name, "admission_number": l.admission_number, "grade": l.grade, "balance": _money(b)}
                                 for b, l in owing[:5] if b > 0]}

        adm = {r["status"]: r["n"] for r in AdmissionApplication.objects.filter(tenant_id=tid).values("status").annotate(n=Count("id"))}
        sms_today = {r["status"]: r["n"] for r in SmsOutbox.objects.filter(tenant_id=tid, date=today).values("status").annotate(n=Count("id"))}
        sms_failed_week = SmsOutbox.objects.filter(tenant_id=tid, status="FAILED", date__gte=today - dt.timedelta(days=7)).count()
        log_event(action="PRINCIPAL_OVERVIEW_VIEWED", object_type="SchoolTenant", object_id=str(tid), request=request, tenant_id=tid, metadata={})
        return Response({
            "school": {"name": tenant.name, "active": tenant.subscription_active, "paid_until": paid_until.isoformat() if paid_until else None,
                       "days_left": days_left, "monthly_fee": _money(tenant.subscription_fee_kes), "payments": subs},
            "term": term, "year": year, "today": today.isoformat(),
            "people": {"learners": len(learners), "by_grade": [{"grade": g, "n": by_grade[g]} for g in sorted(by_grade, key=lambda x: GRADE_ORDER.get(x, 99))],
                       "staff": roles, "parents_linked": len(linked), "learners_without_parent": len([l for l in learners if l.id not in linked])},
            "roll_call": {"classes": classes, "missing": [f"{c['grade']} {c['stream']}" for c in classes if not c["submitted"]]},
            "marks": marks, "fees": fees, "admissions": adm, "sms": {"today": sms_today, "failed_week": sms_failed_week},
        })


class PrincipalStaffView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def get(self, request):
        tid = request.active_membership.tenant_id
        klass, subj = defaultdict(list), defaultdict(list)
        for c in ClassAssignment.objects.filter(tenant_id=tid):
            klass[c.user_id].append(f"{c.grade} {c.stream}")
        for s in SubjectAssignment.objects.filter(tenant_id=tid).select_related("subject"):
            subj[s.user_id].append(f"{s.subject.name} {s.grade} {s.stream}")
        rows = []
        for mem in TenantMembership.objects.filter(tenant_id=tid).exclude(role__in=[R.PARENT, R.LEARNER]).select_related("user").order_by("role", "user__username"):
            u = mem.user
            rows.append({"username": u.username, "name": u.get_full_name(), "role": mem.role, "role_name": mem.get_role_display(), "active": mem.is_active,
                         "last_login": u.last_login.isoformat() if u.last_login else None,
                         "class_teacher_of": sorted(klass.get(u.id, [])), "teaches": sorted(subj.get(u.id, []))})
        return Response({"results": rows})


SENSITIVE_KEY = re.compile(r"phone|msisdn|nemis|birth|secret|token|password|otp|key|signature", re.I)
CATEGORIES = {
    "ATTENDANCE": ["ATTENDANCE_"],
    "MARKS": ["MARK", "ASSESSMENT_", "COMPETENCIES_"],
    "FEES": ["FEE_", "SUBSCRIPTION_"],
    "ADMISSIONS": ["ADMISSION_", "LEARNER_ENROLLED", "DOCUMENT_", "SENSITIVE_RECORD_ACCESS"],
    "LIBRARY": ["LIBRARY_", "ENTITLEMENT_", "CHECKOUT_", "MPESA_", "RESOURCE_"],
    "SECURITY": ["LOGIN_", "LOGOUT", "OTP_", "ACCESS_DENIED", "PATH_TRAVERSAL", "UPLOAD_MALWARE", "PARENT_"],
}


def _clean(value, depth=0):
    if isinstance(value, dict):
        return {k: ("hidden" if SENSITIVE_KEY.search(str(k)) else _clean(v, depth + 1)) for k, v in list(value.items())[:20]}
    if isinstance(value, list):
        return [_clean(v, depth + 1) for v in value[:20]]
    return value[:120] if isinstance(value, str) else value


class PrincipalActivityView(APIView):
    """Who did what, newest first. Includes sign-ins of this school's own staff."""
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def get(self, request):
        tid = request.active_membership.tenant_id
        cat = request.query_params.get("category", "ALL")
        if cat != "ALL" and cat not in CATEGORIES:
            raise ValidationError({"category": "Unknown category."})
        try:
            before = int(request.query_params.get("before", 0))
            limit = min(int(request.query_params.get("limit", 50)), 100)
        except ValueError:
            raise ValidationError({"detail": "before and limit must be numbers."})
        login_actions = Q(action__startswith="LOGIN_") | Q(action="LOGOUT") | Q(action__startswith="OTP_")
        qs = AuditLog.objects.filter(Q(tenant_id=tid) | (login_actions & Q(actor__tenantmembership__tenant_id=tid)))
        if cat != "ALL":
            prefix = Q()
            for p in CATEGORIES[cat]:
                prefix |= Q(action__startswith=p)
            qs = qs.filter(prefix)
        if before:
            qs = qs.filter(seq__lt=before)
        rows = list(qs.distinct().order_by("-seq")[:limit + 1])
        more = len(rows) > limit
        rows = rows[:limit]
        return Response({"results": [{"seq": r.seq, "at": r.created_at.isoformat(), "who": r.actor_repr, "action": r.action,
                                      "object": f"{r.object_type} {r.object_id}".strip(), "details": _clean(r.metadata)} for r in rows],
                         "next_before": rows[-1].seq if more and rows else None})


class PrincipalSmsView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def get(self, request):
        tid = request.active_membership.tenant_id
        rows = SmsOutbox.objects.filter(tenant_id=tid).select_related("learner").order_by("-created_at")[:100]
        return Response({"results": [{"date": s.date.isoformat(), "learner": s.learner.full_name if s.learner else "(removed)", "kind": s.kind,
                                      "status": s.status, "status_name": s.get_status_display(), "message": s.message, "error": s.error} for s in rows]})


def _mask(phone):
    p = str(phone or "")
    return p[:4] + "•" * max(len(p) - 7, 0) + p[-3:] if len(p) >= 8 else "•••"


def _upi_shown(value: str) -> str:
    """The NEMIS UPI, partly hidden like phone numbers. A placeholder issued at enrolment means the real UPI is still to come."""
    v = (value or "").strip()
    return "" if (not v or v.startswith("UPI-QUEUED")) else mask_upi(v)


class PrincipalLearnersView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def get(self, request):
        tid = request.active_membership.tenant_id
        qs = LearnerProfile.objects.filter(tenant_id=tid)
        grade = request.query_params.get("grade", "")
        if grade:
            qs = qs.filter(grade=grade)
        q = request.query_params.get("q", "").strip()[:60]
        if q:
            qs = qs.filter(Q(full_name__icontains=q) | Q(admission_number__icontains=q))
        linked = set(ParentLink.objects.filter(tenant_id=tid).values_list("learner_id", flat=True))
        own_login = set(LearnerLink.objects.filter(tenant_id=tid).values_list("learner_id", flat=True))
        rows = list(qs.order_by("grade", "stream", "full_name")[:200])
        rows.sort(key=lambda l: (GRADE_ORDER.get(l.grade, 99), l.stream, l.full_name))
        return Response({"results": [{"admission_number": l.admission_number, "full_name": l.full_name, "gender": l.get_gender_display() if l.gender else "", "gender_code": l.gender,
                                      "nemis_upi": _upi_shown(l.nemis_upi), "grade": l.grade, "stream": l.stream,
                                      "guardian": l.guardian_name, "guardian_phone": _mask(l.guardian_phone), "parent_login": l.id in linked, "learner_login": l.id in own_login} for l in rows],
                         "shown": len(rows)})


UPI_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-]{3,19}$")


class PrincipalLearnerEditView(APIView):
    """Set a learner's gender and NEMIS UPI. Only these two fields can be changed here."""
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request, admission_number):
        tid = request.active_membership.tenant_id
        l = LearnerProfile.objects.filter(tenant_id=tid, admission_number=admission_number).first()
        if l is None:
            raise ValidationError("That learner was not found in your school.")
        changed = []
        if "gender" in request.data:
            g = str(request.data.get("gender") or "").strip().upper()
            if g not in ("", "F", "M"):
                raise ValidationError({"gender": "Choose Female or Male."})
            l.gender = g
            changed.append("gender")
        if "nemis_upi" in request.data:
            u = str(request.data.get("nemis_upi") or "").strip()
            if u and not UPI_RE.match(u):
                raise ValidationError({"nemis_upi": "Use 4 to 20 letters, numbers or dashes."})
            if u:
                l.nemis_upi = u
                changed.append("nemis_upi")
        if not changed:
            raise ValidationError("Nothing to change.")
        l.save()
        log_event(action="LEARNER_EDITED", object_type="LearnerProfile", object_id=str(l.id), request=request, tenant_id=tid, metadata={"fields": changed})
        return Response({"ok": True})


class PrincipalClassGenderView(APIView):
    """Set gender for every learner of one class whose gender is still blank. Learners with a gender already are left alone."""
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request):
        tid = request.active_membership.tenant_id
        g = str(request.data.get("gender") or "").strip().upper()
        if g not in ("F", "M"):
            raise ValidationError({"gender": "Choose Female or Male."})
        grade = str(request.data.get("grade") or "")
        stream = str(request.data.get("stream") or "")
        if not grade or not stream:
            raise ValidationError("Choose a class.")
        n = LearnerProfile.objects.filter(tenant_id=tid, grade=grade, stream=stream, gender="").update(gender=g)
        log_event(action="CLASS_GENDER_SET", object_type="LearnerProfile", object_id=f"{grade}|{stream}", request=request, tenant_id=tid, metadata={"gender": g, "count": n})
        return Response({"ok": True, "updated": n})