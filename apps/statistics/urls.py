from django.urls import path

from .views import ExportView, PowerBIExportView, SummaryView

app_name = "statistics"

# Routes are mounted under /api/v1/statistics/ (see config/urls.py).
urlpatterns = [
    path("summary/", SummaryView.as_view(), name="summary"),
    path("export/", ExportView.as_view(), name="export"),
    path("powerbi/", PowerBIExportView.as_view(), name="powerbi"),
]
