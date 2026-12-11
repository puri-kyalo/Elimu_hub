"""Session login with lockout (django-axes) and TOTP two-factor for privileged roles. No long-lived tokens."""
from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from django_otp import devices_for_user, login as otp_login, match_token
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import log_event
from .models import PasswordFlag, TenantMembership


def needs_two_factor(user) -> bool:
    if not settings.REQUIRE_OTP:
        return False
    if any(True for _ in devices_for_user(user, confirmed=True)):
        return True
    return TenantMembership.objects.filter(
        user=user, is_active=True, role__in=settings.OTP_REQUIRED_ROLES
    ).exists()


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """GET sets the csrftoken cookie; the frontend echoes it in the X-CSRFToken header on every write."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"detail": "ok"})


class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "login"

    def post(self, request):
        username = str(request.data.get("username", ""))[:150]
        password = str(request.data.get("password", ""))[:256]
        otp = str(request.data.get("otp", "")).strip()[:8]
        try:
            user = authenticate(request._request, username=username, password=password)  # django-axes counts failures here
        except DjangoPermissionDenied:  # raised by axes when the account/IP is locked out
            log_event(action="LOGIN_LOCKED_OUT", object_type="User", request=request, metadata={"username": username[:60]})
            return Response({"detail": "Too many failed attempts. Try again later."}, status=429)
        if user is None or not user.is_active:
            log_event(action="LOGIN_FAILED", object_type="User", request=request, metadata={"username": username[:60]})
            return Response({"detail": "Invalid credentials."}, status=401)  # same answer whether the user exists or not

        if needs_two_factor(user):
            devices = list(devices_for_user(user, confirmed=True))
            if not devices:
                login(request._request, user)  # session exists but is NOT otp-verified: only /auth/otp/* is usable
                log_event(action="LOGIN_OTP_ENROLLMENT_REQUIRED", object_type="User", user=user, request=request)
                return Response({"otp_enrollment_required": True}, status=202)
            if not otp:
                return Response({"otp_required": True}, status=401)
            device = match_token(user, otp)  # django-otp throttles repeated wrong codes per device
            if device is None:
                log_event(action="LOGIN_OTP_FAILED", object_type="User", user=user, request=request)
                return Response({"detail": "Invalid credentials."}, status=401)
            login(request._request, user)
            otp_login(request._request, device)
        else:
            login(request._request, user)
        log_event(action="LOGIN_OK", object_type="User", user=user, request=request)
        return Response({"detail": "ok"})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        log_event(action="LOGOUT", object_type="User", request=request)
        logout(request._request)
        return Response({"detail": "ok"})


class OtpEnrollView(APIView):
    """POST: start enrolment (returns the otpauth:// URL to show as a QR code). Possible only while you have no confirmed device,
    or when this session is already OTP-verified, so a stolen password alone cannot add an attacker's authenticator."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "login"

    def post(self, request):
        has_confirmed = any(True for _ in devices_for_user(request.user, confirmed=True))
        if has_confirmed and not request.user.is_verified():
            return Response({"detail": "Verify with your existing authenticator first."}, status=403)
        TOTPDevice.objects.filter(user=request.user, confirmed=False).delete()
        device = TOTPDevice.objects.create(user=request.user, name="primary", confirmed=False)
        return Response({"config_url": device.config_url})


class OtpConfirmView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "login"

    def post(self, request):
        device = TOTPDevice.objects.filter(user=request.user, confirmed=False).first()
        code = str(request.data.get("code", "")).strip()[:8]
        if device is None or not device.verify_token(code):
            return Response({"detail": "Invalid code."}, status=400)
        device.confirmed = True
        device.save(update_fields=["confirmed"])
        otp_login(request._request, device)
        log_event(action="OTP_ENROLLED", object_type="User", request=request)
        return Response({"detail": "Two-factor login enabled."})


class MeView(APIView):
    """Who am I? Lets the website show the right school and role after login. Contains no secrets."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        memberships = TenantMembership.objects.filter(user=request.user, is_active=True, user__is_superuser=False, user__is_staff=False).select_related("tenant")
        verified = getattr(request.user, "is_verified", None)
        return Response({
            "username": request.user.get_username(),
            "otp_verified": bool(verified and verified()),
            "must_change_password": PasswordFlag.objects.filter(user=request.user, must_change=True).exists(),
            "platform_admin": bool(request.user.is_superuser or request.user.is_staff),
            "memberships": [
                {
                    "tenant_id": str(m.tenant_id), "tenant_name": m.tenant.name, "role": m.role,
                    "subscription_active": m.tenant.subscription_active,
                    "paid_until": m.tenant.paid_until.isoformat() if m.tenant.paid_until else None,
                    "monthly_fee_kes": str(m.tenant.subscription_fee_kes),
                }
                for m in memberships
            ],
        })


class PasswordChangeView(APIView):
    """Replace your own password. Needs the current one, so a phone left signed in cannot be used to lock the owner out."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "login"

    def post(self, request):
        current = str(request.data.get("current_password", ""))[:256]
        new = str(request.data.get("new_password", ""))[:256]
        if not request.user.check_password(current):
            log_event(action="PASSWORD_CHANGE_FAILED", object_type="User", request=request)
            return Response({"detail": "Your current password is not right."}, status=400)
        if new == current:
            return Response({"detail": "Choose a password different from the current one."}, status=400)
        try:
            validate_password(new, request.user)
        except DjangoValidationError as e:
            return Response({"detail": " ".join(e.messages)}, status=400)
        request.user.set_password(new)
        request.user.save(update_fields=["password"])
        PasswordFlag.objects.filter(user=request.user).update(must_change=False)
        update_session_auth_hash(request._request, request.user)  # this device stays signed in; other sessions end
        log_event(action="PASSWORD_CHANGED", object_type="User", request=request)
        return Response({"detail": "Password changed."})