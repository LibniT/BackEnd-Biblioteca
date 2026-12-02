"""
Django settings for the UPC library backend.

Every value that changes between machines (passwords, database, debug)
comes from environment variables / the .env file. See .env.example.
"""

from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CORS_ALLOWED_ORIGINS=(list, []),
    CSRF_TRUSTED_ORIGINS=(list, []),
    DB_CONN_MAX_AGE=(int, 60),
    KOHA_OPAC_URL=(str, ""),
    KOHA_STAFF_URL=(str, ""),
    KOHA_OPAC_CHECK=(bool, True),
    EMAIL_BACKEND=(str, "django.core.mail.backends.console.EmailBackend"),
    EMAIL_HOST=(str, "localhost"),
    EMAIL_PORT=(int, 587),
    EMAIL_HOST_USER=(str, ""),
    EMAIL_HOST_PASSWORD=(str, ""),
    EMAIL_USE_TLS=(bool, True),
    DEFAULT_FROM_EMAIL=(str, "Biblioteca UPC <no-reply@localhost>"),
    POWERBI_HMAC_KEY=(str, ""),
)
environ.Env.read_env(BASE_DIR / ".env")

# --- Core -------------------------------------------------------------------

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    # Only for its Spanish messages (it has no models).
    "rest_framework_simplejwt",
]

# One app per module of the system (see README > Estructura).
LOCAL_APPS = [
    "apps.core",
    "apps.portal",
    "apps.trainings",
    "apps.advisories",
    "apps.spaces",
    "apps.tablets",
    "apps.statistics",
    "apps.notifications",
    "apps.system_config",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- Database ---------------------------------------------------------------
# Local development: PostgreSQL in Docker (service "db").
# Shared / production: Supabase. Only DATABASE_URL changes.

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["CONN_MAX_AGE"] = env("DB_CONN_MAX_AGE")
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

AUTH_USER_MODEL = "core.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- Internationalization ---------------------------------------------------

LANGUAGE_CODE = "es-co"
TIME_ZONE = "America/Bogota"
USE_I18N = True
USE_TZ = True

# --- Static files -----------------------------------------------------------

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# --- Django REST Framework --------------------------------------------------
# Everything requires authentication by default.
# Public endpoints must declare permission_classes = [AllowAny] explicitly.

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "config.pagination.StandardPagination",
    # Only the views that set throttle_scope are limited (login and token refresh).
    # shortcut: the default cache lives in each process, so with N Gunicorn workers the
    # real limit is N times this; point CACHES at Redis if that matters.
    "DEFAULT_THROTTLE_RATES": {"auth": "10/min"},
}

SPECTACULAR_SETTINGS = {
    "TITLE": "API Biblioteca UPC",
    "DESCRIPTION": "Backend del Sistema de Gestión de Servicios de la Biblioteca (UPC).",
    "VERSION": "2.3.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    # Several models have a `status` field with different choices; name each enum.
    "ENUM_NAME_OVERRIDES": {
        "SpaceStatusEnum": "apps.spaces.models.SpaceStatus",
        "DayOfWeekEnum": "apps.core.models.DayOfWeek",
        "RequestStatusEnum": "apps.core.models.RequestStatus",
        "RejectReasonCategoryEnum": "apps.core.serializers.reject_category_choices",
        "StaffCancelReasonCategoryEnum": "apps.core.serializers.staff_cancel_category_choices",
        "TabletCancelReasonCategoryEnum": "apps.core.serializers.tablet_cancel_category_choices",
        "RequestTypeEnum": "apps.core.models.RequestType",
        "ModalityEnum": "apps.core.models.Modality",
        "AdvisoryModalityEnum": "apps.advisories.serializers.ADVISORY_MODALITIES",
    },
}

# --- CORS (the frontend is built by another team) ----------------------------

CORS_ALLOWED_ORIGINS = env("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS = True
# The web reads the downloaded file's name from here (exports and Power BI ZIP).
CORS_EXPOSE_HEADERS = ["Content-Disposition"]

# --- Integrations -----------------------------------------------------------
# Public catalog (OPAC) of Koha. Empty = not configured: the portal reports the
# catalog as unavailable instead of failing (HU-02).

KOHA_OPAC_URL = env("KOHA_OPAC_URL")
# False: do not check from the server whether the OPAC answers (the university may block
# or delay foreign servers such as Render's); a configured URL counts as available.
KOHA_OPAC_CHECK = env("KOHA_OPAC_CHECK")
# Key of Usuario_Anonimo in the Power BI export (HMAC-SHA256 of the user id). Empty = the
# export answers 503. Never rotate it without telling the data team: every id would change.
POWERBI_HMAC_KEY = env("POWERBI_HMAC_KEY")

# Staff interface of Koha (answer 1.5: the library staff log in there). Empty = not shown.
KOHA_STAFF_URL = env("KOHA_STAFF_URL")

# --- E-mail (HU-27) -----------------------------------------------------------
# Console backend by default: in development the e-mails are printed in the log.

EMAIL_BACKEND = env("EMAIL_BACKEND")
EMAIL_HOST = env("EMAIL_HOST")
EMAIL_PORT = env("EMAIL_PORT")
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = env("EMAIL_USE_TLS")
# Seconds per attempt: caps how long a dead SMTP server blocks the request
# (up to 3 attempts x EMAIL_TIMEOUT, see notifications.services.MAX_ATTEMPTS).
EMAIL_TIMEOUT = 5
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL")

# --- Logging ----------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}

# --- JWT (djangorestframework-simplejwt) ------------------------------------
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": False,
    "TOKEN_OBTAIN_SERIALIZER": "apps.core.serializers_token.CustomTokenObtainPairSerializer",
    "TOKEN_REFRESH_SERIALIZER": "apps.core.serializers_token.CustomTokenRefreshSerializer",
}
