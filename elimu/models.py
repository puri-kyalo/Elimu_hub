import datetime as dt
import hashlib
import json
import secrets
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.utils import timezone

from .fields import EncryptedCharField
from .validators import validate_grade_guided_admission


class GradeLevel(models.TextChoices):
    PP1 = "PP1", "Pre-Primary 1"
    PP2 = "PP2", "Pre-Primary 2"
    G1 = "Grade 1", "Grade 1"
    G2 = "Grade 2", "Grade 2"
    G3 = "Grade 3", "Grade 3"
    G4 = "Grade 4", "Grade 4"
    G5 = "Grade 5", "Grade 5"
    G6 = "Grade 6", "Grade 6"
    G7 = "Grade 7", "Grade 7 (JSS)"
    G8 = "Grade 8", "Grade 8 (JSS)"
    G9 = "Grade 9", "Grade 9 (JSS)"
    G10 = "Grade 10", "Grade 10 (SSS)"
    G11 = "Grade 11", "Grade 11 (SSS)"
    G12 = "Grade 12", "Grade 12 (SSS)"


class SchoolTenant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=180)
    knec_code = models.CharField(max_length=20, unique=True)
    mpesa_till = models.CharField(max_length=16, default="323253")
    next_admission_seq = models.PositiveIntegerField(default=415)
    admission_fee_kes = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("18500.00"))
    subscription_fee_kes = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("4000.00"))
    paid_until = models.DateTimeField(null=True, blank=True)  # access ends at this moment; null = never paid

    SUBSCRIPTION_DAYS = 30

    def __str__(self):
        return self.name

    @property
    def subscription_active(self) -> bool:
        return self.paid_until is not None and self.paid_until > timezone.now()


class SubscriptionPayment(models.Model):
    """One row per monthly payment. Saving a row extends the school's access by 30 days (stacking if paid early).
    Rows cannot be edited or deleted afterwards, so the payment history stays trustworthy."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.PROTECT, related_name="subscription_payments")
    amount_kes = models.DecimalField(max_digits=10, decimal_places=2)
    mpesa_receipt = models.CharField(max_length=20, unique=True)  # the M-Pesa code, e.g. SLK4X9Q2AB: blocks double-recording
    period_start = models.DateTimeField(editable=False)
    period_end = models.DateTimeField(editable=False)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise PermissionDenied("Subscription payments cannot be edited.")
        self.mpesa_receipt = (self.mpesa_receipt or "").strip().upper()
        with transaction.atomic():
            tenant = SchoolTenant.objects.select_for_update().get(pk=self.tenant_id)
            if self.amount_kes < tenant.subscription_fee_kes:
                raise ValidationError(f"The monthly subscription is KES {tenant.subscription_fee_kes}. Amount is too low.")
            now = timezone.now()
            start = tenant.paid_until if tenant.paid_until and tenant.paid_until > now else now
            self.period_start = start
            self.period_end = start + dt.timedelta(days=SchoolTenant.SUBSCRIPTION_DAYS)
            super().save(*args, **kwargs)
            tenant.paid_until = self.period_end
            tenant.save(update_fields=["paid_until"])

    def delete(self, *args, **kwargs):
        raise PermissionDenied("Subscription payments cannot be deleted.")


class TenantMembership(models.Model):
    class Role(models.TextChoices):
        ADMISSIONS_OFFICER = "ADMISSIONS_OFFICER", "Admissions Officer"
        PRINCIPAL = "PRINCIPAL", "Principal"
        HOD = "HOD", "Head of Department"
        TEACHER = "TEACHER", "Teacher"
        BURSAR = "BURSAR", "School Bursar"
        PARENT = "PARENT", "Parent / Guardian"
        LEARNER = "LEARNER", "Learner"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    role = models.CharField(max_length=32, choices=Role.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ("user", "tenant")

    ADMIN_MESSAGE = ("Platform administrator accounts cannot belong to a school. Use a separate, ordinary account for school work.")

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.user_id and (self.user.is_superuser or self.user.is_staff):
            raise ValidationError(self.ADMIN_MESSAGE)

    def save(self, *args, **kwargs):
        if self._state.adding:   # only new memberships are checked, so old rows can still be switched off
            self.clean()
        super().save(*args, **kwargs)


class LearnerProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    admission_number = models.CharField(max_length=32)
    full_name = models.CharField(max_length=160)
    date_of_birth = models.DateField()
    gender = models.CharField(max_length=1, choices=[("F", "Female"), ("M", "Male")], blank=True, default="")
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    stream = models.CharField(max_length=32, default="East")
    nemis_upi = EncryptedCharField(blank=True, default="")
    cbc_pathway = models.CharField(max_length=64, blank=True, default="")
    guardian_name = models.CharField(max_length=160)
    guardian_phone = EncryptedCharField()
    kdpa_consent_signed = models.BooleanField(default=False)
    fee_balance_kes = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        unique_together = ("tenant", "admission_number")
        constraints = [
            models.CheckConstraint(condition=models.Q(kdpa_consent_signed=True), name="learner_requires_kdpa_consent"),
        ]

    def save(self, *args, **kwargs):
        if not self.kdpa_consent_signed:
            raise ValidationError("Cannot store a learner record without signed KDPA (2019) consent.")
        super().save(*args, **kwargs)


class AdmissionApplication(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        DOCUMENT_VERIFIED = "DOCUMENT_VERIFIED", "Documents Verified"
        INTERVIEW_OR_PLACEMENT_REVIEW = "INTERVIEW_OR_PLACEMENT_REVIEW", "Interview / Placement Review"
        APPROVED_ENROLLED = "APPROVED_ENROLLED", "Approved & Enrolled"
        REJECTED = "REJECTED", "Rejected"

    ENROLLABLE = {Status.DOCUMENT_VERIFIED, Status.INTERVIEW_OR_PLACEMENT_REVIEW}

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    applicant_full_name = models.CharField(max_length=160)
    date_of_birth = models.DateField()
    target_grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    preferred_stream = models.CharField(max_length=32, default="East")
    immunization_verified = models.BooleanField(default=False)
    transfer_letter_verified = models.BooleanField(default=False)
    gender = models.CharField(max_length=1, choices=[("F", "Female"), ("M", "Male")], blank=True, default="")
    nemis_upi = EncryptedCharField(blank=True, default="")
    kpsea_assessment_index = models.CharField(max_length=32, blank=True, default="")
    kjsea_assessment_index = models.CharField(max_length=32, blank=True, default="")
    senior_pathway = models.CharField(max_length=48, blank=True, default="")
    birth_certificate_no = EncryptedCharField(blank=True, default="")
    previous_school = models.CharField(max_length=120, blank=True, default="")
    kpsea_score = models.PositiveSmallIntegerField(null=True, blank=True)
    kjsea_score = models.PositiveSmallIntegerField(null=True, blank=True)
    residence = models.CharField(max_length=12, blank=True, default="")  # BOARDING or DAY (senior school)
    guardian_name = models.CharField(max_length=160)
    guardian_phone = EncryptedCharField()
    kdpa_consent_signed = models.BooleanField(default=False)
    protected_document_path = models.CharField(max_length=255)  # relative to PROTECTED_ROOT, never sent to clients
    document_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=36, choices=Status.choices, default=Status.SUBMITTED)
    enrolled_learner = models.OneToOneField(LearnerProfile, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "status"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(kdpa_consent_signed=True), name="application_requires_kdpa_consent"),
        ]

    def save(self, *args, **kwargs):
        if not self.kdpa_consent_signed:
            raise ValidationError("Cannot store an applicant record without signed KDPA (2019) consent.")
        super().save(*args, **kwargs)

    def validation_payload(self) -> dict:
        return {
            "target_grade": self.target_grade,
            "kdpa_consent_signed": self.kdpa_consent_signed,
            "immunization_verified": self.immunization_verified,
            "transfer_letter_verified": self.transfer_letter_verified,
            "nemis_upi": self.nemis_upi,
            "kpsea_assessment_index": self.kpsea_assessment_index,
            "kjsea_assessment_index": self.kjsea_assessment_index,
            "senior_pathway": self.senior_pathway,
            "birth_certificate_no": self.birth_certificate_no,
            "previous_school": self.previous_school,
            "kpsea_score": self.kpsea_score,
            "kjsea_score": self.kjsea_score,
            "residence": self.residence,
        }

    @transaction.atomic
    def approve_and_enroll(self, officer_user):
        """Idempotent, race-safe enrolment. Locks the application row and the tenant counter row."""
        app = AdmissionApplication.objects.select_for_update().get(pk=self.pk)
        if app.status == self.Status.APPROVED_ENROLLED and app.enrolled_learner_id:
            return app.enrolled_learner
        if app.status not in self.ENROLLABLE:
            raise ValidationError("Application must be document-verified before enrolment.")
        validate_grade_guided_admission(app.validation_payload())  # re-check KDPA + grade rules at enrol time

        tenant = SchoolTenant.objects.select_for_update().get(pk=app.tenant_id)
        seq = tenant.next_admission_seq
        adm_no = f"ADM-{timezone.now().year}-{seq:04d}"
        tenant.next_admission_seq = seq + 1
        tenant.save(update_fields=["next_admission_seq"])
        learner = LearnerProfile.objects.create(
            tenant=tenant,
            admission_number=adm_no,
            full_name=app.applicant_full_name,
            date_of_birth=app.date_of_birth,
            gender=app.gender,
            grade=app.target_grade,
            stream=app.preferred_stream,
            nemis_upi=app.nemis_upi or f"UPI-QUEUED-{seq}",
            cbc_pathway=app.senior_pathway,
            guardian_name=app.guardian_name,
            guardian_phone=app.guardian_phone,
            kdpa_consent_signed=app.kdpa_consent_signed,
            fee_balance_kes=tenant.admission_fee_kes,
        )
        app.status = self.Status.APPROVED_ENROLLED
        app.enrolled_learner = learner
        app.save(update_fields=["status", "enrolled_learner"])
        self.status, self.enrolled_learner = app.status, learner
        return learner


# ---------------------------------------------------------------- e-Records: daily roll-call
class ClassAssignment(models.Model):
    """Which teacher takes the roll for which class. HODs and the Principal can take any class in their school."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    stream = models.CharField(max_length=32, default="East")

    class Meta:
        unique_together = ("tenant", "user", "grade", "stream")

    def __str__(self):
        return f"{self.user} - {self.grade} {self.stream}"


class AttendanceRecord(models.Model):
    """One row per learner per day. Re-submitting a roll edits the row in place; every change is audit-logged."""

    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        ABSENT = "ABSENT", "Absent"
        LATE = "LATE", "Late"
        EXCUSED = "EXCUSED", "Excused"

    class Reason(models.TextChoices):
        SICK = "SICK", "Sick"
        FEES = "FEES", "Fees"
        FAMILY = "FAMILY", "Family matter"
        TRANSPORT = "TRANSPORT", "Transport"
        UNKNOWN = "UNKNOWN", "Not known"

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="attendance")
    date = models.DateField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PRESENT)
    reason = models.CharField(max_length=12, choices=Reason.choices, blank=True, default="")
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("learner", "date")
        indexes = [models.Index(fields=["tenant", "date"])]


class SmsOutbox(models.Model):
    """Every SMS the system sends or would send. One ABSENT alert per learner per day, never duplicated."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Waiting to send"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"
        SIMULATED = "SIMULATED", "Test mode (not sent)"

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    learner = models.ForeignKey(LearnerProfile, null=True, on_delete=models.SET_NULL, related_name="sms")
    date = models.DateField()
    kind = models.CharField(max_length=12, default="ABSENT")
    notice = models.ForeignKey("Notice", null=True, blank=True, on_delete=models.SET_NULL, related_name="sms")
    msisdn = EncryptedCharField()
    message = models.CharField(max_length=320)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_ref = models.CharField(max_length=64, blank=True, default="")
    error = models.CharField(max_length=120, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["learner", "date", "kind"], condition=models.Q(notice__isnull=True), name="sms_one_alert_per_day"),
            models.UniqueConstraint(fields=["notice", "learner"], condition=models.Q(notice__isnull=False), name="sms_one_per_learner_per_notice"),
        ]
        indexes = [models.Index(fields=["status", "created_at"])]


# ---------------------------------------------------------------- e-Records: subjects, assessments, marks
class Subject(models.Model):
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    name = models.CharField(max_length=64)

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]

    def __str__(self):
        return self.name


class SubjectAssignment(models.Model):
    """Which teacher teaches which subject to which class, e.g. Mr. Otieno: Mathematics, Grade 8 East."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE)
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    stream = models.CharField(max_length=32, default="East")

    class Meta:
        unique_together = ("tenant", "user", "subject", "grade", "stream")

    def __str__(self):
        return f"{self.user} - {self.subject} - {self.grade} {self.stream}"


class Assessment(models.Model):
    """One test or exam for one subject in one grade (all streams share it)."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE)
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    name = models.CharField(max_length=100)
    term = models.PositiveSmallIntegerField()  # 1, 2 or 3
    year = models.PositiveSmallIntegerField()
    out_of = models.PositiveSmallIntegerField(default=100)
    kind = models.CharField(max_length=8, choices=[("CAT", "CAT / continuous assessment"), ("MIDTERM", "Mid-term"),
                                                   ("SBA", "SBA / practical project"), ("ENDTERM", "End-of-term"), ("OTHER", "Other")],
                            default="OTHER")
    weight = models.PositiveSmallIntegerField(default=0)  # percent of the term's score; 0 = not weighted
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("tenant", "subject", "grade", "term", "year", "name")
        ordering = ["-year", "-term", "name"]

    def __str__(self):
        return f"{self.name} - {self.subject} - {self.grade} (T{self.term} {self.year})"


class Mark(models.Model):
    """A learner's score in an assessment. No row means the learner did not sit it."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="marks")
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="marks")
    score = models.DecimalField(max_digits=6, decimal_places=2)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("assessment", "learner")
        indexes = [models.Index(fields=["tenant", "assessment"])]


class CompetencyRating(models.Model):
    """The class teacher's rating of one learner on one core competency for one term (EE/ME/AE/BE)."""

    class Level(models.TextChoices):
        EE = "EE", "Exceeds expectations"
        ME = "ME", "Meets expectations"
        AE = "AE", "Approaches expectations"
        BE = "BE", "Below expectations"

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="competency_ratings")
    competency = models.CharField(max_length=20)
    term = models.PositiveSmallIntegerField()
    year = models.PositiveSmallIntegerField()
    level = models.CharField(max_length=2, choices=Level.choices)
    rated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("learner", "competency", "term", "year")
        indexes = [models.Index(fields=["tenant", "year", "term"])]

    def __str__(self):
        return f"{self.learner_id} {self.competency} T{self.term} {self.year}: {self.level}"


# ---------------------------------------------------------------- M-Pesa school fee payments
def _new_mpesa_token():
    return secrets.token_hex(16)


class SchoolMpesaAccount(models.Model):
    """The school's own paybill or till for fees. Safaricom posts each payment to a secret address built from `token`.
    Set up by the platform owner in the admin site, never by the school."""

    tenant = models.OneToOneField(SchoolTenant, on_delete=models.CASCADE, related_name="mpesa_account")
    shortcode = models.CharField(max_length=12)
    token = models.CharField(max_length=40, unique=True, default=_new_mpesa_token, editable=False)
    is_active = models.BooleanField(default=True)
    # Optional: lets parents and the bursar send a payment request to a phone (M-Pesa Express). Needs the school's own Daraja app.
    stk_kind = models.CharField(max_length=10, choices=[("PAYBILL", "Paybill"), ("BUYGOODS", "Till (Buy Goods)")], default="PAYBILL")
    stk_party_b = models.CharField("Till number (Buy Goods only)", max_length=12, blank=True, default="")
    stk_consumer_key = EncryptedCharField(blank=True, default="")
    stk_consumer_secret = EncryptedCharField(blank=True, default="")
    stk_passkey = EncryptedCharField(blank=True, default="")

    def __str__(self):
        return f"{self.tenant} ({self.shortcode})"

    @property
    def stk_ready(self):
        return bool(self.is_active and self.stk_consumer_key and self.stk_consumer_secret and self.stk_passkey)


class FeeStkRequest(models.Model):
    """A payment request sent to a parent's phone for school fees. When it is paid, the money is recorded like any other M-Pesa fee payment."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Waiting for approval"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Not paid"
        EXPIRED = "EXPIRED", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="+")
    term = models.PositiveSmallIntegerField()
    year = models.PositiveSmallIntegerField()
    amount_kes = models.DecimalField(max_digits=10, decimal_places=2)
    msisdn = EncryptedCharField()
    checkout_request_id = models.CharField(max_length=80, blank=True, default="", db_index=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    result_desc = models.CharField(max_length=200, blank=True, default="")
    receipt = models.CharField(max_length=12, blank=True, default="")
    simulated = models.BooleanField(default=False)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    fee_payment = models.ForeignKey("FeePayment", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "learner", "status"])]


class MpesaFeeReceipt(models.Model):
    """One row per M-Pesa payment that arrived for a school. Matched ones create a fee payment; the rest wait for the bursar."""

    class Status(models.TextChoices):
        MATCHED = "MATCHED", "Matched"
        UNMATCHED = "UNMATCHED", "Needs attention"
        DISMISSED = "DISMISSED", "Set aside"

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    trans_id = models.CharField(max_length=12)
    amount_kes = models.DecimalField(max_digits=10, decimal_places=2)
    msisdn = EncryptedCharField(blank=True, default="")
    payer_name = models.CharField(max_length=80, blank=True, default="")
    bill_ref = models.CharField(max_length=40, blank=True, default="")
    paid_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNMATCHED)
    learner = models.ForeignKey(LearnerProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    fee_payment = models.OneToOneField("FeePayment", null=True, blank=True, on_delete=models.PROTECT, related_name="mpesa_receipt")
    note = models.CharField(max_length=200, blank=True, default="")
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "trans_id"], name="mpesa_receipt_once")]
        indexes = [models.Index(fields=["tenant", "status", "-created_at"])]
        ordering = ["-created_at"]


# ---------------------------------------------------------------- master timetable
class TimetableSlot(models.Model):
    """One lesson: a class, a day, a period, a subject and the teacher taking it."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    stream = models.CharField(max_length=32, default="East")
    day = models.PositiveSmallIntegerField()      # 1 Monday ... 5 Friday
    period = models.PositiveSmallIntegerField()   # 1 ... 10
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="+")
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "grade", "stream", "day", "period"], name="timetable_one_lesson_per_class_period"),
            models.UniqueConstraint(fields=["tenant", "teacher", "day", "period"], name="timetable_teacher_one_place_per_period"),
        ]
        ordering = ["day", "period"]


class PeriodTime(models.Model):
    """School-wide clock times for a period, e.g. period 1 is 08:00 to 08:40."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    period = models.PositiveSmallIntegerField()
    start = models.TimeField()
    end = models.TimeField()

    class Meta:
        unique_together = ("tenant", "period")
        ordering = ["period"]


class LearnerLink(models.Model):
    """Ties a learner's own login to their learner record, so they see their class's timetable and notices."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="learner_link")
    learner = models.OneToOneField(LearnerProfile, on_delete=models.CASCADE, related_name="login_link")

    def clean(self):
        if self.learner_id and self.tenant_id and self.learner.tenant_id != self.tenant_id:
            raise ValidationError("This learner belongs to a different school.")
        if self.user_id and self.tenant_id and not TenantMembership.objects.filter(
                user_id=self.user_id, tenant_id=self.tenant_id, role=TenantMembership.Role.LEARNER, is_active=True).exists():
            raise ValidationError("This user needs an active Learner membership in the school first.")


# ---------------------------------------------------------------- notices and circulars
class Notice(models.Model):
    """A message from the principal to parents: the whole school, or one grade. Optionally also sent by SMS."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    title = models.CharField(max_length=120)
    body = models.TextField(max_length=2000)
    body_sw = models.TextField(max_length=2000, blank=True, default="")
    grade = models.CharField(max_length=16, choices=GradeLevel.choices, blank=True, default="")  # blank = whole school
    event_date = models.DateField(null=True, blank=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "-created_at"])]

    def __str__(self):
        return self.title


# ---------------------------------------------------------------- first sign-in password change
class PasswordFlag(models.Model):
    """Present and must_change=True while a person still holds a temporary password issued by the principal."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="password_flag")
    must_change = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)


# ---------------------------------------------------------------- CBC rubrics
class Rubric(models.Model):
    """A teacher's scoring guide for one task and one class: a few criteria, each scored EE/ME/AE/BE per learner."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    title = models.CharField(max_length=120)
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    stream = models.CharField(max_length=32, default="East")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.title} ({self.grade} {self.stream})"


class RubricCriterion(models.Model):
    rubric = models.ForeignKey(Rubric, on_delete=models.CASCADE, related_name="criteria")
    order = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=200)

    class Meta:
        unique_together = ("rubric", "order")
        ordering = ["order"]


class RubricRating(models.Model):
    criterion = models.ForeignKey(RubricCriterion, on_delete=models.CASCADE, related_name="ratings")
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="rubric_ratings")
    level = models.CharField(max_length=2, choices=CompetencyRating.Level.choices)
    rated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("criterion", "learner")


# ---------------------------------------------------------------- school fees (bursar)
class FeeItem(models.Model):
    """One line of a grade's fee structure for a term: Tuition, Boarding, Transport, Lunch ...
    A compulsory item is charged to every learner in the grade; an optional item only to learners opted in."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    name = models.CharField(max_length=60)
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    term = models.PositiveSmallIntegerField()
    year = models.PositiveSmallIntegerField()
    amount_kes = models.DecimalField(max_digits=10, decimal_places=2)
    optional = models.BooleanField(default=False)

    class Meta:
        unique_together = ("tenant", "name", "grade", "term", "year")
        indexes = [models.Index(fields=["tenant", "grade", "year", "term"])]

    def __str__(self):
        return f"{self.name} {self.grade} T{self.term} {self.year}: {self.amount_kes}"


class FeeOptIn(models.Model):
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="fee_optins")
    item = models.ForeignKey(FeeItem, on_delete=models.CASCADE, related_name="optins")

    class Meta:
        unique_together = ("learner", "item")


class FeePayment(models.Model):
    """Money received against a learner's fees. Append-only: a mistake is undone by a reversal row, never by editing or deleting."""

    class Source(models.TextChoices):
        MPESA = "MPESA", "M-Pesa"
        BANK = "BANK", "Bank"
        CASH = "CASH", "Cash"
        BURSARY = "BURSARY", "Bursary"
        CDF = "CDF", "CDF"

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="fee_payments")
    term = models.PositiveSmallIntegerField()
    year = models.PositiveSmallIntegerField()
    amount_kes = models.DecimalField(max_digits=10, decimal_places=2)
    source = models.CharField(max_length=8, choices=Source.choices)
    reference = models.CharField(max_length=40, blank=True, default="")   # M-Pesa code, bank slip, receipt or award number
    received_on = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reversal_of = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by")
    reason = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "source", "reference"], condition=~models.Q(reference=""),
                                    name="fee_payment_reference_unique"),
            models.CheckConstraint(condition=models.Q(amount_kes__gt=0), name="fee_payment_amount_positive"),
        ]
        indexes = [models.Index(fields=["tenant", "year", "term"])]

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValueError("Fee payments cannot be edited. Reverse the payment and record it again.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Fee payments cannot be deleted. Reverse the payment instead.")


class ParentLink(models.Model):
    """Which learners a parent or guardian may see. Without a link a parent sees nothing."""

    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="parent_links")
    learner = models.ForeignKey(LearnerProfile, on_delete=models.CASCADE, related_name="parent_links")
    relationship = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        unique_together = ("user", "learner")

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.learner_id and self.tenant_id and self.learner.tenant_id != self.tenant_id:
            raise ValidationError("This learner belongs to a different school.")
        if self.user_id and self.tenant_id and not TenantMembership.objects.filter(
                user_id=self.user_id, tenant_id=self.tenant_id, role=TenantMembership.Role.PARENT, is_active=True).exists():
            raise ValidationError("This user needs an active Parent membership in the school first.")

    def __str__(self):
        return f"{self.user} -> {self.learner_id}"


# ---------------------------------------------------------------- e-Teaching: schemes of work and lesson plans
class TeachingDocument(models.Model):
    """A scheme of work or a lesson plan. Teachers write it, the HOD or principal approves it, and approval seals it
    with a SHA-256 e-stamp over its content, so any later change to an approved plan can be detected."""

    class Kind(models.TextChoices):
        SCHEME = "SCHEME", "Scheme of work"
        LESSON = "LESSON", "Lesson plan"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        SUBMITTED = "SUBMITTED", "Waiting for approval"
        APPROVED = "APPROVED", "Approved"
        RETURNED = "RETURNED", "Returned for changes"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    grade = models.CharField(max_length=16, choices=GradeLevel.choices)
    term = models.PositiveSmallIntegerField()
    year = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=150)
    content = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveSmallIntegerField(default=1)
    supersedes = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="revisions")
    review_note = models.CharField(max_length=300, blank=True, default="")
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    stamp = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "status", "kind"]), models.Index(fields=["tenant", "author"])]
        ordering = ["-updated_at"]

    def stamp_payload(self):
        return {"id": str(self.id), "tenant": str(self.tenant_id), "kind": self.kind, "author": self.author.username, "subject": self.subject.name,
                "grade": self.grade, "term": self.term, "year": self.year, "title": self.title, "version": self.version, "content": self.content,
                "approved_by": self.reviewed_by.username if self.reviewed_by_id else "", "approved_at": self.reviewed_at.isoformat() if self.reviewed_at else ""}

    def compute_stamp(self) -> str:
        body = json.dumps(self.stamp_payload(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    @property
    def stamp_ok(self) -> bool:
        return self.status == self.Status.APPROVED and bool(self.stamp) and self.stamp == self.compute_stamp()

    def __str__(self):
        return f"{self.get_kind_display()}: {self.title}"


# ---------------------------------------------------------------- store / M-Pesa
class Resource(models.Model):
    LEVELS = {
        "PP1": "Pre-Primary", "PP2": "Pre-Primary",
        "Grade 1": "Lower Primary", "Grade 2": "Lower Primary", "Grade 3": "Lower Primary",
        "Grade 4": "Upper Primary", "Grade 5": "Upper Primary", "Grade 6": "Upper Primary",
        "Grade 7": "Junior Secondary", "Grade 8": "Junior Secondary", "Grade 9": "Junior Secondary",
        "Grade 10": "Senior Secondary", "Grade 11": "Senior Secondary", "Grade 12": "Senior Secondary",
    }

    # the exact names the shop's category buttons and subject filter use; the admin form offers only these
    CATEGORIES = ["Schemes of Work", "Homework Booklets", "CBC Curriculum Designs", "JSS Assessments and Exams", "Senior School Notes",
                  "Primary Exams and Assessments", "Novels & Set Books", "KNEC Past Paper"]
    SUBJECTS = ["Mathematics", "English", "Kiswahili", "Integrated Science", "Social Studies", "Agriculture & Nutrition"]

    code = models.CharField(max_length=48, unique=True)
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=64)
    grade = models.CharField(max_length=16, blank=True, default="")
    subject = models.CharField(max_length=64, blank=True, default="")
    pages = models.PositiveSmallIntegerField(default=0)
    excerpt = models.TextField(blank=True, default="", max_length=600)  # the free preview text shown before buying
    price_kes = models.DecimalField(max_digits=8, decimal_places=2)
    file_path = models.CharField(max_length=255)  # relative to protected_media/library, never sent to clients
    file_sha256 = models.CharField(max_length=64, blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    @property
    def level(self) -> str:
        return self.LEVELS.get(self.grade, "")

    def __str__(self):
        return self.code


class PaymentIntent(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"
        AMOUNT_MISMATCH = "AMOUNT_MISMATCH", "Amount mismatch"
        DUPLICATE_RECEIPT = "DUPLICATE_RECEIPT", "Duplicate receipt"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    resource_codes = models.JSONField(default=list)
    amount_kes = models.DecimalField(max_digits=10, decimal_places=2)  # computed from DB prices, never from client
    till_number = models.CharField(max_length=16, default="323253")
    msisdn = EncryptedCharField()
    checkout_request_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    mpesa_receipt = models.CharField(max_length=32, unique=True, null=True, blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)


class ResourceEntitlement(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    resource_code = models.CharField(max_length=48)
    mpesa_receipt = models.CharField(max_length=32)
    till_number = models.CharField(max_length=16, default="323253", editable=False)
    unlocked_at = models.DateTimeField(auto_now_add=True)
    payment = models.ForeignKey(PaymentIntent, null=True, on_delete=models.PROTECT, editable=False)

    class Meta:
        unique_together = ("user", "resource_code")

    def save(self, *args, **kwargs):
        if self._state.adding and (self.payment_id is None or self.payment.status != PaymentIntent.Status.PAID):
            raise PermissionDenied("Entitlements can only be created from a reconciled M-Pesa payment.")
        super().save(*args, **kwargs)


# ---------------------------------------------------------------- append-only audit log
class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionDenied("AuditLog is append-only.")

    def delete(self):
        raise PermissionDenied("AuditLog is append-only.")


class AuditLog(models.Model):
    seq = models.BigAutoField(primary_key=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    tenant_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    actor_repr = models.CharField(max_length=150, blank=True, default="")
    action = models.CharField(max_length=48, db_index=True)
    object_type = models.CharField(max_length=48)
    object_id = models.CharField(max_length=64, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    metadata = models.JSONField(default=dict)
    prev_hash = models.CharField(max_length=64)
    entry_hash = models.CharField(max_length=64)  # SHA-256 chain: tampering with any row breaks every later hash

    objects = AppendOnlyQuerySet.as_manager()

    def compute_hash(self) -> str:
        body = json.dumps(
            [self.prev_hash, self.created_at.isoformat(), str(self.tenant_id), self.actor_repr, self.action,
             self.object_type, self.object_id, self.ip_address, self.metadata],
            sort_keys=True, default=str,
        )
        return hashlib.sha256(body.encode()).hexdigest()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionDenied("AuditLog rows are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("AuditLog rows cannot be deleted.")


# ---------------------------------------------------------------- e-Clash authoritative state
class ClashSession(models.Model):
    class Status(models.TextChoices):
        LOBBY = "LOBBY", "Lobby"
        LIVE = "LIVE", "Live"
        ENDED = "ENDED", "Ended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(SchoolTenant, on_delete=models.CASCADE)
    pin = models.CharField(max_length=6, unique=True)
    title = models.CharField(max_length=80, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.LOBBY)
    current_order = models.PositiveIntegerField(null=True, blank=True)
    question_started_at = models.DateTimeField(null=True, blank=True)  # server clock only


class ClashQuestion(models.Model):
    session = models.ForeignKey(ClashSession, on_delete=models.CASCADE, related_name="questions")
    order = models.PositiveIntegerField()
    text = models.CharField(max_length=300)
    options = models.JSONField()  # list of 2-6 strings
    correct_index = models.PositiveSmallIntegerField()  # never sent to clients
    time_limit_s = models.PositiveSmallIntegerField(default=20)

    class Meta:
        unique_together = ("session", "order")


class ClashAnswer(models.Model):
    question = models.ForeignKey(ClashQuestion, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    chosen_index = models.PositiveSmallIntegerField()
    correct = models.BooleanField()
    elapsed_ms = models.PositiveIntegerField()
    points = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("question", "user")  # one answer per player per question