"""Production settings (Release 1.0): the development settings plus HTTPS and static files.

Use it with DJANGO_SETTINGS_MODULE=config.settings_production. Every value that
changes between servers still comes from the environment (see .env.example):
SECRET_KEY, ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS, CORS_ALLOWED_ORIGINS, DATABASE_URL.
`python manage.py check --deploy` must report no issues.
"""

from . import settings as base

# Start from every development setting (UPPERCASE names), then override below.
globals().update({name: value for name, value in vars(base).items() if name.isupper()})
env = base.env

DEBUG = False

# --- HTTPS ------------------------------------------------------------------
# The server sits behind a proxy (Render, Railway, nginx) that terminates TLS and
# sends X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 365)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- Static files (admin and Swagger) served by WhiteNoise ------------------
MIDDLEWARE = [
    base.MIDDLEWARE[0],  # SecurityMiddleware goes first
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *base.MIDDLEWARE[1:],
]
STORAGES: dict[str, dict] = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# --- Uploaded files (photos, PDFs) in Supabase Storage -----------------------
# The server's disk is wiped on every deploy and Django does not serve MEDIA with
# DEBUG off, so uploads go to a public Supabase bucket through its S3 API.
if STORAGE_BUCKET := env("STORAGE_BUCKET", default=""):
    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": STORAGE_BUCKET,
            "endpoint_url": env("STORAGE_ENDPOINT_URL"),
            "access_key": env("STORAGE_ACCESS_KEY_ID"),
            "secret_key": env("STORAGE_SECRET_ACCESS_KEY"),
            "region_name": env("STORAGE_REGION", default="us-east-1"),
            "addressing_style": "path",
            "signature_version": "s3v4",
            # Public URLs (<ref>.supabase.co/storage/v1/object/public/<bucket>/...),
            # without signed query strings that expire.
            "custom_domain": env("STORAGE_PUBLIC_DOMAIN"),
            "querystring_auth": False,
            "file_overwrite": False,
        },
    }

# --- Logs to stdout, collected by the hosting platform ----------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}
