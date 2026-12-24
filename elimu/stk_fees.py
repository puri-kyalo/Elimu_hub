"""M-Pesa Express (payment request to a phone) for school fees, using each school's own Daraja app and till or paybill.
A paid request is recorded through the same code as any other M-Pesa fee payment, so a payment can never be counted twice."""
import base64
import re
from datetime import datetime
from decimal import Decimal

import requests
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .audit import log_event
from .models import FeeStkRequest, MpesaFeeReceipt
from .mpesa_fees import S, TRANS_RE, normalize_phone, parse_time, record_payment

TIMEOUT = 15
PHONE_RE = re.compile(r"^254[17]\d{8}$")
EXPIRE_AFTER_SECONDS = 600
MIN_GAP_SECONDS = 90          # one waiting request per learner at a time
MAX_STK_AMOUNT = 250000       # Safaricom's limit for one request
St = FeeStkRequest.Status


def _base():
    return "https://api.safaricom.co.ke" if settings.MPESA_ENV == "production" else "https://sandbox.safaricom.co.ke"


def _token(account):
    r = requests.get(f"{_base()}/oauth/v1/generate?grant_type=client_credentials",
                     auth=(account.stk_consumer_key, account.stk_consumer_secret), timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["access_token"]


def _password(account, ts):
    return base64.b64encode(f"{account.shortcode}{account.stk_passkey}{ts}".encode()).decode()


def clean_phone(raw):
    phone = normalize_phone(raw)
    return phone if PHONE_RE.match(phone) else ""


def push(account, req, learner, callback_url):
    """Ask Safaricom to show the payment prompt. Returns the Daraja reply (CheckoutRequestID ...)."""
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    buy_goods = account.stk_kind == "BUYGOODS"
    body = {
        "BusinessShortCode": account.shortcode, "Password": _password(account, ts), "Timestamp": ts,
        "TransactionType": "CustomerBuyGoodsOnline" if buy_goods else "CustomerPayBillOnline",
        "Amount": int(req.amount_kes), "PartyA": req.msisdn, "PartyB": (account.stk_party_b or account.shortcode) if buy_goods else account.shortcode,
        "PhoneNumber": req.msisdn, "CallBackURL": callback_url,
        "AccountReference": learner.admission_number[-12:], "TransactionDesc": "School fees",
    }
    r = requests.post(f"{_base()}/mpesa/stkpush/v1/processrequest", json=body, headers={"Authorization": f"Bearer {_token(account)}"}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def query(account, checkout_request_id):
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    body = {"BusinessShortCode": account.shortcode, "Password": _password(account, ts), "Timestamp": ts, "CheckoutRequestID": checkout_request_id}
    r = requests.post(f"{_base()}/mpesa/stkpushquery/v1/query", json=body, headers={"Authorization": f"Bearer {_token(account)}"}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def expire_if_old(req):
    if req.status == St.PENDING and (timezone.now() - req.created_at).total_seconds() > EXPIRE_AFTER_SECONDS:
        req.status, req.result_desc = St.EXPIRED, "No answer from the phone."
        req.save(update_fields=["status", "result_desc"])
    return req


def settle(req, account, receipt_no, amount, when, request=None):
    """The money arrived. Record it exactly once, in the term the payer chose, and mark the request paid. Safe to call twice."""
    if req.status == St.PAID:
        return req
    trans_id = str(receipt_no).strip().upper()
    if not TRANS_RE.match(trans_id):
        raise ValueError("Bad receipt number.")
    try:
        with transaction.atomic():
            receipt, created = MpesaFeeReceipt.objects.get_or_create(
                tenant_id=req.tenant_id, trans_id=trans_id,
                defaults={"amount_kes": Decimal(str(amount)).quantize(Decimal("0.01")), "msisdn": req.msisdn, "payer_name": "M-Pesa Express",
                          "bill_ref": req.learner.admission_number[:40], "paid_at": parse_time(when)})
    except IntegrityError:
        receipt = MpesaFeeReceipt.objects.get(tenant_id=req.tenant_id, trans_id=trans_id)
    # a plain payment notice for the same money may have reached us first (and failed to match): we know the learner, so place it now
    if receipt.status == S.UNMATCHED and not receipt.fee_payment_id:
        try:
            with transaction.atomic():
                record_payment(receipt, req.learner, req.term, req.year)
        except (ValueError, IntegrityError) as e:
            receipt.learner, receipt.note = req.learner, str(e)[:200]
            receipt.save(update_fields=["learner", "note"])
        receipt.refresh_from_db()
    req.status, req.receipt, req.fee_payment_id = St.PAID, trans_id[:12], receipt.fee_payment_id
    req.result_desc = "Paid" if receipt.status == S.MATCHED else "Paid: the bursar will place this payment."
    req.save(update_fields=["status", "receipt", "fee_payment", "result_desc"])
    log_event(action="FEE_STK_PAID", object_type="FeeStkRequest", object_id=str(req.pk), request=request, tenant_id=req.tenant_id,
              metadata={"learner": req.learner.admission_number, "amount": str(req.amount_kes), "receipt": req.receipt, "matched": receipt.status == S.MATCHED})
    return req