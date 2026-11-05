#!/bin/sh
# Local scheduler: runs the periodic jobs every JOBS_INTERVAL seconds (default 900 = 15 min)
# while `docker compose up` is running. In a server, use cron or Celery beat instead
# (README > Despliegue); run only one scheduler per database.
#
# Every job can run again safely: reminders go out once per reservation, an overdue
# loan is marked once, a closed request is not touched again and an e-mail that was
# already sent is not retried.

INTERVAL="${JOBS_INTERVAL:-900}"

# The web container applies the migrations; wait until they are in place.
until python manage.py migrate --check >/dev/null 2>&1; do
    echo "jobs: esperando las migraciones..."
    sleep 5
done

while true; do
    echo "jobs: $(date -u '+%Y-%m-%d %H:%M:%S') UTC"
    # A failing job is logged and the loop goes on with the next one.
    python manage.py check_overdue_loans || echo "jobs: check_overdue_loans falló"
    python manage.py send_reminders || echo "jobs: send_reminders falló"
    python manage.py close_past_requests || echo "jobs: close_past_requests falló"
    python manage.py retry_failed_notifications || echo "jobs: retry_failed_notifications falló"
    sleep "$INTERVAL"
done
