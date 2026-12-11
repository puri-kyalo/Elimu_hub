"""M-Pesa school fees: Safaricom's payment notice endpoint, and the bursar's inbox for the ones that need a human."""
import secrets
import string

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import log_event
from .fee_views import IsBursarStaff, _term_year
from .models import LearnerProfile, MpesaFeeReceipt, SchoolMpesaAccount
from .mpesa_fees import S, _log, process_c2b, record_payment
from .netutils import ip_in, parse_networks
from .store_views import simulation_enabled
from .tenancy import set_current_tenant

OK = {"ResultCode": 0, "ResultDesc": "Accepted"}


class MpesaFeeConfirmView(APIView):
    """Safaricom posts every payment to the school's till or paybill here. The secret in the address says which school it is for."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "mpesa_callback"

    def post(self, request, token):
        account = SchoolMpesaAccount.objects.filter(token=token, is_active=True).select_related("tenant").first()
        if account is None:
            raise PermissionDenied("Forbidden.")
        allowed = parse_networks(settings.MPESA_CALLBACK_IPS)
        if allowed and not ip_in(request.META.get("REMOTE_ADDR"), allowed):
            log_event(action="MPESA_FEE_BAD_IP", object_type="SchoolMpesaAccount", object_id=str(account.pk), tenant_id=account.tenant_id, request=request)
            raise PermissionDenied("Forbidden.")
        data = request.data if isinstance(request.data, dict) else {}
        if str(data.get("BusinessShortCode", "")).strip() != account.shortcode:
            log_event(action="MPESA_FEE_WRONG_SHORTCODE", object_type="SchoolMpesaAccount", object_id=str(account.pk), tenant_id=account.tenant_id, request=request)
            return Response({"ResultCode": 1, "ResultDesc": "Wrong shortcode"}, status=400)
        set_current_tenant(account.tenant_id)
        try:
            process_c2b(account, data, request)
        except ValueError:
            return Response({"ResultCode": 1, "ResultDesc": "Malformed"}, status=400)
        return Response(OK)


def _mask(phone):
    p = str(phone or "")
    return f"{p[:6]}***{p[-3:]}" if len(p) >= 10 else ""


def _row(r):
    return {"id": r.pk, "trans_id": r.trans_id, "amount": float(r.amount_kes), "payer": r.payer_name, "phone": _mask(r.msisdn),
            "bill_ref": r.bill_ref, "paid_at": r.paid_at.isoformat(), "status": r.status, "note": r.note,
            "learner": r.learner.full_name if r.learner_id else "", "admission_number": r.learner.admission_number if r.learner_id else "",
            "grade": r.learner.grade if r.learner_id else ""}


class MpesaInboxView(APIView):
    permission_classes = [IsBursarStaff]
    throttle_scope = "analytics"

    def get(self, request):
        tid = request.active_membership.tenant_id
        base = MpesaFeeReceipt.objects.filter(tenant_id=tid)
        counts = {k: base.filter(status=k).count() for k in (S.MATCHED, S.UNMATCHED, S.DISMISSED)}
        attention = list(base.filter(status=S.UNMATCHED).select_related("learner").order_by("-paid_at")[:100])
        recent = list(base.exclude(status=S.UNMATCHED).select_related("learner").order_by("-paid_at")[:30])
        return Response({"configured": SchoolMpesaAccount.objects.filter(tenant_id=tid, is_active=True).exists(),
                         "simulation": simulation_enabled(), "counts": counts,
                         "attention": [_row(r) for r in attention], "recent": [_row(r) for r in recent]})


def _receipt(request, pk):
    r = MpesaFeeReceipt.objects.select_related("learner").filter(tenant_id=request.active_membership.tenant_id, pk=pk).first()
    if r is None:
        raise NotFound("No such payment.")
    if r.status != S.UNMATCHED:
        raise ValidationError({"detail": "This payment has already been dealt with."})
    return r


class MpesaResolveView(APIView):
    """The bursar picks the learner and term for a payment the system could not place."""
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def post(self, request, pk):
        m = request.active_membership
        r = _receipt(request, pk)
        adm = str(request.data.get("admission_number", "")).strip()
        learner = LearnerProfile.objects.filter(tenant_id=m.tenant_id, admission_number__iexact=adm).first()
        if learner is None:
            raise ValidationError({"admission_number": "No learner with that admission number in your school."})
        term, year = _term_year(request.data)
        try:
            with transaction.atomic():
                pay = record_payment(r, learner, term, year, by=request.user)
        except (ValueError, IntegrityError) as e:
            raise ValidationError({"detail": str(e)})
        _log("FEE_MPESA_RESOLVED", r, request, learner=learner.admission_number, term=term, year=year, payment=pay.pk)
        return Response({"payment": pay.pk})


class MpesaDismissView(APIView):
    """Set a payment aside (refunded, paid for another purpose, or handled outside the system), with a reason."""
    permission_classes = [IsBursarStaff]
    throttle_scope = "attendance"

    def post(self, request, pk):
        r = _receipt(request, pk)
        reason = str(request.data.get("reason", "")).strip()
        if not 5 <= len(reason) <= 200:
            raise ValidationError({"reason": "Say why, in 5 to 200 characters."})
        r.status, r.note, r.resolved_by = S.DISMISSED, reason, request.user
        r.save(update_fields=["status", "note", "resolved_by"])
        _log("FEE_MPESA_DISMISSED", r, request, reason=reason)
        return Response({"status": r.status})


class MpesaSimulateView(APIView):
    """Local testing only: pretends Safaricom sent a payment, through exactly the same code as a real one."""
    permission_classes = [IsBursarStaff]
    throttle_scope = "checkout"

    def post(self, request):
        if not simulation_enabled():
            raise Http404()
        m = request.active_membership
        account, _ = SchoolMpesaAccount.objects.get_or_create(tenant_id=m.tenant_id, defaults={"shortcode": "SIM000"})
        d = request.data
        payload = {"TransID": "SIM" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(7)),
                   "TransAmount": d.get("amount"), "BillRefNumber": str(d.get("bill_ref", ""))[:40], "MSISDN": str(d.get("msisdn", ""))[:20],
                   "FirstName": str(d.get("name", "Test Parent"))[:40], "TransTime": timezone.localtime().strftime("%Y%m%d%H%M%S")}
        try:
            receipt, _new = process_c2b(account, payload, request)
        except ValueError:
            raise ValidationError({"amount": "Enter an amount in KES, like 5000."})
        return Response(_row(receipt), status=201)