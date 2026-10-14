from django.urls import path

from .views import NotificationTemplateDetailView, NotificationTemplateListView

app_name = "notifications"

# Mounted under /api/v1/notifications/ (see config/urls.py).
urlpatterns = [
    # Texts of the automatic e-mails (RF-28 / HU-28)
    path("templates/", NotificationTemplateListView.as_view(), name="template-list"),
    path("templates/<int:pk>/", NotificationTemplateDetailView.as_view(), name="template-detail"),
]
