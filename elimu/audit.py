"""Append-only, hash-chained audit trail for every access to sensitive records (KDPA 2019)."""
from django.db import connection, transaction

from .models import AuditLog

GENESIS_HASH = "0" * 64


def client_ip(request):
    # REMOTE_ADDR only: X-Forwarded-For is client-controlled unless a trusted proxy rewrites it.
    return (getattr(request, "META", None) or {}).get("REMOTE_ADDR") or None


def log_event(*, action, object_type, object_id="", user=None, tenant_id=None, request=None, metadata=None):
    ip = client_ip(request) if request is not None else None
    if user is None and request is not None:
        user = getattr(request, "user", None)
    if user is not None and not getattr(user, "is_authenticated", False):
        user = None
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:  # serialises writers even when the table is still empty
                cur.execute("SELECT pg_advisory_xact_lock(727001)")
            last = AuditLog.objects.order_by("-seq").first()
        else:
            last = AuditLog.objects.select_for_update().order_by("-seq").first()
        entry = AuditLog(
            tenant_id=tenant_id,
            actor=user,
            actor_repr=str(user)[:150] if user else "anonymous",
            action=action,
            object_type=object_type,
            object_id=str(object_id),
            ip_address=ip,
            metadata=metadata or {},
            prev_hash=last.entry_hash if last else GENESIS_HASH,
        )
        entry.entry_hash = entry.compute_hash()
        entry.save()
    return entry


def verify_chain() -> bool:
    prev = GENESIS_HASH
    for row in AuditLog.objects.order_by("seq").iterator():
        if row.prev_hash != prev or row.compute_hash() != row.entry_hash:
            return False
        prev = row.entry_hash
    return True
