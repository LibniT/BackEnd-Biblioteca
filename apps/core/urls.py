from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .views import (
    HealthCheckView,
    MyAccessView,
    MyProfileView,
    PermissionListView,
    RoleListView,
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
    path("users/<uuid:user_id>/roles/", UserRoleListView.as_view(), name="user-role-list"),
    path(
        "users/<uuid:user_id>/roles/<int:role_id>/",
        UserRoleDetailView.as_view(),
        name="user-role-detail",
    ),
    path("me/access/", MyAccessView.as_view(), name="my-access"),
    # User profile (HU-06)
    path("me/", MyProfileView.as_view(), name="my-profile"),
    # JWT (HU-05 / Sprint 2)
    path("token/", TokenObtainPairView.as_view(), name="token-obtain-pair"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
]
