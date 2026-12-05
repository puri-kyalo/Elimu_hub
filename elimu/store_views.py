import hmac
import secrets
import string
import uuid
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.http import FileResponse, Http404
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import mpesa
from .audit import log_event
from .models import PaymentIntent, Resource, ResourceEntitlement
from .netutils import ip_in, parse_networks
from .payments import reconcile
from .securepaths import UnsafePath, resolve_under
from .serializers import CheckoutSerializer
from .validators import sniff_document_type

LIBRARY_ROOT = Path(settings.BASE_DIR) / "protected_media" / "library"
download_signer = TimestampSigner(salt="elimu-library-downloads")
DOWNLOAD_MAX_AGE_SECONDS = 120


def simulation_enabled() -> bool:
    """Fake payments exist ONLY when DEBUG is on and MPESA_SIMULATE=1. settings.py refuses to start in production with it."""
    return bool(settings.DEBUG and getattr(settings, "MPESA_SIMULATE", False))


class CatalogView(APIView):
    """GET /store/resources/ : the shop window. Prices come from the database; file paths are never exposed."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "catalog"

    def get(self, request):
        owned = set(ResourceEntitlement.objects.filter(user=request.user).values_list("resource_code", flat=True))
        rows = [
            {
                "id": r.code, "title": r.title, "level": r.level, "grade": r.grade, "category": r.category,
                "subject": r.subject, "pages": r.pages, "excerpt": r.excerpt,
                "price": float(r.price_kes) if r.price_kes % 1 else int(r.price_kes),
                "owned": r.code in owned,
            }
            for r in Resource.objects.filter(is_active=True).order_by("created_at", "code")[:500]
        ]
        return Response({"results": rows, "simulated": simulation_enabled()})


class PaymentStatusView(APIView):
    """GET /store/payments/<id>/ : the page polls this after the M-Pesa prompt. Only the buyer can see their own payment."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "payment_status"

    def get(self, request, payment_id):
        intent = PaymentIntent.objects.filter(pk=payment_id, user=request.user).first()
        if intent is None:
            raise Http404()
        return Response({
            "status": intent.status, "amount_kes": str(intent.amount_kes), "receipt": intent.mpesa_receipt or "",
            "resource_codes": intent.resource_codes,
        })


class SimulatePaymentView(APIView):
    """DEV ONLY. POST {outcome: "pay"|"cancel"} completes a SIM- payment through the REAL reconcile() code path."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "checkout"

    def post(self, request, payment_id):
        if not simulation_enabled():
            raise Http404()
        intent = PaymentIntent.objects.filter(pk=payment_id, user=request.user).first()
        if intent is None or not str(intent.checkout_request_id or "").startswith("SIM-"):
            raise Http404()
        cancel = request.data.get("outcome") == "cancel"
        receipt = "SIM" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(7))
        outcome = reconcile(
            checkout_request_id=intent.checkout_request_id, result_code=1 if cancel else 0,
            amount=intent.amount_kes, receipt=receipt, request=request,
        )
        return Response({"outcome": outcome})


class CheckoutView(APIView):
    """POST {resource_codes:[...], phone}. Amount is computed from DB prices; the client never states a price."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "checkout"

    def post(self, request):
        ser = CheckoutSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        codes = sorted(set(ser.validated_data["resource_codes"]))
        owned = set(ResourceEntitlement.objects.filter(user=request.user, resource_code__in=codes)
                    .values_list("resource_code", flat=True))
        resources = list(Resource.objects.filter(code__in=codes, is_active=True).exclude(code__in=owned))
        if not resources:
            raise ValidationError("Nothing to purchase: unknown, inactive or already unlocked resources.")
        total = sum((r.price_kes for r in resources), Decimal("0"))
        intent = PaymentIntent.objects.create(
            user=request.user, resource_codes=[r.code for r in resources], amount_kes=total,
            till_number=settings.MPESA_TILL_NUMBER, msisdn=ser.validated_data["phone"],
        )
        simulated = simulation_enabled()
        if simulated:  # local testing only: no money moves and no Safaricom call is made
            intent.checkout_request_id = f"SIM-{uuid.uuid4().hex}"
        else:
            callback = f"{settings.PUBLIC_BASE_URL}{reverse('mpesa-callback', args=[settings.MPESA_CALLBACK_SECRET])}"
            result = mpesa.stk_push(
                msisdn=intent.msisdn, amount=int(total), reference="ELIMU", description="Elimu Lib", callback_url=callback,
            )
            intent.checkout_request_id = result.get("CheckoutRequestID")
        intent.save(update_fields=["checkout_request_id"])
        log_event(action="CHECKOUT_STARTED", object_type="PaymentIntent", object_id=intent.pk, request=request,
                  metadata={"amount": str(total), "items": intent.resource_codes, "simulated": simulated})
        return Response({"payment_id": str(intent.pk), "amount_kes": str(total), "till": intent.till_number,
                         "simulated": simulated,
                         "message": "Approve the M-Pesa prompt on your phone." if not simulated
                         else "Test mode: no real M-Pesa prompt. Use the test buttons."}, status=202)


class MpesaCallbackView(APIView):
    """Daraja callback. Authenticity = secret path token + source-IP allowlist + server-side STK Query confirmation."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "mpesa_callback"

    def post(self, request, secret):
        if not hmac.compare_digest(secret.encode(), settings.MPESA_CALLBACK_SECRET.encode()):
            raise PermissionDenied("Forbidden.")
        allowed = parse_networks(settings.MPESA_CALLBACK_IPS)
        if allowed and not ip_in(request.META.get("REMOTE_ADDR"), allowed):
            log_event(action="MPESA_CALLBACK_BAD_IP", object_type="PaymentIntent", request=request)
            raise PermissionDenied("Forbidden.")

        try:
            cb = request.data["Body"]["stkCallback"]
            checkout_id = cb["CheckoutRequestID"]
            result_code = int(cb["ResultCode"])
            items = {i["Name"]: i.get("Value") for i in cb.get("CallbackMetadata", {}).get("Item", [])}
        except (KeyError, TypeError, ValueError):
            return Response({"ResultCode": 1, "ResultDesc": "Malformed"}, status=400)

        if result_code == 0 and settings.MPESA_VERIFY_WITH_QUERY:
            try:  # never trust the POST body alone: confirm directly with Safaricom
                if int(mpesa.stk_query(checkout_id).get("ResultCode", -1)) != 0:
                    result_code = 1
            except Exception:
                return Response({"ResultCode": 1, "ResultDesc": "Verification unavailable, retry"}, status=503)

        outcome = reconcile(
            checkout_request_id=checkout_id, result_code=result_code,
            amount=items.get("Amount"), receipt=items.get("MpesaReceiptNumber"), request=request,
        )
        return Response({"ResultCode": 0, "ResultDesc": outcome})


class DownloadLinkView(APIView):
    """POST /store/resources/<code>/download-link/ : short-lived signed URL, only for entitled users."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "downloads"

    def post(self, request, code):
        if not ResourceEntitlement.objects.filter(user=request.user, resource_code=code).exists():
            raise PermissionDenied("Purchase required.")
        token = download_signer.sign(f"{request.user.pk}:{code}")
        return Response({"url": reverse("library-download", args=[token]), "expires_in": DOWNLOAD_MAX_AGE_SECONDS})


class LibraryDownloadView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "downloads"

    def get(self, request, token):
        try:
            user_id, code = download_signer.unsign(token, max_age=DOWNLOAD_MAX_AGE_SECONDS).split(":", 1)
        except (BadSignature, SignatureExpired, ValueError):
            raise PermissionDenied("Invalid or expired link.")
        if str(request.user.pk) != user_id:
            raise PermissionDenied("Link was issued to another user.")
        if not ResourceEntitlement.objects.filter(user=request.user, resource_code=code).exists():
            raise PermissionDenied("Purchase required.")
        resource = Resource.objects.filter(code=code, is_active=True).first()
        if resource is None:
            raise PermissionDenied("Not found.")
        try:
            path = resolve_under(LIBRARY_ROOT, resource.file_path)
        except UnsafePath:
            raise PermissionDenied("Not found.")
        if not path.is_file():
            raise PermissionDenied("Not found.")
        with open(path, "rb") as fh:
            kind = sniff_document_type(fh.read(16))
        if kind is None:
            raise PermissionDenied("Not found.")
        log_event(action="LIBRARY_DOWNLOAD", object_type="Resource", object_id=code, request=request)
        resp = FileResponse(open(path, "rb"), content_type=kind[0], as_attachment=True, filename=f"{code}{kind[1]}")
        resp["X-Content-Type-Options"] = "nosniff"
        resp["Cache-Control"] = "private, no-store"
        return resp