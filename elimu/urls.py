from django.conf import settings
from django.http import FileResponse
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .attendance_views import ClassListView, RollCallView
from .marks_views import AssessmentView, MarkClassesView, MarksEntryView
from .analytics_views import AnalyticsOverviewView
from .competency_views import CompetencyClassesView, CompetencyRatingView
from .fee_views import FeeItemView, FeeLedgerView, FeeOptInView, FeePaymentView, FeeReverseView, FeeStatementView
from .report_views import ParentChildrenView, ParentFeesView, ParentReportView, TermReportView
from .principal_views import PrincipalActivityView, PrincipalClassGenderView, PrincipalLearnerEditView, PrincipalLearnersView, PrincipalOverviewView, PrincipalSmsView, PrincipalStaffView
from .manage_views import (ManageClassTeacherView, ManageParentLinkView, ManageSetupView, ManageSubjectTeacherView, ManageSubjectView, ManageUserActionView, ManageUserView, ManageLearnerAccountView, ManageBulkLoginsView)
from .teaching_views import (TeachingCoverageView, TeachingDocActionView, TeachingDocDetailView, TeachingDocListView, TeachingDocVerifyView, TeachingOptionsView)
from .clash_views import ClashEndView, ClashJoinView, ClashResultsView, ClashSessionDetailView, ClashSessionsView
from .rubric_views import RubricDetailView, RubricListView
from .notice_views import NoticeDetailView, NoticeListView
from .timetable_views import TimetableClassView, TimetableMineView, TimetableOptionsView, TimetableSlotView, LearnerMeView, PeriodTimesView
from .mpesa_fee_views import MpesaDismissView, MpesaFeeConfirmView, MpesaInboxView, MpesaResolveView, MpesaSimulateView
from .fee_views import FeeItemChangeView
from .stk_fee_views import FeeStkCallbackView, FeeStkRequestView, FeeStkSimulateView, FeeStkStatusView, FeeStkInfoView

from .auth_views import CsrfView, PasswordChangeView, LoginView, LogoutView, MeView, OtpConfirmView, OtpEnrollView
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
    path("api/v1/auth/password/", PasswordChangeView.as_view(), name="password-change"),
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
    path("api/v1/marks/classes/", MarkClassesView.as_view(), name="marks-classes"),
    path("api/v1/marks/assessments/", AssessmentView.as_view(), name="marks-assessments"),
    path("api/v1/marks/entry/", MarksEntryView.as_view(), name="marks-entry"),
    path("api/v1/analytics/overview/", AnalyticsOverviewView.as_view(), name="analytics-overview"),
    path("api/v1/competencies/classes/", CompetencyClassesView.as_view(), name="competency-classes"),
    path("api/v1/competencies/", CompetencyRatingView.as_view(), name="competency-ratings"),
    path("api/v1/fees/items/", FeeItemView.as_view(), name="fee-items"),
    path("api/v1/fees/optin/", FeeOptInView.as_view(), name="fee-optin"),
    path("api/v1/fees/ledger/", FeeLedgerView.as_view(), name="fee-ledger"),
    path("api/v1/fees/statement/", FeeStatementView.as_view(), name="fee-statement"),
    path("api/v1/fees/payments/", FeePaymentView.as_view(), name="fee-payments"),
    path("api/v1/fees/payments/<int:pk>/reverse/", FeeReverseView.as_view(), name="fee-reverse"),
    path("api/v1/marks/report/", TermReportView.as_view(), name="marks-report"),
    path("api/v1/parent/children/", ParentChildrenView.as_view(), name="parent-children"),
    path("api/v1/parent/fees/", ParentFeesView.as_view(), name="parent-fees"),
    path("api/v1/parent/report/", ParentReportView.as_view(), name="parent-report"),
    path("api/v1/principal/overview/", PrincipalOverviewView.as_view(), name="principal-overview"),
    path("api/v1/principal/staff/", PrincipalStaffView.as_view(), name="principal-staff"),
    path("api/v1/principal/activity/", PrincipalActivityView.as_view(), name="principal-activity"),
    path("api/v1/principal/sms/", PrincipalSmsView.as_view(), name="principal-sms"),
    path("api/v1/principal/learners/", PrincipalLearnersView.as_view(), name="principal-learners"),
    path("api/v1/principal/learners/class-gender/", PrincipalClassGenderView.as_view(), name="principal-class-gender"),
    path("api/v1/principal/learners/<str:admission_number>/edit/", PrincipalLearnerEditView.as_view(), name="principal-learner-edit"),
    path("api/v1/principal/manage/setup/", ManageSetupView.as_view(), name="manage-setup"),
    path("api/v1/principal/manage/users/", ManageUserView.as_view(), name="manage-users"),
    path("api/v1/principal/manage/users/<str:username>/<str:action>/", ManageUserActionView.as_view(), name="manage-user-action"),
    path("api/v1/principal/manage/subjects/", ManageSubjectView.as_view(), name="manage-subjects"),
    path("api/v1/principal/manage/class-teachers/", ManageClassTeacherView.as_view(), name="manage-class-teachers"),
    path("api/v1/principal/manage/class-teachers/<int:pk>/", ManageClassTeacherView.as_view(), name="manage-class-teacher"),
    path("api/v1/principal/manage/subject-teachers/", ManageSubjectTeacherView.as_view(), name="manage-subject-teachers"),
    path("api/v1/principal/manage/subject-teachers/<int:pk>/", ManageSubjectTeacherView.as_view(), name="manage-subject-teacher"),
    path("api/v1/principal/manage/parent-links/", ManageParentLinkView.as_view(), name="manage-parent-links"),
    path("api/v1/principal/manage/parent-links/<int:pk>/", ManageParentLinkView.as_view(), name="manage-parent-link"),
    path("api/v1/principal/manage/bulk-logins/", ManageBulkLoginsView.as_view(), name="manage-bulk-logins"),
    path("api/v1/teaching/options/", TeachingOptionsView.as_view(), name="teaching-options"),
    path("api/v1/teaching/docs/", TeachingDocListView.as_view(), name="teaching-docs"),
    path("api/v1/teaching/docs/<uuid:pk>/", TeachingDocDetailView.as_view(), name="teaching-doc"),
    path("api/v1/teaching/docs/<uuid:pk>/verify/", TeachingDocVerifyView.as_view(), name="teaching-doc-verify"),
    path("api/v1/teaching/docs/<uuid:pk>/<str:action>/", TeachingDocActionView.as_view(), name="teaching-doc-action"),
    path("api/v1/teaching/coverage/", TeachingCoverageView.as_view(), name="teaching-coverage"),
    path("api/v1/clash/sessions/", ClashSessionsView.as_view(), name="clash-sessions"),
    path("api/v1/clash/sessions/<str:pin>/", ClashSessionDetailView.as_view(), name="clash-session"),
    path("api/v1/clash/sessions/<str:pin>/end/", ClashEndView.as_view(), name="clash-end"),
    path("api/v1/clash/join/<str:pin>/", ClashJoinView.as_view(), name="clash-join"),
    path("api/v1/clash/results/<str:pin>/", ClashResultsView.as_view(), name="clash-results"),
    path("api/v1/rubrics/", RubricListView.as_view(), name="rubrics"),
    path("api/v1/rubrics/<int:pk>/", RubricDetailView.as_view(), name="rubric"),
    path("api/v1/notices/", NoticeListView.as_view(), name="notices"),
    path("api/v1/notices/<int:pk>/", NoticeDetailView.as_view(), name="notice"),
    path("api/v1/timetable/options/", TimetableOptionsView.as_view(), name="timetable-options"),
    path("api/v1/timetable/class/", TimetableClassView.as_view(), name="timetable-class"),
    path("api/v1/timetable/mine/", TimetableMineView.as_view(), name="timetable-mine"),
    path("api/v1/timetable/slot/", TimetableSlotView.as_view(), name="timetable-slot"),
    path("api/v1/timetable/slot/<int:pk>/", TimetableSlotView.as_view(), name="timetable-slot-delete"),
    path("api/v1/timetable/period-times/", PeriodTimesView.as_view(), name="timetable-period-times"),
    path("api/v1/learner/me/", LearnerMeView.as_view(), name="learner-me"),
    path("api/v1/principal/manage/learner-accounts/", ManageLearnerAccountView.as_view(), name="manage-learner-accounts"),
    path("api/v1/fees/mpesa/confirm/<str:token>/", MpesaFeeConfirmView.as_view(), name="mpesa-fee-confirm"),
    path("api/v1/fees/mpesa/inbox/", MpesaInboxView.as_view(), name="mpesa-fee-inbox"),
    path("api/v1/fees/mpesa/inbox/<int:pk>/resolve/", MpesaResolveView.as_view(), name="mpesa-fee-resolve"),
    path("api/v1/fees/mpesa/inbox/<int:pk>/dismiss/", MpesaDismissView.as_view(), name="mpesa-fee-dismiss"),
    path("api/v1/fees/mpesa/simulate/", MpesaSimulateView.as_view(), name="mpesa-fee-simulate"),
    path("api/v1/fees/items/<int:pk>/", FeeItemChangeView.as_view(), name="fee-item-change"),
    path("api/v1/fees/stk/", FeeStkRequestView.as_view(), name="fee-stk"),
    path("api/v1/fees/stk/<uuid:pk>/", FeeStkStatusView.as_view(), name="fee-stk-status"),
    path("api/v1/fees/stk/<uuid:pk>/simulate/", FeeStkSimulateView.as_view(), name="fee-stk-simulate"),
    path("api/v1/fees/mpesa/stk-callback/<str:token>/", FeeStkCallbackView.as_view(), name="fee-stk-callback"),
    path("api/v1/fees/stk/info/", FeeStkInfoView.as_view(), name="fee-stk-info"),
]
