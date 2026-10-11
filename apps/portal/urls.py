from django.urls import path

from .views import (
    ContentDetailView,
    ContentHideView,
    ContentListView,
    ContentManageDetailView,
    ContentManageListView,
    ContentPublishView,
    ContentReorderView,
    KohaOpacView,
    ServiceDetailView,
    ServiceListView,
)

app_name = "portal"

# Mounted under /api/v1/portal/
urlpatterns = [
    path("services/", ServiceListView.as_view(), name="service-list"),
    path("services/<slug:slug>/", ServiceDetailView.as_view(), name="service-detail"),
    path("koha-opac/", KohaOpacView.as_view(), name="koha-opac"),
    path("contents/", ContentListView.as_view(), name="content-list"),
    path("contents/<slug:slug>/", ContentDetailView.as_view(), name="content-detail"),
    path("manage/contents/", ContentManageListView.as_view(), name="manage-content-list"),
    # reorder/ goes before <slug:slug>/ so "reorder" is never taken as a slug.
    path("manage/contents/reorder/", ContentReorderView.as_view(), name="manage-content-reorder"),
    path(
        "manage/contents/<slug:slug>/",
        ContentManageDetailView.as_view(),
        name="manage-content-detail",
    ),
    path(
        "manage/contents/<slug:slug>/publish/",
        ContentPublishView.as_view(),
        name="manage-content-publish",
    ),
    path(
        "manage/contents/<slug:slug>/hide/",
        ContentHideView.as_view(),
        name="manage-content-hide",
    ),
]
