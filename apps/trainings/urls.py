from django.urls import path

from .views import (
    TrainingAcceptDateView,
    TrainingApproveView,
    TrainingAssignView,
    TrainingCancelView,
    TrainingCloseView,
    TrainingDeclineDateView,
    TrainingInboxView,
    TrainingLineListView,
    TrainingLineManageDetailView,
    TrainingLineManageListView,
    TrainingManageCancelView,
    TrainingManageDetailView,
    TrainingProposeDateView,
    TrainingRateView,
    TrainingRejectView,
    TrainingRequestListCreateView,
    TrainingResponsibleListView,
)

MANAGE_ACTIONS = [
    ("approve", TrainingApproveView),
    ("reject", TrainingRejectView),
    ("propose-date", TrainingProposeDateView),
    ("assign", TrainingAssignView),
    ("close", TrainingCloseView),
    ("cancel", TrainingManageCancelView),
]
OWN_ACTIONS = [
    ("accept-date", TrainingAcceptDateView),
    ("decline-date", TrainingDeclineDateView),
    ("cancel", TrainingCancelView),
]

app_name = "trainings"

# Routes are mounted under /api/v1/trainings/ (see config/urls.py).
urlpatterns = [
    path("requests/", TrainingRequestListCreateView.as_view(), name="request-list"),
    # Management by staff (HU-12)
    path("requests/manage/", TrainingInboxView.as_view(), name="request-inbox"),
    path(
        "requests/manage/responsibles/",
        TrainingResponsibleListView.as_view(),
        name="request-responsibles",
    ),
    path(
        "requests/manage/<int:pk>/",
        TrainingManageDetailView.as_view(),
        name="request-manage-detail",
    ),
    *[
        path(f"requests/manage/<int:pk>/{name}/", view.as_view(), name=f"request-manage-{name}")
        for name, view in MANAGE_ACTIONS
    ],
    # Answers of the requester (HU-12, CA4)
    *[
        path(f"requests/<int:pk>/{name}/", view.as_view(), name=f"request-{name}")
        for name, view in OWN_ACTIONS
    ],
    path("requests/<int:pk>/rate/", TrainingRateView.as_view(), name="request-rate"),
    # Training lines (HU-09)
    path("lines/", TrainingLineListView.as_view(), name="line-list"),
    path("lines/manage/", TrainingLineManageListView.as_view(), name="line-manage-list"),
    path(
        "lines/manage/<int:pk>/",
        TrainingLineManageDetailView.as_view(),
        name="line-manage-detail",
    ),
]
