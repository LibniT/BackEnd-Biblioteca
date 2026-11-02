from django.urls import path

from .views import (
    AvailabilityView,
    DeliverView,
    IncidentListView,
    LoanCancelView,
    LoanListView,
    ReturnView,
    StaffLoanCancelView,
    StaffLoanDetailView,
    StaffLoanListView,
    TabletManageDetailView,
    TabletManageListView,
)

app_name = "tablets"

# Mounted under /api/v1/tablets/ (see config/urls.py).
urlpatterns = [
    # Request (HU-22)
    path("availability/", AvailabilityView.as_view(), name="availability"),
    path("loans/", LoanListView.as_view(), name="loan-list"),
    path("loans/<int:pk>/cancel/", LoanCancelView.as_view(), name="loan-cancel"),
    # Inventory (HU-21)
    path("manage/", TabletManageListView.as_view(), name="manage-tablet-list"),
    path("manage/<int:pk>/", TabletManageDetailView.as_view(), name="manage-tablet-detail"),
    # Delivery and return (HU-23)
    path("manage/loans/", StaffLoanListView.as_view(), name="manage-loan-list"),
    path("manage/loans/<int:pk>/", StaffLoanDetailView.as_view(), name="manage-loan-detail"),
    path("manage/loans/<int:pk>/deliver/", DeliverView.as_view(), name="manage-loan-deliver"),
    path("manage/loans/<int:pk>/return/", ReturnView.as_view(), name="manage-loan-return"),
    path("manage/loans/<int:pk>/cancel/", StaffLoanCancelView.as_view(), name="manage-loan-cancel"),
    # Incidents (HU-24)
    path("incidents/", IncidentListView.as_view(), name="incident-list"),
]
