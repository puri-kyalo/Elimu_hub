"""Bursar: fee structure per grade, payments (M-Pesa code, bank, cash, bursary, CDF) and learner balances.
Payments are append-only; a mistake is corrected by a reversal."""
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER, STREAM_RE
from .audit import log_event
from .models import FeeItem, FeeOptIn, FeePayment, GradeLevel, LearnerProfile, TenantMembership
from .permissions import otp_ok, resolve_membership
from .tenancy import set_current_tenant

R = TenantMembership.Role
FEE_ROLES = {R.BURSAR, R.PRINCIPAL}
Src = FeePayment.Source
MPESA_RE = re.compile(r"^[A-Z0-9]{10}$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_/ ]{2,39}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 &/\-\.]{1,59}$")
MAX_AMOUNT = Decimal("5000000")
TWO = Decimal("0.01")
SPONSORED = {Src.BURSARY, Src.CDF}


class IsBursarStaff(BasePermission):
    message = "Fees are for the school bursar and the principal."

    def has_permission(self, request, view):
        m = resolve_membership(request)
        if getattr(request, "subscription_expired", False):
            self.message = "This school's monthly subscription has ended. Renew it to regain access."
        if m is None or m.role not in FEE_ROLES:
            if getattr(request.user, "is_authenticated", False):
                log_event(action="ACCESS_DENIED", object_type="fees", request=request,
                          metadata={"path": request.path, "role": getattr(m, "role", None)})
            return False
        if m.role in settings.OTP_REQUIRED_ROLES and not otp_ok(request):
            return False
        request.active_membership = m
        set_current_tenant(m.tenant_id)
        return True


# ---------------------------------------------------------------- calculations (also used by e-Analytics)
def active_payments(tenant_id):
    """Payments that count: not themselves a reversal, and not reversed."""
    return FeePayment.objects.filter(tenant_id=tenant_id, reversal_of__isnull=True, reversed_by__isnull=True)


def charges_for(tenant_id, learners, term, year):
    """{learner_id: Decimal charged}: compulsory items for the grade, plus optional items the learner is opted into."""
    items = list(FeeItem.objects.filter(tenant_id=tenant_id, term=term, year=year))
    compulsory, optional_ids = defaultdict(Decimal), {}
    for it in items:
        if it.optional:
            optional_ids[it.id] = it
        else:
            compulsory[it.grade] += it.amount_kes
    optin = defaultdict(Decimal)
    if optional_ids:
        for lid, item_id in FeeOptIn.objects.filter(tenant_id=tenant_id, item_id__in=list(optional_ids)).values_list("learner_id", "item_id"):
            optin[lid] += optional_ids[item_id].amount_kes
    return {l.id: compulsory[l.grade] + optin[l.id] for l in learners}


def paid_for(tenant_id, learner_ids, term, year):
    """{learner_id: {source: Decimal}} from payments that still count."""
    out = defaultdict(lambda: defaultdict(Decimal))
    qs = active_payments(tenant_id).filter(learner_id__in=list(learner_ids), term=term, year=year)
    for lid, src, amt in qs.values_list("learner_id", "source", "amount_kes"):
        out[lid][src] += amt
    return out


def _money(x):
    return float(Decimal(x).quantize(TWO))


def _decimal(value, field, low=Decimal("0"), allow_zero=True):
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError({field: "Enter an amount in KES."})
    if not d.is_finite() or d != d.quantize(TWO):
        raise ValidationError({field: "Use at most two decimal places."})
    if d < low or (d == 0 and not allow_zero) or d > MAX_AMOUNT:
        raise ValidationError({field: "Amount is out of range." if allow_zero else "Enter an amount above zero."})
    return d


def _term_year(src):
    today = timezone.localdate()
    try:
        term, year = int(src.get("term", 0)), int(src.get("year", today.year))
    except (TypeError, ValueError):
        raise ValidationError({"detail": "Term and year must be numbers."})
    if term not in (1, 2, 3) or not (today.year - 1 <= year <= today.year + 1):
        raise ValidationError({"detail": "Choose term 1, 2 or 3 of last year, this year or next year."})
    return term, year


def _grade(src):
    grade = str(src.get("grade", "")).strip()
    if grade not in GradeLevel.values:
        raise ValidationError({"grade": "Unknown grade."})
    return grade


def _learner(m, learner_id):
    try:
        return LearnerProfile.objects.get(tenant_id=m.tenant_id, id=learner_id)
    except (LearnerProfile.DoesNotExist, ValueError, TypeError, DjangoValidationError):
        raise NotFound("Learner not found in this school.")


# ---------------------------------------------------------------- fee structure
class FeeItemView(APIView):
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        grade, (term, year) = _grade(request.query_params), _term_year(request.query_params)
        items = FeeItem.objects.filter(tenant_id=m.tenant_id, grade=grade, term=term, year=year).order_by("optional", "name")
        return Response({"grade": grade, "term": term, "year": year, "results": [
            {"id": i.id, "name": i.name, "amount": _money(i.amount_kes), "optional": i.optional} for i in items],
            "total_compulsory": _money(sum((i.amount_kes for i in items if not i.optional), Decimal("0")))})

    def post(self, request):
        m = request.active_membership
        d = request.data
        grade, (term, year) = _grade(d), _term_year(d)
        name = str(d.get("name", "")).strip()
        if not NAME_RE.match(name):
            raise ValidationError({"name": "Name the fee item, for example Tuition, Boarding, Transport or Lunch."})
        amount = _decimal(d.get("amount"), "amount")
        optional = d.get("optional") is True
        with transaction.atomic():
            item, created = FeeItem.objects.select_for_update().get_or_create(
                tenant_id=m.tenant_id, name=name, grade=grade, term=term, year=year,
                defaults={"amount_kes": amount, "optional": optional})
            old = None if created else {"amount": str(item.amount_kes), "optional": item.optional}
            if not created:
                if item.optional and not optional and item.optins.exists():
                    raise ValidationError({"optional": "Learners are already opted into this item. It must stay optional."})
                item.amount_kes, item.optional = amount, optional
                item.save(update_fields=["amount_kes", "optional"])
        log_event(action="FEE_ITEM_SET", object_type="FeeItem", object_id=str(item.id), request=request, tenant_id=m.tenant_id,
                  metadata={"name": name, "grade": grade, "term": term, "year": year, "amount": str(amount), "optional": optional, "was": old})
        return Response({"id": item.id, "created": created}, status=201 if created else 200)


def _no_overpayment(tenant_id, grade, term, year):
    """After a fee item changes, nobody in the grade may have paid more than they are now charged. Called inside a transaction."""
    learners = list(LearnerProfile.objects.filter(tenant_id=tenant_id, grade=grade))
    if not learners:
        return
    charged = charges_for(tenant_id, learners, term, year)
    paid = paid_for(tenant_id, [l.id for l in learners], term, year)
    for l in learners:
        total = sum(paid[l.id].values(), Decimal("0")) if l.id in paid else Decimal("0")
        if total > charged[l.id]:
            raise ValidationError({"detail": f"Not done: {l.full_name} has already paid KES {total:,.2f}, which is more than the new total of "
                                             f"KES {charged[l.id]:,.2f}. Reverse that payment first, or keep the item."})


class FeeItemChangeView(APIView):
    """Correct or remove one fee item. Money already received is never lost: a change that would leave a learner overpaid is refused."""
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def patch(self, request, pk):
        m = request.active_membership
        d = request.data
        with transaction.atomic():
            item = FeeItem.objects.select_for_update().filter(tenant_id=m.tenant_id, pk=pk).first()
            if item is None:
                raise NotFound("Fee item not found.")
            was = {"name": item.name, "amount": str(item.amount_kes), "optional": item.optional}
            if "name" in d:
                name = str(d.get("name", "")).strip()
                if not NAME_RE.match(name):
                    raise ValidationError({"name": "Name the fee item, for example Tuition, Boarding, Transport or Lunch."})
                if name != item.name and FeeItem.objects.filter(tenant_id=m.tenant_id, name=name, grade=item.grade, term=item.term, year=item.year).exists():
                    raise ValidationError({"name": "This grade already has a fee item with that name."})
                item.name = name
            if "amount" in d:
                item.amount_kes = _decimal(d.get("amount"), "amount")
            if "optional" in d:
                optional = d.get("optional") is True
                if item.optional and not optional and item.optins.exists():
                    raise ValidationError({"optional": "Learners are already opted into this item. It must stay optional."})
                item.optional = optional
            item.save()
            _no_overpayment(m.tenant_id, item.grade, item.term, item.year)
        log_event(action="FEE_ITEM_EDITED", object_type="FeeItem", object_id=str(item.id), request=request, tenant_id=m.tenant_id,
                  metadata={"was": was, "now": {"name": item.name, "amount": str(item.amount_kes), "optional": item.optional}})
        return Response({"id": item.id})

    def delete(self, request, pk):
        m = request.active_membership
        with transaction.atomic():
            item = FeeItem.objects.select_for_update().filter(tenant_id=m.tenant_id, pk=pk).first()
            if item is None:
                raise NotFound("Fee item not found.")
            info = {"name": item.name, "grade": item.grade, "term": item.term, "year": item.year, "amount": str(item.amount_kes), "optional": item.optional}
            grade, term, year = item.grade, item.term, item.year
            item.delete()
            _no_overpayment(m.tenant_id, grade, term, year)
        log_event(action="FEE_ITEM_REMOVED", object_type="FeeItem", object_id=str(pk), request=request, tenant_id=m.tenant_id, metadata=info)
        return Response(status=204)


class FeeOptInView(APIView):
    """Set exactly which optional items one learner takes this term."""
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def post(self, request):
        m = request.active_membership
        term, year = _term_year(request.data)
        learner = _learner(m, request.data.get("learner_id"))
        ids = request.data.get("fee_item_ids")
        if not isinstance(ids, list) or len(ids) > 30 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ValidationError({"fee_item_ids": "Send a list of fee items."})
        items = list(FeeItem.objects.filter(tenant_id=m.tenant_id, id__in=ids,
                                            grade=learner.grade, term=term, year=year, optional=True))
        if len(items) != len(set(ids)):
            raise ValidationError({"fee_item_ids": "Each item must be an optional fee item for this learner's grade and term."})
        with transaction.atomic():
            scope = FeeOptIn.objects.filter(tenant_id=m.tenant_id, learner=learner, item__term=term, item__year=year)
            scope.exclude(item__in=items).delete()
            have = set(scope.values_list("item_id", flat=True))
            FeeOptIn.objects.bulk_create([FeeOptIn(tenant_id=m.tenant_id, learner=learner, item=i) for i in items if i.id not in have])
        log_event(action="FEE_OPTIN_SET", object_type="LearnerProfile", object_id=learner.admission_number, request=request,
                  tenant_id=m.tenant_id, metadata={"term": term, "year": year, "items": sorted(i.name for i in items)})
        return Response({"opted_in": len(items)})


# ---------------------------------------------------------------- ledger and statement
class FeeLedgerView(APIView):
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        grade, (term, year) = _grade(request.query_params), _term_year(request.query_params)
        stream = request.query_params.get("stream", "ALL")
        if stream != "ALL" and not STREAM_RE.match(stream):
            raise ValidationError({"stream": "Invalid stream."})
        qs = LearnerProfile.objects.filter(tenant_id=m.tenant_id, grade=grade)
        if stream != "ALL":
            qs = qs.filter(stream=stream)
        learners = list(qs.order_by("stream", "full_name"))
        charged = charges_for(m.tenant_id, learners, term, year)
        paid = paid_for(m.tenant_id, [l.id for l in learners], term, year)
        rows, tot = [], defaultdict(Decimal)
        for l in learners:
            by = paid.get(l.id, {})
            parents = sum((v for s, v in by.items() if s not in SPONSORED), Decimal("0"))
            sponsor = sum((v for s, v in by.items() if s in SPONSORED), Decimal("0"))
            balance = charged[l.id] - parents - sponsor
            rows.append({"learner_id": str(l.id), "admission_number": l.admission_number, "full_name": l.full_name, "stream": l.stream,
                         "charged": _money(charged[l.id]), "paid": _money(parents), "sponsored": _money(sponsor), "balance": _money(balance)})
            tot["charged"] += charged[l.id]; tot["paid"] += parents; tot["sponsored"] += sponsor; tot["balance"] += balance
        pct = round(float((tot["paid"] + tot["sponsored"]) * 100 / tot["charged"]), 1) if tot["charged"] else None
        return Response({"grade": grade, "stream": stream, "term": term, "year": year, "rows": rows,
                         "totals": {k: _money(v) for k, v in tot.items()}, "collected_pct": pct})


class FeeStatementView(APIView):
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def get(self, request):
        m = request.active_membership
        term, year = _term_year(request.query_params)
        learner = _learner(m, request.query_params.get("learner_id"))
        items = list(FeeItem.objects.filter(tenant_id=m.tenant_id, grade=learner.grade, term=term, year=year).order_by("optional", "name"))
        opted = set(FeeOptIn.objects.filter(tenant_id=m.tenant_id, learner=learner, item__in=items).values_list("item_id", flat=True))
        pays = FeePayment.objects.filter(tenant_id=m.tenant_id, learner=learner, term=term, year=year).select_related("recorded_by", "reversed_by").order_by("-created_at")
        pay_rows = [{"id": p.id, "amount": _money(p.amount_kes), "source": p.source, "reference": p.reference, "received_on": p.received_on.isoformat(),
                     "reason": p.reason, "is_reversal": p.reversal_of_id is not None, "reversed": hasattr(p, "reversed_by"),
                     "by": getattr(p.recorded_by, "username", "")} for p in pays]
        charged = charges_for(m.tenant_id, [learner], term, year)[learner.id]
        paid = sum((v for v in paid_for(m.tenant_id, [learner.id], term, year)[learner.id].values()), Decimal("0"))
        return Response({"learner": {"id": str(learner.id), "full_name": learner.full_name, "admission_number": learner.admission_number, "grade": learner.grade},
                         "term": term, "year": year,
                         "items": [{"id": i.id, "name": i.name, "amount": _money(i.amount_kes), "optional": i.optional,
                                    "charged": (not i.optional) or i.id in opted} for i in items],
                         "payments": pay_rows, "charged": _money(charged), "paid": _money(paid), "balance": _money(charged - paid)})


# ---------------------------------------------------------------- payments
class FeePaymentView(APIView):
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def post(self, request):
        m = request.active_membership
        d = request.data
        term, year = _term_year(d)
        amount = _decimal(d.get("amount"), "amount", allow_zero=False)
        source = str(d.get("source", ""))
        if source not in Src.values:
            raise ValidationError({"source": "Choose M-Pesa, Bank, Cash, Bursary or CDF."})
        reference = str(d.get("reference", "") or "").strip()
        if source == Src.MPESA:
            reference = reference.upper()
            if not MPESA_RE.match(reference):
                raise ValidationError({"reference": "An M-Pesa code is 10 letters and numbers, like TL94K82MPQ."})
        elif source != Src.CASH and not reference:
            raise ValidationError({"reference": "Enter the slip, cheque or award number."})
        if reference and not REF_RE.match(reference):
            raise ValidationError({"reference": "Use letters, numbers and dashes only."})
        try:
            received = dt.date.fromisoformat(str(d.get("received_on") or timezone.localdate().isoformat()))
        except ValueError:
            raise ValidationError({"received_on": "Use the format YYYY-MM-DD."})
        if received > timezone.localdate() or received < timezone.localdate() - dt.timedelta(days=400):
            raise ValidationError({"received_on": "The date cannot be in the future or more than a year back."})
        with transaction.atomic():
            learner = LearnerProfile.objects.select_for_update().filter(tenant_id=m.tenant_id, id=d.get("learner_id")).first() \
                if self._valid_uuid(d.get("learner_id")) else None
            if learner is None:
                raise NotFound("Learner not found in this school.")
            if reference and FeePayment.objects.filter(tenant_id=m.tenant_id, source=source, reference=reference).exists():
                raise ValidationError({"reference": "This reference has already been recorded."})
            charged = charges_for(m.tenant_id, [learner], term, year)[learner.id]
            paid = sum((v for v in paid_for(m.tenant_id, [learner.id], term, year)[learner.id].values()), Decimal("0"))
            if amount > charged - paid:
                raise ValidationError({"amount": f"That is more than the outstanding balance of KES {charged - paid:,.2f}. "
                                                 "Set the fee items first, or check the amount."})
            p = FeePayment.objects.create(tenant_id=m.tenant_id, learner=learner, term=term, year=year, amount_kes=amount, source=source,
                                          reference=reference, received_on=received, recorded_by=request.user)
        log_event(action="FEE_PAYMENT_RECORDED", object_type="FeePayment", object_id=str(p.id), request=request, tenant_id=m.tenant_id,
                  metadata={"learner": learner.admission_number, "amount": str(amount), "source": source, "reference": reference, "term": term, "year": year})
        return Response({"id": p.id, "balance": _money(charged - paid - amount)}, status=201)

    @staticmethod
    def _valid_uuid(v):
        import uuid
        try:
            uuid.UUID(str(v)); return True
        except ValueError:
            return False


class FeeReverseView(APIView):
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def post(self, request, pk):
        m = request.active_membership
        reason = str(request.data.get("reason", "")).strip()
        if len(reason) < 5 or len(reason) > 200:
            raise ValidationError({"reason": "Say why, in 5 to 200 characters."})
        with transaction.atomic():
            p = FeePayment.objects.select_for_update().filter(tenant_id=m.tenant_id, pk=pk).first()
            if p is None:
                raise NotFound("Payment not found.")
            if p.reversal_of_id is not None or FeePayment.objects.filter(reversal_of=p).exists():
                raise ValidationError({"detail": "This payment is already reversed, or is itself a reversal."})
            FeePayment.objects.create(tenant_id=m.tenant_id, learner=p.learner, term=p.term, year=p.year, amount_kes=p.amount_kes,
                                      source=p.source, reference="", received_on=timezone.localdate(), recorded_by=request.user,
                                      reversal_of=p, reason=reason)
        log_event(action="FEE_PAYMENT_REVERSED", object_type="FeePayment", object_id=str(p.id), request=request, tenant_id=m.tenant_id,
                  metadata={"learner": p.learner.admission_number, "amount": str(p.amount_kes), "reference": p.reference, "reason": reason})
        return Response({"reversed": p.id})