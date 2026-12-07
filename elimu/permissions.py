import uuid

from django.conf import settings
from rest_framework.permissions import BasePermission

from .models import PasswordFlag, TenantMembership
from .tenancy import set_current_tenant


def otp_ok(request) -> bool:
    """Privileged routes need a session that completed the TOTP step (django-otp marks it verified)."""
    if not settings.REQUIRE_OTP:
        return True
    verified = getattr(request.user, "is_verified", None)
    return bool(verified and verified())


class IsOtpVerified(BasePermission):
    message = "Two-factor verification required."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and otp_ok(request))


def resolve_membership(request):
    """Return the caller's ACTIVE membership for the exact tenant named in X-Tenant-ID, else None.

    The header is only a *claim*: it is parsed as a UUID and then proven against TenantMembership.
    """
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return None
    try:
        tenant_id = uuid.UUID(str(request.headers.get("X-Tenant-ID", "")))
    except (ValueError, AttributeError):
        return None
    if PasswordFlag.objects.filter(user=user, must_change=True).exists():
        request.password_change_required = True  # a temporary password must be replaced before anything else works
        return None
    membership = (
        TenantMembership.objects.select_related("tenant")
        .filter(user=user, tenant_id=tenant_id, is_active=True, user__is_superuser=False, user__is_staff=False)  # platform administrators never act inside a school
        .first()
    )
    if membership is not None and not membership.tenant.subscription_active:
        request.subscription_expired = True  # lets the permission class say WHY the request was refused
        return None
    return membership


class IsAdmissionsOfficerOrPrincipal(BasePermission):
    """Locks /api/v1/admissions/* to ADMISSIONS_OFFICER and PRINCIPAL of the caller's active tenant (403 otherwise)."""

    message = "Admissions access is restricted to Admissions Officers and Principals of this school."
    ALLOWED_ROLES = {
        TenantMembership.Role.ADMISSIONS_OFFICER,
        TenantMembership.Role.PRINCIPAL,
    }

    def has_permission(self, request, view):
        membership = resolve_membership(request)
        if getattr(request, "subscription_expired", False):
            self.message = "This school's monthly subscription has ended. Renew it to regain access."
        if membership is None or membership.role not in self.ALLOWED_ROLES or not otp_ok(request):
            from .audit import log_event  # local import avoids a circular import at app load

            if getattr(request.user, "is_authenticated", False):
                log_event(
                    action="ACCESS_DENIED", object_type="admissions", request=request,
                    metadata={"path": request.path, "role": getattr(membership, "role", None)},
                )
            return False
        request.active_membership = membership
        set_current_tenant(membership.tenant_id)  # Postgres RLS: second wall behind the checks above
        return True

    def has_object_permission(self, request, view, obj):
        membership = getattr(request, "active_membership", None)
        return membership is not None and getattr(obj, "tenant_id", None) == membership.tenant_id