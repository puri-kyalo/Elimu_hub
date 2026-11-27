"""Server-side M-Pesa reconciliation. The only code path that creates ResourceEntitlement rows."""
import re
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from .audit import log_event
from .models import PaymentIntent, Resource, ResourceEntitlement

RECEIPT_RE = re.compile(r"^[A-Z0-9]{10}$")


def reconcile(*, checkout_request_id, result_code, amount, receipt, request=None) -> str:
    """Idempotent. Returns one of: PAID, ALREADY_PAID, FAILED, AMOUNT_MISMATCH, DUPLICATE_RECEIPT, UNKNOWN, BAD_RECEIPT."""
    with transaction.atomic():
        intent = PaymentIntent.objects.select_for_update().filter(checkout_request_id=checkout_request_id).first()
        if intent is None:
            log_event(action="MPESA_UNKNOWN_CHECKOUT", object_type="PaymentIntent", request=request,
                      metadata={"checkout_request_id": str(checkout_request_id)[:64]})
            return "UNKNOWN"
        if intent.status == PaymentIntent.Status.PAID:
            return "ALREADY_PAID"  # replayed callback: no second grant

        if int(result_code) != 0:
            intent.status = PaymentIntent.Status.FAILED
            intent.save(update_fields=["status"])
            return "FAILED"

        if not RECEIPT_RE.match(str(receipt or "")):
            return "BAD_RECEIPT"
        try:
            paid = Decimal(str(amount))
        except InvalidOperation:
            paid = Decimal("-1")
        if paid != intent.amount_kes:
            intent.status = PaymentIntent.Status.AMOUNT_MISMATCH
            intent.save(update_fields=["status"])
            log_event(action="MPESA_AMOUNT_MISMATCH", object_type="PaymentIntent", object_id=intent.pk,
                      request=request, metadata={"expected": str(intent.amount_kes), "paid": str(paid)})
            return "AMOUNT_MISMATCH"
        if PaymentIntent.objects.filter(mpesa_receipt=receipt).exclude(pk=intent.pk).exists():
            intent.status = PaymentIntent.Status.DUPLICATE_RECEIPT
            intent.save(update_fields=["status"])
            log_event(action="MPESA_DUPLICATE_RECEIPT", object_type="PaymentIntent", object_id=intent.pk, request=request)
            return "DUPLICATE_RECEIPT"

        intent.status = PaymentIntent.Status.PAID
        intent.mpesa_receipt = receipt
        intent.paid_at = timezone.now()
        intent.save(update_fields=["status", "mpesa_receipt", "paid_at"])
        for code in Resource.objects.filter(code__in=intent.resource_codes).values_list("code", flat=True):
            ResourceEntitlement.objects.get_or_create(
                user=intent.user, resource_code=code,
                defaults={"mpesa_receipt": receipt, "till_number": intent.till_number, "payment": intent},
            )
            log_event(action="ENTITLEMENT_UNLOCKED", object_type="ResourceEntitlement", object_id=code,
                      user=intent.user, request=request, metadata={"receipt": receipt})
        return "PAID"
