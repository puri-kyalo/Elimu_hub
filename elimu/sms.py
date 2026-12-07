"""Guardian SMS alerts. Backends: "simulate" (local testing, nothing leaves your laptop), "africastalking", or "off"."""
import logging
import threading

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import SmsOutbox

log = logging.getLogger("elimu.sms")
MAX_ATTEMPTS = 3


def backend() -> str:
    return getattr(settings, "SMS_BACKEND", "off")


def absent_message(learner, school_name, day) -> str:
    """Short and minimal: the learner's first name only, no ID numbers, bilingual."""
    first = (learner.full_name.split() or ["Your child"])[0][:20]
    school = school_name[:30]
    date = day.strftime("%d %b")
    return (f"Elimu Hub: {first} was marked ABSENT at {school} on {date}. Please contact the school. "
            f"{first} hajafika shule tarehe {date}. Tafadhali wasiliana na shule.")[:320]


def queue_absent_alerts(*, tenant, learners, day):
    """Create one outbox row per absent learner (skipping any already alerted today). Returns the number queued."""
    mode = backend()
    if mode == "off" or day != timezone.localdate():
        return 0  # no alerts for back-dated corrections
    queued = 0
    for learner in learners:
        row, created = SmsOutbox.objects.get_or_create(
            learner=learner, date=day, kind="ABSENT",
            defaults={"tenant": tenant, "msisdn": learner.guardian_phone, "message": absent_message(learner, tenant.name, day),
                      "status": SmsOutbox.Status.SIMULATED if mode == "simulate" else SmsOutbox.Status.PENDING},
        )
        queued += int(created)
    if mode != "simulate" and queued:
        transaction.on_commit(lambda: threading.Thread(target=dispatch_pending, daemon=True).start())
    return queued


def _send_africastalking(msisdn: str, message: str) -> str:
    base = "https://api.sandbox.africastalking.com" if settings.AT_USERNAME == "sandbox" else "https://api.africastalking.com"
    data = {"username": settings.AT_USERNAME, "to": msisdn, "message": message}
    if settings.AT_SENDER_ID:
        data["from"] = settings.AT_SENDER_ID
    r = requests.post(f"{base}/version1/messaging", data=data, timeout=10,
                      headers={"apiKey": settings.AT_API_KEY, "Accept": "application/json"})
    r.raise_for_status()
    rec = (r.json().get("SMSMessageData", {}).get("Recipients") or [{}])[0]
    if rec.get("statusCode") not in (100, 101, 102):
        raise RuntimeError(f"provider status {rec.get('status', 'unknown')}"[:100])
    return str(rec.get("messageId", ""))[:64]


def dispatch_pending(limit: int = 50) -> int:
    """Send waiting messages. Safe to call repeatedly (also from the send_pending_sms command). Returns how many were sent."""
    if backend() != "africastalking":
        return 0
    sent = 0
    ids = list(SmsOutbox.objects.filter(status=SmsOutbox.Status.PENDING, attempts__lt=MAX_ATTEMPTS)
               .order_by("created_at").values_list("pk", flat=True)[:limit])
    for pk in ids:
        with transaction.atomic():
            row = SmsOutbox.objects.select_for_update().filter(pk=pk, status=SmsOutbox.Status.PENDING).first()
            if row is None:
                continue
            row.attempts += 1
            try:
                row.provider_ref = _send_africastalking(row.msisdn, row.message)
                row.status, row.sent_at, row.error = SmsOutbox.Status.SENT, timezone.now(), ""
                sent += 1
            except Exception as exc:  # network, provider or credential problem: keep the reason, never the number or key
                row.error = f"{type(exc).__name__}: {exc}"[:120].replace(row.msisdn, "***")
                if row.attempts >= MAX_ATTEMPTS:
                    row.status = SmsOutbox.Status.FAILED
                log.warning("SMS attempt %s failed for outbox %s: %s", row.attempts, row.pk, type(exc).__name__)
            row.save()
    return sent


MAX_NOTICE_RECIPIENTS = 2000


def queue_notice_sms(*, notice, text, learners):
    """One SMS per guardian phone number for a notice (a parent with three children gets one message, not three).
    Returns the number queued. Test mode records the rows but sends nothing."""
    mode = backend()
    if mode == "off":
        return 0
    seen, queued = set(), 0
    today = timezone.localdate()
    status = SmsOutbox.Status.SIMULATED if mode == "simulate" else SmsOutbox.Status.PENDING
    for learner in learners:
        phone = learner.guardian_phone
        if not phone or phone in seen:
            continue
        seen.add(phone)
        SmsOutbox.objects.create(tenant=notice.tenant, learner=learner, date=today, kind="CIRCULAR", notice=notice,
                                 msisdn=phone, message=text[:320], status=status)
        queued += 1
    if mode != "simulate" and queued:
        transaction.on_commit(lambda: threading.Thread(target=dispatch_pending, daemon=True).start())
    return queued