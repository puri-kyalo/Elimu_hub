"""Term report for staff (class teacher, HOD, principal) and read-only views for parents of their own linked children."""
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import IsTeachingStaff, _class_params, _may_take_class
from .audit import log_event
from .competency_views import _term_year
from .fee_views import _money, _term_year as _fee_term_year, charges_for, paid_for
from .models import FeeItem, FeeOptIn, FeePayment, LearnerLink, ParentLink, TenantMembership
from .permissions import resolve_membership
from .reports import term_report
from .tenancy import set_current_tenant


class TermReportView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        grade, stream = _class_params(request.query_params)
        if not _may_take_class(m, grade, stream):
            raise PermissionDenied("The term report is for the class teacher, heads of department and the principal.")
        term, year = _term_year(request.query_params)
        return Response(term_report(m.tenant_id, grade, stream, term, year))


# ---------------------------------------------------------------- parents
class IsParent(BasePermission):
    message = "This page is for parents, guardians and learners."

    def has_permission(self, request, view):
        m = resolve_membership(request)
        if getattr(request, "subscription_expired", False):
            self.message = "This school's monthly subscription has ended."
        if m is None or m.role not in (TenantMembership.Role.PARENT, TenantMembership.Role.LEARNER):
            return False
        request.active_membership = m
        set_current_tenant(m.tenant_id)
        return True


def _child(m, learner_id):
    """The learner, but only if this parent is linked to them (or this is the learner's own login). Anything else is reported as not found."""
    link = None
    model = LearnerLink if m.role == TenantMembership.Role.LEARNER else ParentLink
    try:
        link = model.objects.select_related("learner").filter(tenant_id=m.tenant_id, user=m.user, learner_id=learner_id).first()
    except (ValueError, TypeError, DjangoValidationError):
        link = None
    if link is None:
        raise NotFound("Learner not found.")
    return link.learner


class ParentChildrenView(APIView):
    permission_classes = [IsParent]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        links = ParentLink.objects.select_related("learner").filter(tenant_id=m.tenant_id, user=m.user).order_by("learner__full_name")
        return Response({"results": [{"learner_id": str(k.learner_id), "full_name": k.learner.full_name, "admission_number": k.learner.admission_number,
                                      "grade": k.learner.grade, "stream": k.learner.stream, "relationship": k.relationship} for k in links]})


class ParentFeesView(APIView):
    permission_classes = [IsParent]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        learner = _child(m, request.query_params.get("learner_id"))
        term, year = _fee_term_year(request.query_params)
        terms = []
        for t in (1, 2, 3):
            charged = charges_for(m.tenant_id, [learner], t, year)[learner.id]
            paid = sum(paid_for(m.tenant_id, [learner.id], t, year)[learner.id].values(), Decimal("0"))
            if charged or paid:
                terms.append({"term": t, "charged": _money(charged), "paid": _money(paid), "balance": _money(charged - paid)})
        items = list(FeeItem.objects.filter(tenant_id=m.tenant_id, grade=learner.grade, term=term, year=year).order_by("optional", "name"))
        opted = set(FeeOptIn.objects.filter(tenant_id=m.tenant_id, learner=learner, item__in=items).values_list("item_id", flat=True))
        pays = FeePayment.objects.filter(tenant_id=m.tenant_id, learner=learner, term=term, year=year, reversal_of__isnull=True) \
            .select_related("reversed_by").order_by("-received_on", "-id")
        log_event(action=f"{m.role}_VIEWED_FEES", object_type="LearnerProfile", object_id=learner.admission_number, request=request,
                  tenant_id=m.tenant_id, metadata={"term": term, "year": year})
        return Response({"learner": {"full_name": learner.full_name, "admission_number": learner.admission_number, "grade": learner.grade},
                         "term": term, "year": year, "terms": terms,
                         "items": [{"name": i.name, "amount": _money(i.amount_kes)} for i in items if not i.optional or i.id in opted],
                         "payments": [{"amount": _money(p.amount_kes), "source": p.get_source_display(), "reference": p.reference,
                                       "received_on": p.received_on.isoformat(), "reversed": hasattr(p, "reversed_by")} for p in pays]})


class ParentReportView(APIView):
    permission_classes = [IsParent]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        learner = _child(m, request.query_params.get("learner_id"))
        term, year = _term_year(request.query_params)
        rep = term_report(m.tenant_id, learner.grade, learner.stream, term, year)
        mine = next((r for r in rep["rows"] if r["learner_id"] == str(learner.id)), None)
        log_event(action=f"{m.role}_VIEWED_REPORT", object_type="LearnerProfile", object_id=learner.admission_number, request=request,
                  tenant_id=m.tenant_id, metadata={"term": term, "year": year})
        return Response({"learner": {"full_name": learner.full_name, "admission_number": learner.admission_number, "grade": learner.grade, "stream": learner.stream},
                         "term": term, "year": year, "subjects": rep["subjects"], "class_size": rep["class_size"],
                         "scores": mine["scores"] if mine else {}, "overall": mine["overall"] if mine else None,
                         "position": mine["position"] if mine else None})