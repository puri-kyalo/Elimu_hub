import os
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.http import FileResponse
from django.urls import reverse
from django.db.models import Case, IntegerField, When
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import log_event
from .malware import MalwareFound, ScanUnavailable, scan_upload
from .models import AdmissionApplication, TenantMembership
from .permissions import IsAdmissionsOfficerOrPrincipal, IsOtpVerified
from .securepaths import UnsafePath, resolve_under
from .serializers import (
    AdmissionCreateSerializer,
    AdmissionDetailSerializer,
    AdmissionListSerializer,
    LearnerMaskedSerializer,
)
from .validators import inspect_admission_document, sniff_document_type

PROTECTED_ROOT = Path(settings.BASE_DIR) / "protected_media"
ADMISSIONS_SALT = "elimu-protected-admissions"
signer = TimestampSigner(salt=ADMISSIONS_SALT)
LINK_MAX_AGE_SECONDS = 300


class ScannerUnavailable(APIException):
    status_code = 503
    default_detail = "Upload could not be scanned right now. Try again shortly."
    default_code = "scanner_unavailable"


class AdmissionApplicationViewSet(
    mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """/api/v1/admissions/ . No PUT/PATCH/DELETE: applicant records are retained under KDPA and changed only via workflow actions."""

    permission_classes = [IsAuthenticated, IsAdmissionsOfficerOrPrincipal]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_scope = "admissions"

    def get_queryset(self):
        membership = self.request.active_membership  # set by the permission class after proving tenant membership
        qs = AdmissionApplication.objects.filter(tenant_id=membership.tenant_id).select_related("enrolled_learner")
        if self.action == "list":
            # people still waiting come first, newest first; already-enrolled ones follow, so a new application is never hidden on a later page
            qs = qs.annotate(_done=Case(When(status=AdmissionApplication.Status.APPROVED_ENROLLED, then=1), default=0, output_field=IntegerField())).order_by("_done", "-created_at", "-id")
        return qs

    def get_serializer_class(self):
        if self.action == "create":
            return AdmissionCreateSerializer
        if self.action == "retrieve":
            return AdmissionDetailSerializer
        return AdmissionListSerializer

    # -- reads -----------------------------------------------------------------
    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        log_event(
            action="ADMISSION_LIST", object_type="AdmissionApplication", request=request,
            tenant_id=request.active_membership.tenant_id, metadata={"masked": True},
        )
        return response

    def retrieve(self, request, *args, **kwargs):
        obj = self.get_object()  # object-level tenant check runs here too
        log_event(
            action="SENSITIVE_RECORD_ACCESS", object_type="AdmissionApplication", object_id=obj.pk,
            request=request, tenant_id=obj.tenant_id, metadata={"fields": "unmasked"},
        )
        return Response(self.get_serializer(obj).data)

    # -- create ----------------------------------------------------------------
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        upload = data.pop("document")
        membership = request.active_membership
        try:
            digest, _mime, ext = inspect_admission_document(upload)
        except DjangoValidationError as exc:
            raise ValidationError({"document": exc.messages})
        try:
            scan_upload(upload)  # ClamAV; fails closed when required
        except MalwareFound as exc:
            log_event(action="UPLOAD_MALWARE_BLOCKED", object_type="AdmissionApplication", request=request,
                      tenant_id=membership.tenant_id, metadata={"signature": exc.signature[:60]})
            raise ValidationError({"document": ["File failed the malware scan."]})
        except ScanUnavailable:
            raise ScannerUnavailable()

        rel = f"admissions/{membership.tenant_id}/{uuid.uuid4().hex}{ext}"  # server-generated name; client filename discarded
        dest = resolve_under(PROTECTED_ROOT, rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            for chunk in upload.chunks():
                fh.write(chunk)

        app = AdmissionApplication.objects.create(
            tenant_id=membership.tenant_id, protected_document_path=rel, document_sha256=digest, **data
        )
        log_event(
            action="ADMISSION_CREATE", object_type="AdmissionApplication", object_id=app.pk,
            request=request, tenant_id=app.tenant_id, metadata={"grade": app.target_grade},
        )
        return Response(AdmissionListSerializer(app).data, status=status.HTTP_201_CREATED)

    # -- workflow actions ------------------------------------------------------
    @action(detail=True, methods=["post"], url_path="verify-documents")
    def verify_documents(self, request, pk=None):
        app = self.get_object()
        if app.status != AdmissionApplication.Status.SUBMITTED:
            raise ValidationError("Only SUBMITTED applications can be document-verified.")
        app.status = AdmissionApplication.Status.DOCUMENT_VERIFIED
        app.save(update_fields=["status"])
        log_event(action="ADMISSION_VERIFY", object_type="AdmissionApplication", object_id=app.pk,
                  request=request, tenant_id=app.tenant_id)
        return Response({"status": app.status})

    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, pk=None):
        app = self.get_object()
        if app.status == AdmissionApplication.Status.APPROVED_ENROLLED:
            raise ValidationError("An enrolled application cannot be rejected.")
        app.status = AdmissionApplication.Status.REJECTED
        app.save(update_fields=["status"])
        log_event(action="ADMISSION_REJECT", object_type="AdmissionApplication", object_id=app.pk,
                  request=request, tenant_id=app.tenant_id)
        return Response({"status": app.status})

    @action(detail=True, methods=["post"], url_path="approve-enroll")
    def approve_enroll(self, request, pk=None):
        app = self.get_object()
        try:
            learner = app.approve_and_enroll(request.user)
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages)
        log_event(
            action="LEARNER_ENROLLED", object_type="LearnerProfile", object_id=learner.pk,
            request=request, tenant_id=app.tenant_id, metadata={"application": str(app.pk)},
        )
        return Response(LearnerMaskedSerializer(learner).data)

    @action(detail=True, methods=["post"], url_path="document-link")
    def document_link(self, request, pk=None):
        """Issue a 300-second signed link bound to this application, tenant and user."""
        app = self.get_object()
        token = signer.sign(f"{app.pk}:{app.tenant_id}:{request.user.pk}")
        log_event(action="DOCUMENT_LINK_ISSUED", object_type="AdmissionApplication", object_id=app.pk,
                  request=request, tenant_id=app.tenant_id)
        return Response({"url": reverse("protected-document", args=[token]), "expires_in": LINK_MAX_AGE_SECONDS})


class ProtectedDocumentView(APIView):
    """GET /api/v1/protected-files/<token>/ : streams a document strictly from PROTECTED_ROOT."""

    permission_classes = [IsAuthenticated, IsOtpVerified]
    throttle_scope = "protected_files"

    def get(self, request, token):
        try:
            raw = signer.unsign(token, max_age=LINK_MAX_AGE_SECONDS)
            app_id, tenant_id, user_id = raw.split(":")
        except (BadSignature, SignatureExpired, ValueError):
            raise PermissionDenied("Invalid or expired link.")

        if str(request.user.pk) != user_id:
            raise PermissionDenied("Link was issued to another user.")
        membership = TenantMembership.objects.filter(
            user=request.user, tenant_id=tenant_id, is_active=True, user__is_superuser=False, user__is_staff=False,
            role__in=IsAdmissionsOfficerOrPrincipal.ALLOWED_ROLES,
        ).first()
        if membership is None:
            raise PermissionDenied("Not authorised for this school.")

        app = AdmissionApplication.objects.filter(pk=app_id, tenant_id=membership.tenant_id).first()
        if app is None:
            raise PermissionDenied("Not found.")

        try:
            path = resolve_under(PROTECTED_ROOT, app.protected_document_path)
        except UnsafePath:
            log_event(action="PATH_TRAVERSAL_BLOCKED", object_type="AdmissionApplication",
                      object_id=app.pk, request=request, tenant_id=app.tenant_id)
            raise PermissionDenied("Not found.")
        if not path.is_file():
            raise PermissionDenied("Not found.")

        with open(path, "rb") as fh:
            kind = sniff_document_type(fh.read(16))
        if kind is None:
            raise PermissionDenied("Not found.")

        log_event(action="DOCUMENT_STREAMED", object_type="AdmissionApplication", object_id=app.pk,
                  request=request, tenant_id=app.tenant_id)
        response = FileResponse(open(path, "rb"), content_type=kind[0], as_attachment=True,
                                filename=f"admission-{app.pk.hex[:8]}{kind[1]}")
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response