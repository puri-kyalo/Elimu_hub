"""Production-leaning settings. Every secret comes from the environment; nothing sensitive is hard-coded.
In production (DJANGO_DEBUG unset) the app REFUSES TO START if a security-critical setting is missing."""
import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("DJANGO_DEBUG") == "1"


def env_list(name, default=""):
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


def require(name):
    value = os.environ.get(name, "")
    if not value and not DEBUG:
        raise RuntimeError(f"{name} must be set in production.")
    return value


SECRET_KEY = require("DJANGO_SECRET_KEY") or "dev-only-not-secret"
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_ORIGINS")

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "channels", "corsheaders",
    "django_otp", "django_otp.plugins.otp_totp",
    "axes",
    "elimu",
]
MIDDLEWARE = [
    "elimu.middleware.RealIPMiddleware",              # must be first: fixes REMOTE_ADDR for everything below
    "django.middleware.security.SecurityMiddleware",
    "elimu.middleware.SecurityHeadersMiddleware",
    "elimu.middleware.AdminGateMiddleware",
    "elimu.middleware.TenantContextMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",                 # keep last
]
ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

if os.environ.get("DATABASE_URL_NAME"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql", "NAME": os.environ["DATABASE_URL_NAME"],
        "USER": os.environ.get("DATABASE_USER", ""), "PASSWORD": os.environ.get("DATABASE_PASSWORD", ""),
        "HOST": os.environ.get("DATABASE_HOST", "localhost"), "PORT": os.environ.get("DATABASE_PORT", "5432"),
    }}
else:
    DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3",
    "OPTIONS": {
        "timeout": 30,                          # wait up to 30 seconds for the lock instead of failing
        "transaction_mode": "IMMEDIATE",        # take the write lock at the start, so waiting works
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
    },
}}

TIME_ZONE = "Africa/Nairobi"
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------- authentication
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",            # lockout check runs before the password check
    "django.contrib.auth.backends.ModelBackend",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=30)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_IPWARE_META_PRECEDENCE_ORDER = ("REMOTE_ADDR",)  # RealIPMiddleware already resolved the true client address

REQUIRE_OTP = os.environ.get("REQUIRE_OTP", "1") == "1"
OTP_REQUIRED_ROLES = ["ADMISSIONS_OFFICER", "PRINCIPAL", "BURSAR"]
OTP_TOTP_ISSUER = "Elimu Hub"

# Short-lived sessions only (no long-lived API tokens): 30 minutes idle timeout, gone when the browser closes.
SESSION_COOKIE_AGE = 30 * 60
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# ---------------------------------------------------------------- proxy / network
TRUSTED_PROXY_IPS = env_list("TRUSTED_PROXY_IPS", "127.0.0.1,::1")  # your Nginx / load balancer
ADMIN_URL = os.environ.get("ADMIN_URL") or ("admin/" if DEBUG else "")
ADMIN_ALLOWED_IPS = env_list("ADMIN_ALLOWED_IPS", "127.0.0.1,::1" if DEBUG else "")
if not DEBUG and (not ADMIN_URL or ADMIN_URL.strip("/") == "admin" or not ADMIN_ALLOWED_IPS):
    raise RuntimeError("Production needs a secret ADMIN_URL (not 'admin') and ADMIN_ALLOWED_IPS.")

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")  # only needed if the frontend is on another origin
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = ["content-type", "x-csrftoken", "x-tenant-id"]

# ---------------------------------------------------------------- DRF / channels / cache
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],  # CSRF enforced on writes
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "admissions": "120/min", "protected_files": "30/min", "checkout": "10/min",
        "mpesa_callback": "120/min", "downloads": "30/min", "login": "10/min",
        "catalog": "60/min", "payment_status": "120/min", "attendance": "120/min", "analytics": "60/min"
    },
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
REDIS_URL = os.environ.get("REDIS_URL", "")
if REDIS_URL:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}}}
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    if not DEBUG:
        raise RuntimeError("REDIS_URL must be set in production (shared WebSocket limits and channel layer).")
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
WS_MAX_CONNECTIONS_PER_USER = 3

# ---------------------------------------------------------------- transport / cookies
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
if not DEBUG:
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024

# ---------------------------------------------------------------- sensitive-field encryption (Fernet keys, newest first)
FIELD_ENCRYPTION_KEYS = env_list("FIELD_ENCRYPTION_KEYS")
if not FIELD_ENCRYPTION_KEYS:
    if not DEBUG:
        raise RuntimeError("FIELD_ENCRYPTION_KEYS must be set. Generate: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"")
    FIELD_ENCRYPTION_KEYS = ["ZGV2LW9ubHktbm90LWEtc2VjcmV0LWtleS0zMmJ5dCE="]

# ---------------------------------------------------------------- malware scanning (ClamAV clamd over TCP)
CLAMAV_HOST = os.environ.get("CLAMAV_HOST", "127.0.0.1")
CLAMAV_PORT = int(os.environ.get("CLAMAV_PORT", "3310"))
CLAMAV_TIMEOUT = float(os.environ.get("CLAMAV_TIMEOUT", "15"))
CLAMAV_ENABLED = os.environ.get("CLAMAV_ENABLED", "0" if DEBUG else "1") == "1"
CLAMAV_REQUIRED = os.environ.get("CLAMAV_REQUIRED", "0" if DEBUG else "1") == "1"  # production: no scanner, no upload

# ---------------------------------------------------------------- M-Pesa (Lipa na M-Pesa Buy Goods, Till 323253)
MPESA_ENV = os.environ.get("MPESA_ENV", "sandbox")
MPESA_TILL_NUMBER = "323253"
MPESA_SHORTCODE = os.environ.get("MPESA_SHORTCODE", "")
MPESA_PASSKEY = os.environ.get("MPESA_PASSKEY", "")
MPESA_CONSUMER_KEY = os.environ.get("MPESA_CONSUMER_KEY", "")
MPESA_CONSUMER_SECRET = os.environ.get("MPESA_CONSUMER_SECRET", "")
MPESA_CALLBACK_SECRET = require("MPESA_CALLBACK_SECRET")
MPESA_CALLBACK_IPS = env_list("MPESA_CALLBACK_IPS")  # Safaricom egress IPs / CIDRs
if not DEBUG and not MPESA_CALLBACK_IPS:
    raise RuntimeError("MPESA_CALLBACK_IPS must be set in production (the callback IP allowlist is mandatory).")
MPESA_VERIFY_WITH_QUERY = os.environ.get("MPESA_VERIFY_WITH_QUERY", "1") == "1"
SMS_BACKEND = os.environ.get("SMS_BACKEND", "simulate" if DEBUG else "off")
AT_USERNAME = os.environ.get("AT_USERNAME", "")
AT_API_KEY = os.environ.get("AT_API_KEY", "")
AT_SENDER_ID = os.environ.get("AT_SENDER_ID", "")
if SMS_BACKEND not in {"simulate", "africastalking", "off"}:
    raise RuntimeError("SMS_BACKEND must be simulate, africastalking or off.")
if SMS_BACKEND == "africastalking" and not (AT_USERNAME and AT_API_KEY):
    raise RuntimeError("SMS_BACKEND=africastalking needs AT_USERNAME and AT_API_KEY.")
if SMS_BACKEND == "simulate" and not DEBUG:
    raise RuntimeError("SMS_BACKEND=simulate is for local testing only.")
MPESA_SIMULATE = os.environ.get("MPESA_SIMULATE", "0") == "1"
if MPESA_SIMULATE and not DEBUG:
    raise RuntimeError("MPESA_SIMULATE must never be enabled in production.")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "https://localhost")

# ---------------------------------------------------------------- logging: never write URL secrets to disk
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "filters": {"redact": {"()": "elimu.middleware.RedactSecretsFilter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["redact"]}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
