"""Turns an M-Pesa payment notice into a fee payment, or leaves it for the bursar when it cannot be sure.
Safe by design: a payment is only recorded when exactly one learner matches and the money fits one term's balance."""
import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from .audit import log_event
from .fee_views import charges_for, paid_for
from .models import FeePayment, LearnerProfile, MpesaFeeReceipt

TRANS_RE = re.compile(r"^[A-Z0-9]{10}$")
TWO = Decimal("0.01")
MAX_SCAN = 5000
S = MpesaFeeReceipt.Status


def current_term(day: dt.date) -> int:
    """Kenyan school year: term 1 January to April, term 2 May to August, term 3 September to December."""
    return 1 if day.month <= 4 else 2 if day.month <= 8 else 3


def _alnum(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def normalize_phone(text) -> str:
    digits = re.sub(r"\D", "", str(text or ""))
    if len(digits) == 10 and digits[0] == "0":
        return "254" + digits[1:]
    if len(digits) == 9 and digits[0] in "17":
        return "254" + digits
    return digits


def find_learner(tenant_id, bill_ref, msisdn):
    """(learner, how) or (None, reason). The account number is trusted first, the payer's phone second."""
    ref = str(bill_ref or "").strip()
    pool = LearnerProfile.objects.filter(tenant_id=tenant_id)
    if ref:
        hits = list(pool.filter(admission_number__iexact=ref)[:2])
        if not hits and _alnum(ref):
            want = _alnum(ref)
            hits = [l for l in pool.only("id", "admission_number")[:MAX_SCAN] if _alnum(l.admission_number) == want][:2]
        if len(hits) == 1:
            return LearnerProfile.objects.get(pk=hits[0].pk), "admission number"
        if len(hits) > 1:
            return None, "The account number matches more than one learner."
    phone = normalize_phone(msisdn)
    if phone:
        hits = [l for l in pool[:MAX_SCAN] if normalize_phone(l.guardian_phone) == phone][:2]
        if len(hits) == 1:
            return hits[0], "guardian phone"
        if len(hits) > 1:
            return None, "This phone number belongs to more than one learner (brothers or sisters). Choose the learner."
    return None, "No learner matches the account number or phone number."


def pick_term(tenant_id, learner, amount, day):
    """The one term whose balance can take this payment: the current term first, then the others. None when none fits."""
    year = day.year
    order = [current_term(day)] + [t for t in (1, 2, 3) if t != current_term(day)]
    for term in order:
        charged = charges_for(tenant_id, [learner], term, year)[learner.id]
        paid = sum((v for v in paid_for(tenant_id, [learner.id], term, year)[learner.id].values()), Decimal("0"))
        if charged > 0 and amount <= charged - paid:
            return term, year
    return None


def parse_time(raw):
    try:
        return timezone.make_aware(dt.datetime.strptime(str(raw), "%Y%m%d%H%M%S"))
    except (ValueError, TypeError):
        return timezone.now()


def _log(action, receipt, request=None, **meta):
    log_event(action=action, object_type="MpesaFeeReceipt", object_id=str(receipt.pk), request=request, tenant_id=receipt.tenant_id,
              metadata={"trans_id": receipt.trans_id, "amount": str(receipt.amount_kes), **meta})


def record_payment(receipt, learner, term, year, by=None):
    """Create the fee payment for a receipt. Raises ValueError with a plain message when it cannot be recorded."""
    if FeePayment.objects.filter(tenant_id=receipt.tenant_id, source=FeePayment.Source.MPESA, reference=receipt.trans_id).exists():
        raise ValueError("This M-Pesa code is already recorded as a fee payment.")
    charged = charges_for(receipt.tenant_id, [learner], term, year)[learner.id]
    paid = sum((v for v in paid_for(receipt.tenant_id, [learner.id], term, year)[learner.id].values()), Decimal("0"))
    if receipt.amount_kes > charged - paid:
        raise ValueError(f"That is more than the outstanding balance of KES {charged - paid:,.2f} for term {term}.")
    pay = FeePayment.objects.create(tenant_id=receipt.tenant_id, learner=learner, term=term, year=year, amount_kes=receipt.amount_kes,
                                    source=FeePayment.Source.MPESA, reference=receipt.trans_id, received_on=timezone.localtime(receipt.paid_at).date(),
                                    recorded_by=by)
    receipt.status, receipt.learner, receipt.fee_payment, receipt.resolved_by = S.MATCHED, learner, pay, by
    receipt.note = ""
    receipt.save(update_fields=["status", "learner", "fee_payment", "resolved_by", "note"])
    return pay


def process_c2b(account, data, request=None):
    """Handle one Daraja payment notice. Idempotent: Safaricom may send the same notice twice."""
    trans_id = str(data.get("TransID", "")).strip().upper()
    if not TRANS_RE.match(trans_id):
        raise ValueError("Bad transaction id.")
    try:
        amount = Decimal(str(data.get("TransAmount"))).quantize(TWO)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Bad amount.")
    if not amount.is_finite() or amount <= 0 or amount >= Decimal("100000000"):
        raise ValueError("Bad amount.")
    existing = MpesaFeeReceipt.objects.filter(tenant_id=account.tenant_id, trans_id=trans_id).first()
    if existing:
        return existing, False
    name = " ".join(str(data.get(k, "")).strip() for k in ("FirstName", "MiddleName", "LastName")).strip()[:80]
    try:
        with transaction.atomic():
            receipt = MpesaFeeReceipt.objects.create(
                tenant_id=account.tenant_id, trans_id=trans_id, amount_kes=amount, msisdn=str(data.get("MSISDN", ""))[:20],
                payer_name=name, bill_ref=str(data.get("BillRefNumber", "")).strip()[:40], paid_at=parse_time(data.get("TransTime")))
    except IntegrityError:
        return MpesaFeeReceipt.objects.get(tenant_id=account.tenant_id, trans_id=trans_id), False

    learner, how = find_learner(account.tenant_id, receipt.bill_ref, receipt.msisdn)
    if learner is None:
        receipt.note = how[:200]; receipt.save(update_fields=["note"])
        _log("FEE_MPESA_UNMATCHED", receipt, request, reason=how)
        return receipt, True
    day = timezone.localtime(receipt.paid_at).date()
    spot = pick_term(account.tenant_id, learner, amount, day)
    if spot is None:
        receipt.learner, receipt.note = learner, "Matched to a learner, but the amount does not fit one term's balance (overpaid, or no fees set)."
        receipt.save(update_fields=["learner", "note"])
        _log("FEE_MPESA_UNMATCHED", receipt, request, reason="amount", learner=learner.admission_number)
        return receipt, True
    try:
        with transaction.atomic():
            pay = record_payment(receipt, learner, spot[0], spot[1])
    except (ValueError, IntegrityError) as e:
        receipt.learner, receipt.note = learner, str(e)[:200]
        receipt.save(update_fields=["learner", "note"])
        _log("FEE_MPESA_UNMATCHED", receipt, request, reason="record", learner=learner.admission_number)
        return receipt, True
    _log("FEE_MPESA_MATCHED", receipt, request, learner=learner.admission_number, how=how, term=spot[0], year=spot[1], payment=pay.pk)
    return receipt, True