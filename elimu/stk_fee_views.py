"""Payment requests for school fees: the bursar or a linked parent asks for an M-Pesa prompt on a phone.
Money goes straight to the school's own till or paybill. A parent can only pay for their own linked children."""
import secrets
import string
import uuid
from decimal import Decimal

from django.conf import settings
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from . import stk_fees
from .audit import log_event
from .fee_views import FEE_ROLES, _term_year, charges_for, paid_for
from .models import FeeStkRequest, LearnerProfile, ParentLink, SchoolMpesaAccount, TenantMembership
from .netutils import ip_in, parse_networks
from .permissions import otp_ok, resolve_membership
from .store_views import simulation_enabled
from .tenancy import set_current_tenant

R = TenantMembership.Role
St = FeeStkRequest.Status


class CanRequestPayment(BasePermission):
    message = "Payment requests are for the bursar, the principal and the child's parent."

    def has_permission(self, request, view):
        m = resolve_membership(request)
        if getattr(request, "subscription_expired", False):
            self.message = "This school's monthly subscription has ended."
        if m is None or m.role not in (FEE_ROLES | {R.PARENT}):
            return False
        if m.role in settings.OTP_REQUIRED_ROLES and not otp_ok(request):
            return False
        request.active_membership = m
        set_current_tenant(m.tenant_id)
        return True


def _learner_for(m, learner_id):
    try:
        uuid.UUID(str(learner_id))
    except ValueError:
        raise NotFound("Learner not found.")
    qs = LearnerProfile.objects.filter(tenant_id=m.tenant_id, id=learner_id)
    if m.role == R.PARENT:
        qs = qs.filter(id__in=ParentLink.objects.filter(tenant_id=m.tenant_id, user=m.user).values("learner_id"))
    learner = qs.first()
    if learner is None:
        raise NotFound("Learner not found.")        # same answer for "not yours" and "does not exist"
    return learner


def _view(req):
    return {"id": str(req.pk), "status": req.status, "status_name": req.get_status_display(), "message": req.result_desc,
            "amount": float(req.amount_kes), "receipt": req.receipt, "simulated": req.simulated}


class FeeStkRequestView(APIView):
    """Start a payment request."""
    permission_classes = [CanRequestPayment]
    throttle_scope = "checkout"

    def post(self, request):
        m = request.active_membership
        d = request.data
        learner = _learner_for(m, d.get("learner_id"))
        term, year = _term_year(d)
        simulated = simulation_enabled()
        account = SchoolMpesaAccount.objects.filter(tenant_id=m.tenant_id, is_active=True).first()
        if simulated and account is None:
            account = SchoolMpesaAccount.objects.create(tenant_id=m.tenant_id, shortcode="SIM000")
        if account is None or not (simulated or account.stk_ready):
            raise ValidationError({"detail": "Online payment is not switched on for this school yet. Please pay at the school's M-Pesa number and use the "
                                             "child's admission number as the account."})
        phone = stk_fees.clean_phone(d.get("phone") or learner.guardian_phone)
        if not phone:
            raise ValidationError({"phone": "Enter a Safaricom number like 0712345678."})
        try:
            amount = Decimal(str(d.get("amount")))
        except Exception:
            raise ValidationError({"amount": "Enter the amount in KES."})
        if not amount.is_finite() or amount != amount.to_integral_value() or amount < 1:
            raise ValidationError({"amount": "Enter a whole number of shillings, like 5000."})
        charged = charges_for(m.tenant_id, [learner], term, year)[learner.id]
        paid = sum(paid_for(m.tenant_id, [learner.id], term, year)[learner.id].values(), Decimal("0"))
        waiting = FeeStkRequest.objects.filter(tenant_id=m.tenant_id, learner=learner, status=St.PENDING).order_by("-created_at").first()
        if waiting is not None:
            stk_fees.expire_if_old(waiting)
            if waiting.status == St.PENDING and (timezone.now() - waiting.created_at).total_seconds() < stk_fees.MIN_GAP_SECONDS * 2:
                raise ValidationError({"detail": "A payment request is already waiting for approval on the phone. Wait a minute, then try again."})
        if amount > charged - paid:
            raise ValidationError({"amount": f"That is more than the outstanding balance of KES {charged - paid:,.0f}."})
        if amount > stk_fees.MAX_STK_AMOUNT:
            raise ValidationError({"amount": f"One request can be at most KES {stk_fees.MAX_STK_AMOUNT:,}. Send two requests."})

        req = FeeStkRequest.objects.create(tenant_id=m.tenant_id, learner=learner, term=term, year=year, amount_kes=amount, msisdn=phone,
                                           requested_by=request.user, simulated=simulated)
        if simulated:
            req.checkout_request_id = f"SIM-{uuid.uuid4().hex}"
        else:
            callback = f"{settings.PUBLIC_BASE_URL}{reverse('fee-stk-callback', args=[account.token])}"
            try:
                result = stk_fees.push(account, req, learner, callback)
                req.checkout_request_id = str(result.get("CheckoutRequestID", ""))[:80]
                if not req.checkout_request_id:
                    raise ValueError("no id")
            except Exception:
                req.status, req.result_desc = St.FAILED, "Could not reach M-Pesa. Please try again."
                req.save(update_fields=["status", "result_desc"])
                log_event(action="FEE_STK_FAILED_TO_START", object_type="FeeStkRequest", object_id=str(req.pk), request=request, tenant_id=m.tenant_id)
                raise ValidationError({"detail": req.result_desc})
        req.save(update_fields=["checkout_request_id"])
        log_event(action="FEE_STK_REQUESTED", object_type="FeeStkRequest", object_id=str(req.pk), request=request, tenant_id=m.tenant_id,
                  metadata={"learner": learner.admission_number, "amount": str(amount), "term": term, "year": year, "by": m.role, "simulated": simulated})
        return Response({**_view(req), "message": "Test mode: use the test buttons." if simulated else "Approve the M-Pesa prompt on the phone."}, status=202)


def _mine(request, pk):
    m = request.active_membership
    try:
        uuid.UUID(str(pk))
    except ValueError:
        raise NotFound("Not found.")
    req = FeeStkRequest.objects.select_related("learner").filter(tenant_id=m.tenant_id, pk=pk).first()
    if req is None or (m.role == R.PARENT and req.requested_by_id != request.user.pk):
        raise NotFound("Not found.")
    return req


class FeeStkInfoView(APIView):
    """What can this school's parents do about paying? Online request, pay at the school's till/paybill, or pay at the school office."""
    permission_classes = [CanRequestPayment]
    throttle_scope = "payment_status"

    def get(self, request):
        m = request.active_membership
        account = SchoolMpesaAccount.objects.filter(tenant_id=m.tenant_id, is_active=True).first()
        real = account is not None and not account.shortcode.startswith("SIM")
        buy_goods = bool(account) and account.stk_kind == "BUYGOODS"
        return Response({
            "online": bool(simulation_enabled() or (account is not None and account.stk_ready)),
            "mpesa": real,
            "kind": ("BUYGOODS" if buy_goods else "PAYBILL") if real else "",
            "number": (account.stk_party_b or account.shortcode) if real and buy_goods else (account.shortcode if real else ""),
        })


class FeeStkStatusView(APIView):
    permission_classes = [CanRequestPayment]
    throttle_scope = "payment_status"

    def get(self, request, pk):
        return Response(_view(stk_fees.expire_if_old(_mine(request, pk))))


class FeeStkSimulateView(APIView):
    """Local testing only: plays the part of the phone (pay or cancel), through the same code as a real callback."""
    permission_classes = [CanRequestPayment]
    throttle_scope = "checkout"

    def post(self, request, pk):
        if not simulation_enabled():
            raise Http404()
        req = _mine(request, pk)
        if req.status != St.PENDING:
            return Response(_view(req))
        if request.data.get("outcome") == "pay":
            account = SchoolMpesaAccount.objects.get(tenant_id=req.tenant_id)
            no = "SIM" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(7))
            try:
                stk_fees.settle(req, account, no, req.amount_kes, timezone.localtime().strftime("%Y%m%d%H%M%S"), request)
            except ValueError as e:
                raise ValidationError({"detail": str(e)})
        else:
            req.status, req.result_desc = St.FAILED, "Cancelled on the phone."
            req.save(update_fields=["status", "result_desc"])
        return Response(_view(req))


class FeeStkCallbackView(APIView):
    """Safaricom reports the result here. Checked by: secret address + Safaricom IP list + a direct question back to Safaricom."""
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "mpesa_callback"

    def post(self, request, token):
        account = SchoolMpesaAccount.objects.filter(token=token, is_active=True).first()
        if account is None:
            raise PermissionDenied("Forbidden.")
        allowed = parse_networks(settings.MPESA_CALLBACK_IPS)
        if allowed and not ip_in(request.META.get("REMOTE_ADDR"), allowed):
            log_event(action="FEE_STK_BAD_IP", object_type="SchoolMpesaAccount", object_id=str(account.pk), tenant_id=account.tenant_id, request=request)
            raise PermissionDenied("Forbidden.")
        try:
            cb = request.data["Body"]["stkCallback"]
            checkout_id = str(cb["CheckoutRequestID"])
            code = int(cb["ResultCode"])
            items = {i["Name"]: i.get("Value") for i in cb.get("CallbackMetadata", {}).get("Item", [])}
        except (KeyError, TypeError, ValueError, AttributeError):
            return Response({"ResultCode": 1, "ResultDesc": "Malformed"}, status=400)
        req = FeeStkRequest.objects.select_related("learner").filter(tenant_id=account.tenant_id, checkout_request_id=checkout_id).first()
        if req is None:
            return Response({"ResultCode": 0, "ResultDesc": "Unknown request"})
        set_current_tenant(account.tenant_id)
        if req.status == St.PAID:
            return Response({"ResultCode": 0, "ResultDesc": "Already recorded"})
        if code != 0:
            req.status, req.result_desc = St.FAILED, str(cb.get("ResultDesc", "Not paid"))[:200]
            req.save(update_fields=["status", "result_desc"])
            log_event(action="FEE_STK_DECLINED", object_type="FeeStkRequest", object_id=str(req.pk), tenant_id=req.tenant_id, request=request, metadata={"code": code})
            return Response({"ResultCode": 0, "ResultDesc": "Noted"})
        if settings.MPESA_VERIFY_WITH_QUERY:
            try:
                if int(stk_fees.query(account, checkout_id).get("ResultCode", -1)) != 0:
                    return Response({"ResultCode": 1, "ResultDesc": "Not confirmed"}, status=400)
            except Exception:
                return Response({"ResultCode": 1, "ResultDesc": "Verification unavailable, retry"}, status=503)
        try:
            paid = Decimal(str(items.get("Amount")))
        except Exception:
            return Response({"ResultCode": 1, "ResultDesc": "Malformed"}, status=400)
        if paid != req.amount_kes:
            log_event(action="FEE_STK_AMOUNT_MISMATCH", object_type="FeeStkRequest", object_id=str(req.pk), tenant_id=req.tenant_id, request=request,
                      metadata={"asked": str(req.amount_kes), "paid": str(paid)})
        try:
            stk_fees.settle(req, account, items.get("MpesaReceiptNumber"), paid, str(items.get("TransactionDate", "")), request)
        except ValueError:
            return Response({"ResultCode": 1, "ResultDesc": "Malformed"}, status=400)
        return Response({"ResultCode": 0, "ResultDesc": "Accepted"})