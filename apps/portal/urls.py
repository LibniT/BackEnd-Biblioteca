from django.urls import path

from .views import (
    ContentDetailView,
    ContentHideView,
    ContentListView,
    ContentManageDetailView,
    ContentManageListView,
    ContentPublishView,
    ContentReorderView,
    GuideDetailView,
    GuideListView,
    GuideManageDetailView,
    GuideManageListView,
    HomePhotoListView,
    HomePhotoManageDetailView,
    HomePhotoManageListView,
    HomePhotoReorderView,
    KohaOpacView,
    RepositoryStatusView,
    ResourceCategoryManageDetailView,
    ResourceCategoryManageListView,
    ResourceListView,
    ResourceManageDetailView,
    ResourceManageListView,
    SelfArchiveView,
    ServiceCategoryManageListView,
    ServiceDetailView,
    ServiceListView,
    ServiceManageDetailView,
    ServiceManageListView,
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
    # Services: administration (HU-01)
    path(
        "manage/service-categories/",
        ServiceCategoryManageListView.as_view(),
        name="manage-service-category-list",
    ),
    path("manage/services/", ServiceManageListView.as_view(), name="manage-service-list"),
    path(
        "manage/services/<slug:slug>/",
        ServiceManageDetailView.as_view(),
        name="manage-service-detail",
    ),
    # Library guides (HU-29)
    path("guides/", GuideListView.as_view(), name="guide-list"),
    path("guides/<int:pk>/", GuideDetailView.as_view(), name="guide-detail"),
    path("manage/guides/", GuideManageListView.as_view(), name="manage-guide-list"),
    path("manage/guides/<int:pk>/", GuideManageDetailView.as_view(), name="manage-guide-detail"),
    # Photos of the home screen (#290)
    path("home-photos/", HomePhotoListView.as_view(), name="home-photo-list"),
    path("manage/home-photos/", HomePhotoManageListView.as_view(), name="manage-home-photo-list"),
    path(
        "manage/home-photos/reorder/",
        HomePhotoReorderView.as_view(),
        name="manage-home-photo-reorder",
    ),
    path(
        "manage/home-photos/<int:pk>/",
        HomePhotoManageDetailView.as_view(),
        name="manage-home-photo-detail",
    ),
]
