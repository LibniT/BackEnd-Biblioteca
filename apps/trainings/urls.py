from django.urls import path

from .views import (
    TrainingLineListView,
    TrainingLineManageDetailView,
    TrainingLineManageListView,
    TrainingRequestListCreateView,
)

app_name = "trainings"

# Routes are mounted under /api/v1/trainings/ (see config/urls.py).
urlpatterns = [
    path("requests/", TrainingRequestListCreateView.as_view(), name="request-list"),
    # Training lines (HU-09)
    path("lines/", TrainingLineListView.as_view(), name="line-list"),
    path("lines/manage/", TrainingLineManageListView.as_view(), name="line-manage-list"),
    path(
        "lines/manage/<int:pk>/",
        TrainingLineManageDetailView.as_view(),
        name="line-manage-detail",
    ),
]
