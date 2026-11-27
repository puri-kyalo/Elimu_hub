"""Minimal Safaricom Daraja client for Lipa na M-Pesa Buy Goods (Till 323253)."""
import base64
from datetime import datetime

import requests
from django.conf import settings

TIMEOUT = 15


def _base():
    return "https://api.safaricom.co.ke" if settings.MPESA_ENV == "production" else "https://sandbox.safaricom.co.ke"


def _token() -> str:
    r = requests.get(
        f"{_base()}/oauth/v1/generate?grant_type=client_credentials",
        auth=(settings.MPESA_CONSUMER_KEY, settings.MPESA_CONSUMER_SECRET), timeout=TIMEOUT,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _password(ts: str) -> str:
    return base64.b64encode(f"{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{ts}".encode()).decode()


def stk_push(*, msisdn: str, amount: int, reference: str, description: str, callback_url: str) -> dict:
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    body = {
        "BusinessShortCode": settings.MPESA_SHORTCODE,          # head-office / store number
        "Password": _password(ts),
        "Timestamp": ts,
        "TransactionType": "CustomerBuyGoodsOnline",
        "Amount": amount,
        "PartyA": msisdn.lstrip("+"),
        "PartyB": settings.MPESA_TILL_NUMBER,                   # Till 323253
        "PhoneNumber": msisdn.lstrip("+"),
        "CallBackURL": callback_url,
        "AccountReference": reference[:12],
        "TransactionDesc": description[:13],
    }
    r = requests.post(f"{_base()}/mpesa/stkpush/v1/processrequest", json=body,
                      headers={"Authorization": f"Bearer {_token()}"}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def stk_query(checkout_request_id: str) -> dict:
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    body = {"BusinessShortCode": settings.MPESA_SHORTCODE, "Password": _password(ts),
            "Timestamp": ts, "CheckoutRequestID": checkout_request_id}
    r = requests.post(f"{_base()}/mpesa/stkpushquery/v1/query", json=body,
                      headers={"Authorization": f"Bearer {_token()}"}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()
