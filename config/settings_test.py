import os

os.environ.setdefault("DJANGO_DEBUG", "1")
os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret")
os.environ.setdefault("MPESA_CALLBACK_SECRET", "test-callback-secret")

from .settings import *  # noqa: E402,F401,F403

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
AXES_ENABLED = False
REQUIRE_OTP = False              # individual tests switch it on with override_settings
CLAMAV_ENABLED = False
CLAMAV_REQUIRED = False
MPESA_VERIFY_WITH_QUERY = False
DEFAULT_THROTTLE_RATES = None
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": []}  # noqa: F405
SECURE_SSL_REDIRECT = False
ALLOWED_HOSTS = ["testserver", "localhost"]
