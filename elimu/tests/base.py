import datetime as dt
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from elimu import views
from elimu.models import SchoolTenant, TenantMembership

User = get_user_model()
PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF"


def paid_tenant(**kw):
    """A school with an active subscription; tests that exercise expiry override paid_until."""
    from django.utils import timezone
    kw.setdefault("paid_until", timezone.now() + dt.timedelta(days=30))
    return SchoolTenant.objects.create(**kw)


def make_user(name):
    return User.objects.create_user(username=name, password="correct-horse-battery-9")


def make_member(user, tenant, role):
    return TenantMembership.objects.create(user=user, tenant=tenant, role=role)


def client_for(user, tenant=None):
    c = APIClient()
    c.force_login(user)
    if tenant is not None:
        c.credentials(HTTP_X_TENANT_ID=str(tenant.id))
    return c


def application_payload(**over):
    data = {
        "applicant_full_name": "Wanjiru Kamau", "date_of_birth": "2019-03-04", "target_grade": "PP1",
        "preferred_stream": "East", "immunization_verified": "true", "birth_certificate_no": "BC-2021-884920", "kdpa_consent_signed": "true",
        "guardian_name": "Jane Kamau", "guardian_phone": "0712345678",
        "document": SimpleUploadedFile("birth.pdf", PDF, content_type="application/pdf"),
    }
    data.update(over)
    return data


class TempProtectedRoot:
    """Redirects PROTECTED_ROOT to a temp directory for the duration of a test."""

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(views, "PROTECTED_ROOT", Path(self._tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)