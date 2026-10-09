from django.urls import path

from .views import TrainingRequestListCreateView

app_name = "trainings"

# Routes are mounted under /api/v1/trainings/ (see config/urls.py).
urlpatterns = [
    path("requests/", TrainingRequestListCreateView.as_view(), name="request-list"),
]
