from django.conf import settings
from django.http import FileResponse
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .attendance_views import ClassListView, RollCallView

from .auth_views import CsrfView, LoginView, LogoutView, MeView, OtpConfirmView, OtpEnrollView
from .store_views import (
    CatalogView, CheckoutView, DownloadLinkView, LibraryDownloadView, MpesaCallbackView,
    PaymentStatusView, SimulatePaymentView,
)
from .views import AdmissionApplicationViewSet, ProtectedDocumentView

router = DefaultRouter()
router.register(r"admissions", AdmissionApplicationViewSet, basename="admissions")

def api_js(request):
    return FileResponse(open(settings.BASE_DIR / "frontend" / "api.js", "rb"), content_type="text/javascript; charset=utf-8")

urlpatterns = [
    path("api.js", api_js),
    path("api/v1/", include(router.urls)),
    path("api/v1/auth/csrf/", CsrfView.as_view(), name="csrf"),
    path("api/v1/auth/login/", LoginView.as_view(), name="login"),
    path("api/v1/auth/logout/", LogoutView.as_view(), name="logout"),
    path("api/v1/auth/me/", MeView.as_view(), name="me"),
    path("api/v1/auth/otp/enroll/", OtpEnrollView.as_view(), name="otp-enroll"),
    path("api/v1/auth/otp/confirm/", OtpConfirmView.as_view(), name="otp-confirm"),
    path("api/v1/protected-files/<str:token>/", ProtectedDocumentView.as_view(), name="protected-document"),
    path("api/v1/store/checkout/", CheckoutView.as_view(), name="checkout"),
    path("api/v1/store/mpesa/callback/<str:secret>/", MpesaCallbackView.as_view(), name="mpesa-callback"),
    path("api/v1/store/resources/<str:code>/download-link/", DownloadLinkView.as_view(), name="download-link"),
    path("api/v1/store/download/<str:token>/", LibraryDownloadView.as_view(), name="library-download"),
    path("api/v1/store/resources/", CatalogView.as_view(), name="catalog"),
    path("api/v1/store/payments/<uuid:payment_id>/", PaymentStatusView.as_view(), name="payment-status"),
    path("api/v1/store/dev/simulate-payment/<uuid:payment_id>/",
          SimulatePaymentView.as_view(), name="simulate-payment"),
    path("api/v1/attendance/classes/", ClassListView.as_view(), name="attendance-classes"),
    path("api/v1/attendance/roll-call/", RollCallView.as_view(), name="roll-call"),      
]
