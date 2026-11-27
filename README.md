# Elimu Hub x Elimu Library Kenya: hardened Django backend + frontend

## Run it (Python 3.11+)

    pip install -r requirements.txt
    export DJANGO_DEBUG=1 DJANGO_SECRET_KEY=dev MPESA_CALLBACK_SECRET=dev   # local only
    python manage.py makemigrations elimu && python manage.py migrate
    python manage.py createsuperuser
    daphne config.asgi:application      # http://localhost:8000 serves the site, the API and /ws/clash/<pin>/

Then create a school, users and memberships in the admin (http://localhost:8000/admin/ in debug mode).

## Tests

    python -m pytest tests                          # pure helpers: runs anywhere (37 tests)
    DJANGO_SETTINGS_MODULE=config.settings_test python manage.py test elimu   # Django tests (need requirements installed)

The Django tests were written but NOT yet run (Django could not be installed where they were written).
Run them first and fix anything they reveal.

## Production checklist: the app REFUSES TO START if a required one is missing

| Setting | Purpose |
|---|---|
| DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS, DJANGO_CSRF_ORIGINS | core |
| FIELD_ENCRYPTION_KEYS | Fernet keys, newest first (phone and NEMIS/UPI are encrypted) |
| REDIS_URL | channel layer + shared WebSocket connection cap |
| MPESA_CALLBACK_SECRET, MPESA_CALLBACK_IPS | callback secret + Safaricom IPs/CIDRs (mandatory) |
| MPESA_SHORTCODE, MPESA_PASSKEY, MPESA_CONSUMER_KEY/SECRET, MPESA_ENV=production | Daraja |
| ADMIN_URL (not "admin"), ADMIN_ALLOWED_IPS | hidden, IP-restricted admin (also needs a TOTP code) |
| TRUSTED_PROXY_IPS | your Nginx address, so real client IPs are used |
| CLAMAV_HOST / CLAMAV_PORT | clamd; uploads are refused if it is down (CLAMAV_REQUIRED=1) |
| CORS_ALLOWED_ORIGINS | only if the frontend is on another origin |
| PUBLIC_BASE_URL | public https URL used in the M-Pesa callback |

Generate an encryption key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

## Deploy files
- `deploy/nginx.conf`: TLS, WebSocket proxying, real-IP headers, no access logs for secret-bearing URLs.
- `deploy/postgres_hardening.sql`: run after `migrate`. Insert-only audit table, immutability trigger, row-level security.
- `scripts/lock.sh`: pins every dependency with hashes and runs `pip-audit`. Re-run regularly.

## Login flow (no long-lived tokens)
1. `GET /api/v1/auth/csrf/` then send the `X-CSRFToken` header on every POST.
2. `POST /api/v1/auth/login/` {username, password, otp}. 5 failures lock the account/IP for 30 minutes.
3. Admissions Officers, Principals and Bursars need a TOTP code. First login returns 202 `otp_enrollment_required`:
   `POST /api/v1/auth/otp/enroll/` (returns an otpauth URL for a QR code), then `POST /api/v1/auth/otp/confirm/` {code}.
4. Sessions expire after 30 minutes idle.
