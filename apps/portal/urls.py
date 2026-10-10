from django.urls import path

from .views import KohaOpacView, ServiceDetailView, ServiceListView

app_name = "portal"

# Mounted under /api/v1/portal/
urlpatterns = [
    path("services/", ServiceListView.as_view(), name="service-list"),
    path("services/<slug:slug>/", ServiceDetailView.as_view(), name="service-detail"),
    path("koha-opac/", KohaOpacView.as_view(), name="koha-opac"),
]
