from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .masking import mask_dob, mask_phone, mask_sha256, mask_upi
from .models import AdmissionApplication, LearnerProfile
from .validators import (
    normalise_ke_phone,
    validate_admission_document_bytes,
    validate_date_of_birth,
    validate_grade_guided_admission,
)


def _as_drf(exc: DjangoValidationError):
    return serializers.ValidationError(exc.messages)


class AdmissionCreateSerializer(serializers.ModelSerializer):
    document = serializers.FileField(write_only=True)

    class Meta:
        model = AdmissionApplication
        fields = [
            "applicant_full_name", "date_of_birth", "gender", "target_grade", "preferred_stream",
            "immunization_verified", "transfer_letter_verified", "nemis_upi",
            "kpsea_assessment_index", "kjsea_assessment_index", "senior_pathway",
            "birth_certificate_no", "previous_school", "kpsea_score", "kjsea_score", "residence",
            "guardian_name", "guardian_phone", "kdpa_consent_signed", "document",
        ]

    def validate_date_of_birth(self, value):
        try:
            validate_date_of_birth(value)
        except DjangoValidationError as exc:
            raise _as_drf(exc)
        return value

    def validate_guardian_phone(self, value):
        try:
            return normalise_ke_phone(value)
        except DjangoValidationError as exc:
            raise _as_drf(exc)

    def validate_document(self, value):
        try:
            validate_admission_document_bytes(value)
        except DjangoValidationError as exc:
            raise _as_drf(exc)
        return value

    def validate(self, attrs):
        try:
            validate_grade_guided_admission(attrs)
        except DjangoValidationError as exc:
            raise _as_drf(exc)
        return attrs


class AdmissionListSerializer(serializers.ModelSerializer):
    """Masked representation used in lists and any non-privileged context."""

    date_of_birth = serializers.SerializerMethodField()
    guardian_phone = serializers.SerializerMethodField()
    nemis_upi = serializers.SerializerMethodField()
    document_sha256 = serializers.SerializerMethodField()
    admission_number = serializers.SerializerMethodField()
    criteria_summary = serializers.SerializerMethodField()

    class Meta:
        model = AdmissionApplication
        fields = [
            "id", "applicant_full_name", "target_grade", "preferred_stream", "status", "created_at",
            "date_of_birth", "guardian_name", "guardian_phone", "nemis_upi", "document_sha256",
            "kdpa_consent_signed", "admission_number", "criteria_summary",
        ]
        read_only_fields = fields

    def get_date_of_birth(self, obj):
        return mask_dob(obj.date_of_birth)

    def get_guardian_phone(self, obj):
        return mask_phone(obj.guardian_phone)

    def get_nemis_upi(self, obj):
        return mask_upi(obj.nemis_upi)

    def get_document_sha256(self, obj):
        return mask_sha256(obj.document_sha256)

    def get_criteria_summary(self, obj):
        """One safe line for the queue. Identity numbers are masked; nothing here is a secret."""
        g = obj.target_grade
        if g in ("PP1", "PP2"):
            return f"Birth cert: {mask_upi(obj.birth_certificate_no)} \u2022 MCH immunization verified"
        if g in ("Grade 7", "Grade 8", "Grade 9"):
            return f"KPSEA {obj.kpsea_assessment_index} ({obj.kpsea_score}/500) \u2022 UPI {mask_upi(obj.nemis_upi)}"
        if g in ("Grade 10", "Grade 11", "Grade 12"):
            res = "Boarding" if obj.residence == "BOARDING" else "Day scholar"
            return f"KJSEA {obj.kjsea_assessment_index} ({obj.kjsea_score}/500) \u2022 {obj.senior_pathway} \u2022 {res}"
        upi = mask_upi(obj.nemis_upi) if obj.nemis_upi else "new UPI queued"
        return f"From {obj.previous_school} \u2022 UPI {upi}"

    def get_admission_number(self, obj):
        return obj.enrolled_learner.admission_number if obj.enrolled_learner_id else ""


class AdmissionDetailSerializer(serializers.ModelSerializer):
    """Full PII; only reachable through the RBAC-gated retrieve action, which writes an AuditLog row."""

    class Meta:
        model = AdmissionApplication
        exclude = ["protected_document_path", "tenant", "enrolled_learner"]
        read_only_fields = [f.name for f in AdmissionApplication._meta.fields]


class LearnerMaskedSerializer(serializers.ModelSerializer):
    date_of_birth = serializers.SerializerMethodField()
    guardian_phone = serializers.SerializerMethodField()
    nemis_upi = serializers.SerializerMethodField()

    class Meta:
        model = LearnerProfile
        fields = [
            "id", "admission_number", "full_name", "grade", "stream", "cbc_pathway",
            "date_of_birth", "guardian_name", "guardian_phone", "nemis_upi", "fee_balance_kes",
        ]
        read_only_fields = fields

    def get_date_of_birth(self, obj):
        return mask_dob(obj.date_of_birth)

    def get_guardian_phone(self, obj):
        return mask_phone(obj.guardian_phone)

    def get_nemis_upi(self, obj):
        return mask_upi(obj.nemis_upi)


class CheckoutSerializer(serializers.Serializer):
    resource_codes = serializers.ListField(child=serializers.CharField(max_length=48), min_length=1, max_length=25)
    phone = serializers.CharField(max_length=20)

    def validate_phone(self, value):
        try:
            return normalise_ke_phone(value)
        except DjangoValidationError as exc:
            raise _as_drf(exc)