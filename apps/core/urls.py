from django.urls import path

from .views import (
    AttendanceListView,
    AttendanceManualView,
    AttendanceQRView,
    AttendanceScanView,
    HealthCheckView,
    MyAccessView,
    MyActivityView,
    MyPrivacyAcceptanceView,
    MyProfileView,
    MyRequestDetailView,
    MyRequestListView,
    PendingUserListView,
    PermissionListView,
    PersonLookupView,
    RegisterView,
    RegistrationRequestView,
    RoleListView,
    TokenObtainView,
    TokenRefreshThrottledView,
    UserApproveView,
    UserDetailView,
    UserExtraPermissionsView,
    UserRoleDetailView,
    UserRoleListView,
    UserSearchView,
)

app_name = "core"

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health"),
    # RBAC (HU-07)
    path("roles/", RoleListView.as_view(), name="role-list"),
    path("permissions/", PermissionListView.as_view(), name="permission-list"),
    path("users/", UserSearchView.as_view(), name="user-search"),
    path("users/lookup/", PersonLookupView.as_view(), name="person-lookup"),
    path("users/pending/", PendingUserListView.as_view(), name="user-pending-list"),
    path("users/<uuid:user_id>/", UserDetailView.as_view(), name="user-detail"),
    path("users/<uuid:user_id>/approve/", UserApproveView.as_view(), name="user-approve"),
    path("users/<uuid:user_id>/roles/", UserRoleListView.as_view(), name="user-role-list"),
    path(
        "users/<uuid:user_id>/permissions/",
        UserExtraPermissionsView.as_view(),
        name="user-extra-permissions",
    ),
    path(
        "users/<uuid:user_id>/roles/<int:role_id>/",
        UserRoleDetailView.as_view(),
        name="user-role-detail",
    ),
    path("me/access/", MyAccessView.as_view(), name="my-access"),
    # «Mis solicitudes» (HU-08)
    path("me/requests/", MyRequestListView.as_view(), name="my-request-list"),
    path("me/requests/<int:pk>/", MyRequestDetailView.as_view(), name="my-request-detail"),
    path("me/activity/", MyActivityView.as_view(), name="my-activity"),
    # Attendance with QR (decision 7)
    path("attendance/", AttendanceScanView.as_view(), name="attendance-scan"),
    path("attendance/<int:pk>/", AttendanceListView.as_view(), name="attendance-list"),
    path("attendance/<int:pk>/qr/", AttendanceQRView.as_view(), name="attendance-qr"),
    path("attendance/<int:pk>/manual/", AttendanceManualView.as_view(), name="attendance-manual"),
    # User profile (HU-06)
    path("me/", MyProfileView.as_view(), name="my-profile"),
    path("me/privacy-acceptance/", MyPrivacyAcceptanceView.as_view(), name="my-privacy-acceptance"),
    # Registration and JWT (HU-05 / Sprint 2)
    path("register/", RegisterView.as_view(), name="register"),
    path(
        "registration-requests/",
        RegistrationRequestView.as_view(),
        name="registration-request",
    ),
    path("token/", TokenObtainView.as_view(), name="token-obtain-pair"),
    path("token/refresh/", TokenRefreshThrottledView.as_view(), name="token-refresh"),
]
