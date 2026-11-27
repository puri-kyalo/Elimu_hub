"""Local test: log in as officer1, set up 2FA, then call the admissions API.
Run while the server is running in another terminal."""
import getpass
import re
import sys

import requests

BASE = "http://127.0.0.1:8000"
s = requests.Session()


def csrf():
    return {"X-CSRFToken": s.cookies.get("csrftoken", "")}


def show(label, r):
    print(f"{label}: HTTP {r.status_code}  {r.text[:160]}")
    return r


s.get(f"{BASE}/api/v1/auth/csrf/")
username = input("Username [officer1]: ").strip() or "officer1"
password = getpass.getpass("Password: ")

r = show("1. Login", s.post(f"{BASE}/api/v1/auth/login/", json={"username": username, "password": password}, headers=csrf()))

if r.status_code == 202:  # first login: this officer must set up two-factor
    e = show("2. Start 2FA setup", s.post(f"{BASE}/api/v1/auth/otp/enroll/", headers=csrf()))
    m = re.search(r"secret=([A-Z2-7]+)", e.json().get("config_url", ""))
    if not m:
        sys.exit("Could not read the setup key.")
    print("\nAdd this to your authenticator app (Enter a setup key, time-based):")
    print("   ", m.group(1), "\n")
    code = input("Type the 6-digit code now showing in the app: ").strip()
    show("3. Confirm 2FA", s.post(f"{BASE}/api/v1/auth/otp/confirm/", json={"code": code}, headers=csrf()))
elif r.status_code == 401 and r.json().get("otp_required"):  # 2FA already set up: log in again with a code
    code = input("Type the 6-digit code from your app: ").strip()
    r = show("2. Login with code", s.post(f"{BASE}/api/v1/auth/login/", json={"username": username, "password": password, "otp": code}, headers=csrf()))
    if r.status_code != 200:
        sys.exit("Login failed.")
elif r.status_code != 200:
    sys.exit("Login failed.")

tenant = input("\nPaste the Test School ID: ").strip()
print("\n--- Security checks ---")
a = show("A. No school header (expect 403)", s.get(f"{BASE}/api/v1/admissions/"))
b = show("B. Correct school     (expect 200)", s.get(f"{BASE}/api/v1/admissions/", headers={"X-Tenant-ID": tenant}))
c = show("C. Made-up school ID  (expect 403)", s.get(f"{BASE}/api/v1/admissions/", headers={"X-Tenant-ID": "00000000-0000-0000-0000-000000000000"}))
print("\nRESULT:", "ALL GOOD" if (a.status_code, b.status_code, c.status_code) == (403, 200, 403) else "SOMETHING IS WRONG, copy this output to me")