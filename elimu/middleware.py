import logging
import re

from django.conf import settings
from django.http import Http404

from .netutils import ip_in, parse_networks, real_ip
from .tenancy import clear_current_tenant


class RealIPMiddleware:
    """First middleware. Rewrites REMOTE_ADDR to the true client IP, believing X-Forwarded-For only from trusted proxies.

    Everything downstream (audit log, DRF throttling, django-axes, the M-Pesa IP allowlist) then sees the real address.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.trusted = parse_networks(settings.TRUSTED_PROXY_IPS)

    def __call__(self, request):
        request.META["PROXY_ADDR"] = request.META.get("REMOTE_ADDR")
        request.META["REMOTE_ADDR"] = real_ip(
            request.META.get("REMOTE_ADDR"), request.META.get("HTTP_X_FORWARDED_FOR"), self.trusted
        )
        return self.get_response(request)


class SecurityHeadersMiddleware:
    CSP = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://cdn.jsdelivr.net https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; connect-src 'self' wss: ; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Content-Security-Policy", self.CSP)
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        response.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        return response


class AdminGateMiddleware:
    """The admin lives at a secret path AND is reachable only from allow-listed IPs; everyone else gets a plain 404."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.prefix = f"/{settings.ADMIN_URL.strip('/')}/"
        self.nets = parse_networks(settings.ADMIN_ALLOWED_IPS)

    def __call__(self, request):
        if request.path.startswith(self.prefix) and not ip_in(request.META.get("REMOTE_ADDR"), self.nets):
            raise Http404
        return self.get_response(request)


class TenantContextMiddleware:
    """Guarantees the Postgres row-level-security tenant variable never leaks to the next request on a pooled connection."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            return self.get_response(request)
        finally:
            clear_current_tenant()


class RedactSecretsFilter(logging.Filter):
    """Keeps the M-Pesa callback secret and signed tokens out of log files (they sit in URL paths)."""

    PATTERNS = [
        (re.compile(r"(/store/mpesa/callback/)[^/\s\"']+"), r"\1[REDACTED]"),
        (re.compile(r"(/fees/mpesa/confirm/)[^/\s\"']+"), r"\1[REDACTED]"),
        (re.compile(r"(/protected-files/)[^/\s\"']+"), r"\1[REDACTED]"),
        (re.compile(r"(/store/download/)[^/\s\"']+"), r"\1[REDACTED]"),
    ]

    def filter(self, record):
        msg = record.getMessage()
        for pat, repl in self.PATTERNS:
            msg = pat.sub(repl, msg)
        record.msg, record.args = msg, ()
        return True