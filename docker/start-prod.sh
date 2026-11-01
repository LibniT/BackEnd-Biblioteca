#!/bin/sh
# Production entrypoint: apply migrations and start Gunicorn.
# WEB_CONCURRENCY sets the number of workers (default 3); PORT, the port (default 8000).
set -e
python manage.py migrate --noinput
exec gunicorn config.wsgi:application \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-3}" \
    --access-logfile - \
    --timeout 60
