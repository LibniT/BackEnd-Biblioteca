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
    RepositoryStatusView,
    ResourceCategoryManageDetailView,
    ResourceCategoryManageListView,
    ResourceListView,
    ResourceManageDetailView,
    ResourceManageListView,
    SelfArchiveView,
    ServiceDetailView,
    ServiceListView,
)

app_name = "portal"

# Mounted under /api/v1/portal/
urlpatterns = [
    path("services/", ServiceListView.as_view(), name="service-list"),
    path("services/<slug:slug>/", ServiceDetailView.as_view(), name="service-detail"),
    path("koha-opac/", KohaOpacView.as_view(), name="koha-opac"),
    path("self-archive/", SelfArchiveView.as_view(), name="self-archive"),
    path(
        "self-archive/repository-status/",
        RepositoryStatusView.as_view(),
        name="repository-status",
    ),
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
    # Academic resources (HU-03)
    path("resources/", ResourceListView.as_view(), name="resource-list"),
    path(
        "manage/resource-categories/",
        ResourceCategoryManageListView.as_view(),
        name="manage-resource-category-list",
    ),
    path(
        "manage/resource-categories/<int:pk>/",
        ResourceCategoryManageDetailView.as_view(),
        name="manage-resource-category-detail",
    ),
    path("manage/resources/", ResourceManageListView.as_view(), name="manage-resource-list"),
    path(
        "manage/resources/<int:pk>/",
        ResourceManageDetailView.as_view(),
        name="manage-resource-detail",
    ),
]
