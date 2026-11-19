from django.urls import path

from .views import (
    AgendaAppointmentView,
    AgendaRecordView,
    AgendaView,
    AppointmentCancelView,
    AppointmentListView,
    AppointmentRateView,
    AppointmentRescheduleView,
    ApproveView,
    InboxView,
    ManageCancelView,
    ManageDetailView,
    RejectView,
    TopicListView,
    TopicManageDetailView,
    TopicManageListView,
)

app_name = "advisories"

# Mounted under /api/v1/advisories/ (see config/urls.py).
urlpatterns = [
    # Requests (HU-14)
    path("topics/", TopicListView.as_view(), name="topic-list"),
    path("appointments/", AppointmentListView.as_view(), name="appointment-list"),
    path(
        "appointments/<int:pk>/cancel/",
        AppointmentCancelView.as_view(),
        name="appointment-cancel",
    ),
    path(
        "appointments/<int:pk>/reschedule/",
        AppointmentRescheduleView.as_view(),
        name="appointment-reschedule",
    ),
    path(
        "appointments/<int:pk>/rate/",
        AppointmentRateView.as_view(),
        name="appointment-rate",
    ),
    # Approval by the librarian
    path("manage/appointments/", InboxView.as_view(), name="manage-appointment-list"),
    path(
        "manage/appointments/<int:pk>/",
        ManageDetailView.as_view(),
        name="manage-appointment-detail",
    ),
    path(
        "manage/appointments/<int:pk>/approve/",
        ApproveView.as_view(),
        name="manage-appointment-approve",
    ),
    path(
        "manage/appointments/<int:pk>/reject/",
        RejectView.as_view(),
        name="manage-appointment-reject",
    ),
    path(
        "manage/appointments/<int:pk>/cancel/",
        ManageCancelView.as_view(),
        name="manage-appointment-cancel",
    ),
    # Facilitator agenda (HU-15)
    path("agenda/", AgendaView.as_view(), name="agenda"),
    path(
        "agenda/appointments/<int:pk>/",
        AgendaAppointmentView.as_view(),
        name="agenda-appointment",
    ),
    path(
        "agenda/appointments/<int:pk>/record/",
        AgendaRecordView.as_view(),
        name="agenda-record",
    ),
    # Topics (HU-13)
    path("manage/topics/", TopicManageListView.as_view(), name="manage-topic-list"),
    path("manage/topics/<int:pk>/", TopicManageDetailView.as_view(), name="manage-topic-detail"),
]
