from django.urls import path

from .views import (
    MyNotificationListView,
    MyNotificationReadAllView,
    MyNotificationReadView,
    NotificationTemplateDetailView,
    NotificationTemplateListView,
)

app_name = "notifications"

# Mounted under /api/v1/notifications/ (see config/urls.py).
urlpatterns = [
    # The user's bell
    path("me/", MyNotificationListView.as_view(), name="my-notification-list"),
    path("me/read-all/", MyNotificationReadAllView.as_view(), name="my-notification-read-all"),
    path("me/<int:pk>/read/", MyNotificationReadView.as_view(), name="my-notification-read"),
    # Texts of the automatic e-mails (RF-28 / HU-28)
    path("templates/", NotificationTemplateListView.as_view(), name="template-list"),
    path("templates/<int:pk>/", NotificationTemplateDetailView.as_view(), name="template-detail"),
]
