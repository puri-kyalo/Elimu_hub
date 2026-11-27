from django.contrib import admin

from .models import (
    AdmissionApplication, AuditLog, LearnerProfile, PaymentIntent,
    Resource, ResourceEntitlement, SchoolTenant, TenantMembership,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Can be viewed in the admin but never added, edited or deleted here."""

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
    list_display = ("name", "knec_code", "mpesa_till", "next_admission_seq", "admission_fee_kes")
    search_fields = ("name", "knec_code")


@admin.register(TenantMembership)
class TenantMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "tenant", "role", "is_active")
    list_filter = ("role", "is_active", "tenant")
    search_fields = ("user__username", "tenant__name")
    raw_id_fields = ("user",)


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "category", "grade", "price_kes", "is_active")
    list_filter = ("category", "grade", "is_active")
    search_fields = ("code", "title")


# Personal data of children: viewable here, never editable, and the most sensitive fields are hidden entirely.
@admin.register(AdmissionApplication)
class AdmissionApplicationAdmin(ReadOnlyAdmin):
    list_display = ("applicant_full_name", "target_grade", "status", "kpsea_score", "kjsea_score",
                    "residence", "previous_school", "guardian_name", "created_at", "tenant")
    list_filter = ("target_grade", "status", "tenant")
    search_fields = ("applicant_full_name", "guardian_name")
    exclude = ("nemis_upi", "guardian_phone", "date_of_birth", "birth_certificate_no")

@admin.register(LearnerProfile)
class LearnerProfileAdmin(ReadOnlyAdmin):
    list_display = ("admission_number", "full_name", "grade", "stream", "tenant")
    list_filter = ("grade", "tenant")
    exclude = ("nemis_upi", "guardian_phone", "date_of_birth")


# Created only by the server after M-Pesa confirms a payment, so they are view-only here too.
@admin.register(PaymentIntent)
class PaymentIntentAdmin(ReadOnlyAdmin):
    list_display = ("id", "user", "amount_kes", "status", "mpesa_receipt", "created_at")
    list_filter = ("status",)
    exclude = ("msisdn",)


@admin.register(ResourceEntitlement)
class ResourceEntitlementAdmin(ReadOnlyAdmin):
    list_display = ("user", "resource_code", "mpesa_receipt", "unlocked_at")