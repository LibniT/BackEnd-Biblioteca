#!/bin/sh
# Development entrypoint: apply migrations and start the dev server.
set -e
python manage.py migrate --noinput
exec python manage.py runserver 0.0.0.0:8000
