from django.urls import path

from .views import ServiceDetailView, ServiceListView

app_name = "portal"

# Mounted under /api/v1/portal/
urlpatterns = [
    path("services/", ServiceListView.as_view(), name="service-list"),
    path("services/<slug:slug>/", ServiceDetailView.as_view(), name="service-detail"),
]
