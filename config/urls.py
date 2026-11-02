from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

# Every module is mounted here from day one, so nobody needs to edit this
# file in their first PR. Add routes inside apps/<module>/urls.py.
api_v1 = [
    path("", include("apps.core.urls")),
    path("portal/", include("apps.portal.urls")),
    path("trainings/", include("apps.trainings.urls")),
    path("advisories/", include("apps.advisories.urls")),
    path("spaces/", include("apps.spaces.urls")),
    path("tablets/", include("apps.tablets.urls")),
    path("statistics/", include("apps.statistics.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("config/", include("apps.system_config.urls")),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include(api_v1)),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]

# Uploaded files (space photos) in development. static() adds nothing when DEBUG is off:
# production needs its own storage for them (see README > Despliegue).
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

admin.site.site_header = "Administración Biblioteca CRAI UPC"
admin.site.site_title = "Biblioteca CRAI UPC"
