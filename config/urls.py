from django.conf import settings
from django.contrib import admin
from django.http import FileResponse
from django.urls import include, path
from django_otp.admin import OTPAdminSite

admin.site.__class__ = OTPAdminSite  # the Django admin also requires a TOTP code


def index(request):
    return FileResponse(open(settings.BASE_DIR / "frontend" / "index.html", "rb"), content_type="text/html; charset=utf-8")


urlpatterns = [
    path("", index),
    path(f"{settings.ADMIN_URL.strip('/')}/", admin.site.urls),  # secret path + IP allowlist (AdminGateMiddleware)
    path("", include("elimu.urls")),
]
