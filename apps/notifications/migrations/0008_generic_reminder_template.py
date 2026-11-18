"""A reminder for every service with a date (decision 4: 3 days and 1 day before).

Until now only space reservations had a REMINDER template; advisories and trainings get
this generic one. It is created only if missing, so an edited one is kept.
"""

from django.db import migrations

TEMPLATE = {
    "name": "Recordatorio",
    "event_type": "REMINDER",
    "request_type": "",
    "subject": "Recordatorio: {title} el {date}",
    "body": (
        "Hola {first_name},\n\nTe recordamos tu {title} el {date} a las {start_time} "
        "(solicitud #{request_id}). Si no puedes asistir, cancélala a tiempo desde "
        "«Mis solicitudes».\n\nBiblioteca Universidad Popular del Cesar"
    ),
}


def seed(apps, schema_editor):
    NotificationTemplate = apps.get_model("notifications", "NotificationTemplate")
    templates = NotificationTemplate.objects
    if not (
        templates.filter(event_type="REMINDER", request_type="").exists()
        or templates.filter(name=TEMPLATE["name"]).exists()
    ):
        templates.create(**TEMPLATE)


class Migration(migrations.Migration):
    dependencies = [("notifications", "0007_notification_not_sent")]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
