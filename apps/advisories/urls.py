from django.urls import path

from .views import (
    AgendaAppointmentView,
    AgendaRecordView,
    AgendaView,
    AppointmentCancelView,
    AppointmentListView,
    AppointmentRescheduleView,
    ExceptionDetailView,
    ExceptionListView,
    ScheduleManageDetailView,
    ScheduleManageListView,
    TopicListView,
    TopicManageDetailView,
    TopicManageListView,
    TopicSlotsView,
)

app_name = "advisories"

# Mounted under /api/v1/advisories/ (see config/urls.py).
urlpatterns = [
    # Booking (HU-14)
    path("topics/", TopicListView.as_view(), name="topic-list"),
    path("topics/<int:pk>/slots/", TopicSlotsView.as_view(), name="topic-slots"),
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
    # Configuration (HU-13)
    path("manage/topics/", TopicManageListView.as_view(), name="manage-topic-list"),
    path("manage/topics/<int:pk>/", TopicManageDetailView.as_view(), name="manage-topic-detail"),
    path("manage/schedules/", ScheduleManageListView.as_view(), name="manage-schedule-list"),
    path(
        "manage/schedules/<int:pk>/",
        ScheduleManageDetailView.as_view(),
        name="manage-schedule-detail",
    ),
    path(
        "manage/schedules/<int:schedule_pk>/exceptions/",
        ExceptionListView.as_view(),
        name="manage-exception-list",
    ),
    path(
        "manage/schedules/<int:schedule_pk>/exceptions/<int:pk>/",
        ExceptionDetailView.as_view(),
        name="manage-exception-detail",
    ),
]
