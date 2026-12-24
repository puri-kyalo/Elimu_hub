"""Django admin for the platform owner. Sensitive fields are hidden; history tables are read-only."""
import re
import uuid
from pathlib import Path

from django import forms
from django.conf import settings
from django.contrib import admin
from django.core.exceptions import ValidationError as DjangoValidationError

from .audit import log_event
from .malware import MalwareFound, ScanUnavailable, scan_upload
from .models import (
    AdmissionApplication, Assessment, AttendanceRecord, AuditLog, ClassAssignment, CompetencyRating, FeeItem, FeeOptIn, FeePayment, Mark, ParentLink, TeachingDocument, Rubric, ClashSession, Notice, TimetableSlot, PeriodTime, LearnerLink, SchoolMpesaAccount, MpesaFeeReceipt, Subject, SubjectAssignment, LearnerProfile, FeeStkRequest, PaymentIntent, SmsOutbox, Resource, ResourceEntitlement,
    SchoolTenant, SubscriptionPayment, TenantMembership,
)
from .securepaths import resolve_under
from .validators import inspect_admission_document

LIBRARY_ROOT = Path(settings.BASE_DIR) / "protected_media" / "library"
MAX_RESOURCE_BYTES = 25 * 1024 * 1024
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,47}$")


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ("seq", "created_at", "actor_repr", "action", "object_type", "object_id", "tenant_id")
    list_filter = ("action",)
    readonly_fields = [f.name for f in AuditLog._meta.fields]


@admin.register(SchoolTenant)
class SchoolTenantAdmin(admin.ModelAdmin):
    list_display = ("name", "knec_code", "subscription_fee_kes", "paid_until")
    readonly_fields = ("paid_until",)  # only a recorded subscription payment can change this


@admin.register(TenantMembership)
class TenantMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "tenant", "role", "is_active")
    list_filter = ("role", "is_active", "tenant")


@admin.register(AdmissionApplication)
class AdmissionApplicationAdmin(ReadOnlyAdmin):
    list_display = ("applicant_full_name", "target_grade", "status", "kpsea_score", "kjsea_score",
                    "residence", "previous_school", "guardian_name", "created_at", "tenant")
    list_filter = ("target_grade", "status", "tenant")
    search_fields = ("applicant_full_name", "guardian_name")
    exclude = ("nemis_upi", "guardian_phone", "date_of_birth", "birth_certificate_no",
               "protected_document_path")


@admin.register(LearnerProfile)
class LearnerProfileAdmin(ReadOnlyAdmin):
    list_display = ("admission_number", "full_name", "grade", "stream", "tenant")
    list_filter = ("grade", "tenant")
    search_fields = ("full_name", "admission_number")
    exclude = ("nemis_upi", "guardian_phone", "date_of_birth")


@admin.register(PaymentIntent)
class PaymentIntentAdmin(ReadOnlyAdmin):
    list_display = ("id", "user", "amount_kes", "status", "mpesa_receipt", "created_at")
    list_filter = ("status",)
    exclude = ("msisdn",)


@admin.register(ResourceEntitlement)
class ResourceEntitlementAdmin(ReadOnlyAdmin):
    list_display = ("user", "resource_code", "mpesa_receipt", "unlocked_at")


# ---------------------------------------------------------------- Elimu Library: upload resources
class ResourceAdminForm(forms.ModelForm):
    upload = forms.FileField(required=False, help_text="PDF, JPG or PNG, up to 25 MB. On edit, leave empty to keep the current file.")

    class Meta:
        model = Resource
        fields = ("code", "title", "category", "grade", "subject", "pages", "excerpt", "price_kes", "is_active")

    category = forms.ChoiceField(choices=[], help_text="Pick the shelf. These are the same names as the buttons in the store.")
    grade = forms.ChoiceField(choices=[], required=False, help_text="The grade this resource is for.")
    subject = forms.ChoiceField(choices=[], required=False, help_text="The store's subject filter uses these names.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        def opts(values, current, blank=False):
            vals = list(values)
            if current and current not in vals:
                vals.insert(0, current)   # an older value stays selectable, so editing never forces a change
            return ([("", "---------")] if blank else []) + [(v, v) for v in vals]

        cur = self.instance
        self.fields["category"].choices = opts(Resource.CATEGORIES, cur.category if cur.pk else "")
        self.fields["grade"].choices = opts(Resource.LEVELS.keys(), cur.grade if cur.pk else "", blank=True)
        self.fields["subject"].choices = opts(Resource.SUBJECTS, cur.subject if cur.pk else "", blank=True)

    def clean_code(self):
        code = self.cleaned_data["code"].strip()
        if not CODE_RE.match(code):
            raise forms.ValidationError("Use 3-48 letters, numbers, dashes or underscores, e.g. G8-MATH-S1.")
        return code

    def clean_price_kes(self):
        price = self.cleaned_data["price_kes"]
        if price is None or price < 1:
            raise forms.ValidationError("Price must be at least KES 1.")
        return price

    def clean_grade(self):
        grade = self.cleaned_data.get("grade", "")
        if grade and grade not in Resource.LEVELS:
            raise forms.ValidationError("Grade must be PP1, PP2, or Grade 1 to Grade 12 (exactly like that).")
        return grade

    def clean(self):
        data = super().clean()
        upload = data.get("upload")
        if self.instance.pk is None and upload is None:
            raise forms.ValidationError("Choose the file to upload.")
        self._file = None
        if upload is not None:
            try:
                digest, _mime, ext = inspect_admission_document(upload, max_bytes=MAX_RESOURCE_BYTES)
            except DjangoValidationError as exc:
                raise forms.ValidationError(exc.messages)
            try:
                scan_upload(upload)
            except MalwareFound as exc:
                raise forms.ValidationError(f"The file failed the malware scan ({exc.signature[:40]}).")
            except ScanUnavailable:
                raise forms.ValidationError("The malware scanner is unavailable, so the upload was refused. Try again shortly.")
            self._file = (upload, digest, ext)
        return data


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    form = ResourceAdminForm
    list_display = ("code", "title", "grade", "category", "price_kes", "is_active", "created_at")
    list_filter = ("grade", "category", "is_active")
    search_fields = ("code", "title")
    fields = ("code", "title", "category", "grade", "subject", "pages", "excerpt", "price_kes", "upload", "is_active")

    def get_readonly_fields(self, request, obj=None):
        return ("code",) if obj else ()  # buyers' unlocks are tied to the code, so it never changes

    def has_delete_permission(self, request, obj=None):
        return False  # untick "is active" to take a resource off sale; buyers keep what they paid for

    def save_model(self, request, obj, form, change):
        info = getattr(form, "_file", None)
        old_path = obj.file_path if change else ""
        if info:
            upload, digest, ext = info
            rel = f"{uuid.uuid4().hex}{ext}"  # server-made name; the uploaded filename is discarded
            dest = resolve_under(LIBRARY_ROOT, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "xb") as fh:
                for chunk in upload.chunks():
                    fh.write(chunk)
            obj.file_path, obj.file_sha256 = rel, digest
        super().save_model(request, obj, form, change)
        if info and old_path:
            try:
                resolve_under(LIBRARY_ROOT, old_path).unlink(missing_ok=True)
            except Exception:
                pass
        log_event(action="RESOURCE_UPLOADED" if info else "RESOURCE_EDITED", object_type="Resource",
                  object_id=obj.code, request=request, metadata={"price": str(obj.price_kes), "active": obj.is_active})


# ---------------------------------------------------------------- Subscriptions
class SubscriptionPaymentForm(forms.ModelForm):
    class Meta:
        model = SubscriptionPayment
        fields = ("tenant", "amount_kes", "mpesa_receipt")

    def clean_mpesa_receipt(self):
        value = self.cleaned_data["mpesa_receipt"].strip().upper()
        if SubscriptionPayment.objects.filter(mpesa_receipt=value).exists():
            raise forms.ValidationError("This M-Pesa code was already recorded.")
        return value

    def clean(self):
        data = super().clean()
        tenant, amount = data.get("tenant"), data.get("amount_kes")
        if tenant and amount is not None and amount < tenant.subscription_fee_kes:
            raise forms.ValidationError(f"The monthly subscription is KES {tenant.subscription_fee_kes}. This amount is too low.")
        return data


@admin.register(SubscriptionPayment)
class SubscriptionPaymentAdmin(admin.ModelAdmin):
    """Record a school's monthly M-Pesa payment here. Only the platform owner (superuser) can add rows; nobody can edit or delete."""

    list_display = ("tenant", "amount_kes", "mpesa_receipt", "period_start", "period_end", "recorded_by", "created_at")
    list_filter = ("tenant",)
    search_fields = ("mpesa_receipt", "tenant__name")
    form = SubscriptionPaymentForm

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return ("tenant", "amount_kes", "mpesa_receipt", "period_start", "period_end", "recorded_by") if obj else ()

    def save_model(self, request, obj, form, change):
        obj.recorded_by = request.user
        obj.save()
        log_event(action="SUBSCRIPTION_PAYMENT_RECORDED", object_type="SchoolTenant", object_id=obj.tenant_id,
                  request=request, tenant_id=obj.tenant_id,
                  metadata={"receipt": obj.mpesa_receipt, "amount": str(obj.amount_kes), "until": obj.period_end.isoformat()})


# ---------------------------------------------------------------- e-Records: who takes which class's roll
@admin.register(ClassAssignment)
class ClassAssignmentAdmin(admin.ModelAdmin):
    list_display = ("user", "tenant", "grade", "stream")
    list_filter = ("tenant", "grade")


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(ReadOnlyAdmin):
    list_display = ("date", "learner", "status", "reason", "marked_by", "updated_by", "tenant")
    list_filter = ("date", "status", "tenant")


@admin.register(SmsOutbox)
class SmsOutboxAdmin(ReadOnlyAdmin):
    """Every guardian SMS, sent or simulated. The phone number is hidden."""

    list_display = ("created_at", "date", "learner", "status", "attempts", "message")
    list_filter = ("status", "date", "tenant")
    exclude = ("msisdn",)


# ---------------------------------------------------------------- e-Records: subjects, assessments, marks
@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "tenant")
    list_filter = ("tenant",)
    search_fields = ("name",)


@admin.register(SubjectAssignment)
class SubjectAssignmentAdmin(admin.ModelAdmin):
    list_display = ("user", "subject", "grade", "stream", "tenant")
    list_filter = ("tenant", "grade", "subject")


@admin.register(Assessment)
class AssessmentAdmin(ReadOnlyAdmin):
    list_display = ("name", "subject", "grade", "term", "year", "kind", "weight", "out_of", "tenant")
    list_filter = ("tenant", "grade", "term", "year")


@admin.register(Mark)
class MarkAdmin(ReadOnlyAdmin):
    list_display = ("assessment", "learner", "score", "entered_by", "updated_by", "updated_at")
    list_filter = ("tenant", "assessment__grade")


@admin.register(CompetencyRating)
class CompetencyRatingAdmin(ReadOnlyAdmin):
    list_display = ("learner", "competency", "level", "term", "year", "rated_by", "tenant")
    list_filter = ("term", "year", "competency", "level", "tenant")


@admin.register(FeeItem)
class FeeItemAdmin(ReadOnlyAdmin):
    list_display = ("name", "grade", "term", "year", "amount_kes", "optional", "tenant")
    list_filter = ("tenant", "grade", "term", "year", "optional")


@admin.register(FeeOptIn)
class FeeOptInAdmin(ReadOnlyAdmin):
    list_display = ("learner", "item", "tenant")


@admin.register(FeePayment)
class FeePaymentAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "learner", "amount_kes", "source", "reference", "term", "year", "reversal_of", "recorded_by", "tenant")
    list_filter = ("tenant", "source", "year", "term")
    search_fields = ("reference",)


@admin.register(ParentLink)
class ParentLinkAdmin(admin.ModelAdmin):
    """Link a parent's login to their child. The parent needs an active Parent membership in the same school first."""
    list_display = ("user", "learner", "relationship", "tenant")
    list_filter = ("tenant",)
    search_fields = ("user__username", "learner__full_name", "learner__admission_number")
    autocomplete_fields = ("learner",)

    def save_model(self, request, obj, form, change):
        obj.save()
        log_event(action="PARENT_LINKED", object_type="LearnerProfile", object_id=obj.learner.admission_number, request=request,
                  tenant_id=obj.tenant_id, metadata={"parent": obj.user.username})


@admin.register(TeachingDocument)
class TeachingDocumentAdmin(ReadOnlyAdmin):
    list_display = ("title", "kind", "subject", "grade", "term", "year", "status", "author", "tenant")
    list_filter = ("tenant", "kind", "status", "year", "term")
    exclude = ("content",)


# the platform console (all schools at a glance) lives on the admin site at <ADMIN_URL>platform/
@admin.register(TimetableSlot)
class TimetableSlotAdmin(ReadOnlyAdmin):
    list_display = ("grade", "stream", "day", "period", "subject", "teacher", "tenant")
    list_filter = ("tenant", "grade", "day")


@admin.register(SchoolMpesaAccount)
class SchoolMpesaAccountAdmin(admin.ModelAdmin):
    """Platform owner only. The address below is what you register with Safaricom for this school's paybill or till."""
    list_display = ("tenant", "shortcode", "is_active")
    fields = ("tenant", "shortcode", "is_active", "confirmation_url",
              "stk_kind", "stk_party_b", "stk_consumer_key", "stk_consumer_secret", "stk_passkey", "stk_callback_url")
    readonly_fields = ("confirmation_url", "stk_callback_url")

    def stk_callback_url(self, obj):
        from django.conf import settings
        return f"{settings.PUBLIC_BASE_URL}/api/v1/fees/mpesa/stk-callback/{obj.token}/" if obj and obj.pk else "Shown after you save."

    def confirmation_url(self, obj):
        from django.conf import settings
        return f"{settings.PUBLIC_BASE_URL}/api/v1/fees/mpesa/confirm/{obj.token}/" if obj and obj.pk else "Shown after you save."


@admin.register(MpesaFeeReceipt)
class MpesaFeeReceiptAdmin(ReadOnlyAdmin):
    list_display = ("trans_id", "tenant", "amount_kes", "status", "learner", "paid_at")
    list_filter = ("status", "tenant")


@admin.register(PeriodTime)
class PeriodTimeAdmin(ReadOnlyAdmin):
    list_display = ("tenant", "period", "start", "end")


@admin.register(LearnerLink)
class LearnerLinkAdmin(ReadOnlyAdmin):
    list_display = ("user", "learner", "tenant")


@admin.register(Notice)
class NoticeAdmin(ReadOnlyAdmin):
    list_display = ("title", "grade", "posted_by", "tenant", "created_at")
    list_filter = ("tenant",)


@admin.register(Rubric)
class RubricAdmin(ReadOnlyAdmin):
    list_display = ("title", "grade", "stream", "created_by", "tenant", "created_at")
    list_filter = ("tenant", "grade")


@admin.register(ClashSession)
class ClashSessionAdmin(ReadOnlyAdmin):
    list_display = ("pin", "title", "status", "host", "tenant", "created_at")
    list_filter = ("status", "tenant")


from .platform_console import install as _install_platform_console  # noqa: E402

_install_platform_console(admin.site)


@admin.register(FeeStkRequest)
class FeeStkRequestAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "tenant", "learner", "amount_kes", "status", "receipt")
    exclude = ("msisdn",)