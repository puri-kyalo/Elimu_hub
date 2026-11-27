"""Local test: submit a real admission through the API, then approve and enrol the learner.
Run while the server is running in another terminal."""
import getpass
import sys

import requests

BASE = "http://127.0.0.1:8000"
s = requests.Session()
PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF"


def csrf():
    return {"X-CSRFToken": s.cookies.get("csrftoken", "")}


def show(label, r):
    print(f"{label}: HTTP {r.status_code}  {r.text[:200]}")
    return r


s.get(f"{BASE}/api/v1/auth/csrf/")
username = input("Username [officer1]: ").strip() or "officer1"
password = getpass.getpass("Password: ")
r = s.post(f"{BASE}/api/v1/auth/login/", json={"username": username, "password": password}, headers=csrf())
if r.status_code == 401 and r.json().get("otp_required"):
    code = input("6-digit code from your authenticator app: ").strip()
    r = s.post(f"{BASE}/api/v1/auth/login/", json={"username": username, "password": password, "otp": code}, headers=csrf())
show("Login", r)
if r.status_code != 200:
    sys.exit("Login failed.")

tenant = input("Test School ID: ").strip()
h = {"X-Tenant-ID": tenant}

form = {
    "applicant_full_name": "Wanjiru Kamau", "date_of_birth": "2021-03-04", "target_grade": "PP1",
    "preferred_stream": "East", "immunization_verified": "true", "kdpa_consent_signed": "true",
    "guardian_name": "Jane Kamau", "guardian_phone": "0712345678",
}
created = show("1. Submit application", s.post(f"{BASE}/api/v1/admissions/", data=form,
               files={"document": ("birth-certificate.pdf", PDF, "application/pdf")}, headers={**h, **csrf()}))
if created.status_code != 201:
    sys.exit("Submit failed, copy the output to Claude.")
app_id = created.json()["id"]

show("2. List (masked)", s.get(f"{BASE}/api/v1/admissions/", headers=h))
show("3. Full record (audited)", s.get(f"{BASE}/api/v1/admissions/{app_id}/", headers=h))
show("4. Verify documents", s.post(f"{BASE}/api/v1/admissions/{app_id}/verify-documents/", headers={**h, **csrf()}))
show("5. Approve and enrol", s.post(f"{BASE}/api/v1/admissions/{app_id}/approve-enroll/", headers={**h, **csrf()}))
show("6. Enrol again (must not duplicate)", s.post(f"{BASE}/api/v1/admissions/{app_id}/approve-enroll/", headers={**h, **csrf()}))
print("\nNow check the admin: Admission applications, Learner profiles and Audit logs.")