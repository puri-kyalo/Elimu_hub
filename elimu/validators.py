import datetime as dt
import hashlib
import re

from django.core.exceptions import ValidationError

from .filescan import has_active_pdf_content

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024

# magic bytes -> (mime, extension)
ALLOWED_MAGIC = {
    b"%PDF-": ("application/pdf", ".pdf"),
    b"\xff\xd8\xff": ("image/jpeg", ".jpg"),
    b"\x89PNG\r\n\x1a\n": ("image/png", ".png"),
}

PRIMARY_TRANSFER_GRADES = {"Grade 2", "Grade 3", "Grade 4", "Grade 5", "Grade 6"}
JSS_GRADES = {"Grade 7", "Grade 8", "Grade 9"}
SSS_GRADES = {"Grade 10", "Grade 11", "Grade 12"}
SENIOR_PATHWAYS = {"STEM", "SOCIAL_SCIENCES", "ARTS_SPORTS"}
KE_PHONE_RE = re.compile(r"^(?:\+254|254|0)([17]\d{8})$")
NEMIS_RE = re.compile(r"^[A-Za-z0-9\-]{4,32}$")


def sniff_document_type(header: bytes):
    for sig, kind in ALLOWED_MAGIC.items():
        if header.startswith(sig):
            return kind
    return None


def inspect_admission_document(uploaded_file, max_bytes=MAX_DOCUMENT_BYTES):
    """Return (sha256_hex, mime, extension). Raises ValidationError for unsafe uploads."""
    limit_mb = max_bytes // (1024 * 1024)
    if uploaded_file.size > max_bytes:
        raise ValidationError(f"Max document size is {limit_mb} MB.")
    if uploaded_file.size == 0:
        raise ValidationError("Empty file rejected.")
    uploaded_file.seek(0)
    header = uploaded_file.read(16)
    uploaded_file.seek(0)
    kind = sniff_document_type(header)
    if kind is None:
        raise ValidationError("Rejected file: invalid PDF/JPEG/PNG magic bytes.")
    digest = hashlib.sha256()
    total = 0
    pdf_body = bytearray()
    for chunk in uploaded_file.chunks():
        total += len(chunk)
        if total > max_bytes:  # never trust the declared size alone
            raise ValidationError(f"Max document size is {limit_mb} MB.")
        digest.update(chunk)
        if kind[0] == "application/pdf":
            pdf_body.extend(chunk)
    uploaded_file.seek(0)
    if pdf_body and has_active_pdf_content(bytes(pdf_body)):
        raise ValidationError("PDF contains active content (JavaScript/launch/embedded files) and was rejected.")
    return digest.hexdigest(), kind[0], kind[1]


def validate_admission_document_bytes(uploaded_file):
    """5 MB cap + PDF/JPEG/PNG magic-byte check. Returns the SHA-256 hex digest."""
    return inspect_admission_document(uploaded_file)[0]


def normalise_ke_phone(value: str) -> str:
    m = KE_PHONE_RE.match((value or "").replace(" ", "").replace("-", ""))
    if not m:
        raise ValidationError("Enter a valid Kenyan mobile number (e.g. 0712345678 or +254712345678).")
    return "+254" + m.group(1)


def validate_date_of_birth(value: dt.date):
    today = dt.date.today()
    if value >= today:
        raise ValidationError("Date of birth must be in the past.")
    age = (today - value).days / 365.25
    if age < 2 or age > 25:
        raise ValidationError("Date of birth is outside the plausible learner age range (2-25).")


INDEX_RE = re.compile(r"^[A-Za-z0-9\-/]{4,32}$")
BIRTH_CERT_RE = re.compile(r"^[A-Za-z0-9\-/]{4,32}$")
PRIMARY_GRADES = {"Grade 1"} | PRIMARY_TRANSFER_GRADES
RESIDENCES = {"BOARDING", "DAY"}


def _need(cond, message):
    if not cond:
        raise ValidationError(message)


def validate_grade_guided_admission(data: dict):
    """Server-side admission criteria for every grade, PP1 to Grade 12. The browser form is only a convenience."""
    grade = data.get("target_grade")
    valid = {"PP1", "PP2"} | PRIMARY_GRADES | JSS_GRADES | SSS_GRADES
    _need(grade in valid, "Unknown target grade. Allowed: PP1 to Grade 12.")
    _need(data.get("kdpa_consent_signed") is True, "Signed KDPA (2019) guardian consent is mandatory.")
    nemis = data.get("nemis_upi") or ""
    _need(not nemis or NEMIS_RE.match(nemis), "NEMIS/UPI format is invalid.")

    if grade in {"PP1", "PP2"}:
        cert = data.get("birth_certificate_no") or ""
        _need(cert and BIRTH_CERT_RE.match(cert), f"{grade} requires a valid birth certificate entry number.")
        _need(data.get("immunization_verified"), f"{grade} requires MCH immunization & health verification.")
    elif grade in PRIMARY_GRADES:
        _need((data.get("previous_school") or "").strip(), f"{grade} requires the previous school name.")
        _need(data.get("transfer_letter_verified"), f"{grade} requires previous school transfer clearance.")
    elif grade in JSS_GRADES:
        idx = data.get("kpsea_assessment_index") or ""
        _need(idx and INDEX_RE.match(idx), f"{grade} requires a valid KNEC KPSEA index number.")
        score = data.get("kpsea_score")
        _need(score is not None and 1 <= int(score) <= 500, f"{grade} requires a KPSEA score between 1 and 500.")
        _need(nemis, f"{grade} requires the NEMIS/UPI transfer number.")
    else:  # SSS_GRADES
        idx = data.get("kjsea_assessment_index") or ""
        _need(idx and INDEX_RE.match(idx), f"{grade} requires a valid KJSEA index number.")
        score = data.get("kjsea_score")
        _need(score is not None and 1 <= int(score) <= 500, f"{grade} requires a KJSEA score between 1 and 500.")
        _need(data.get("senior_pathway") in SENIOR_PATHWAYS, f"{grade} requires a Senior CBC Pathway.")
        _need(data.get("residence") in RESIDENCES, f"{grade} requires boarding or day scholar selection.")