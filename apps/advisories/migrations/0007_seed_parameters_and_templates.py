"""Parameters and e-mail texts of the new advisory flow (answers 1.1, decision 2).

- `advisory-duration-minutes` = 60: length of an appointment when the librarian approves
  it without an end time. `advisory-max-group` = 5: people per advisory (a «grupo pequeño»).
- The ADVISORY templates seeded by notifications.0004 spoke of a booked appointment. If
  the administrator has not edited them, they now say the request waits for approval,
  that it was approved (with the link of a virtual session) or rescheduled.
"""

from django.db import migrations

SIGNATURE = "\n\nBiblioteca Universidad Popular del Cesar"
OLD_CREATED_SUBJECT = "Tu asesoría de {topic} quedó agendada"
OLD_MODIFIED_SUBJECT = "Tu asesoría de {topic} fue reprogramada"
OLD_CANCELLED_SUBJECT = "Tu asesoría de {topic} fue cancelada"

PARAMETERS = [
    (
        "advisory-duration-minutes",
        "60",
        "Duración en minutos de una asesoría cuando se aprueba sin hora de fin.",
    ),
    ("advisory-max-group", "5", "Máximo de personas por asesoría (grupo pequeño)."),
]

# (event, subject the seed used, new subject, new body)
TEMPLATES = [
    (
        "REQUEST_CREATED",
        OLD_CREATED_SUBJECT,
        "Recibimos tu solicitud de asesoría de {topic}",
        "Hola {first_name},\n\nRecibimos tu solicitud de asesoría de {topic} para el {date} a "
        "las {start_time} (solicitud #{request_id}). Te avisaremos cuando la Biblioteca la "
        "apruebe y confirme la fecha." + SIGNATURE,
    ),
    (
        "REQUEST_MODIFIED",
        OLD_MODIFIED_SUBJECT,
        "Reprogramaste tu asesoría de {topic}",
        "Hola {first_name},\n\nRegistramos la reprogramación de tu asesoría de {topic} para el "
        "{date} a las {start_time} (solicitud #{request_id}). La solicitud anterior quedó "
        "cancelada y la nueva debe aprobarse de nuevo." + SIGNATURE,
    ),
    (
        "REQUEST_CANCELLED",
        OLD_CANCELLED_SUBJECT,
        "Tu asesoría de {topic} fue cancelada",
        "Hola {first_name},\n\nCancelamos tu asesoría de {topic} del {date} a las "
        "{start_time} (solicitud #{request_id}). {reason}" + SIGNATURE,
    ),
]
APPROVED = (
    "Asesoría aprobada",
    "REQUEST_APPROVED",
    "Tu asesoría de {topic} fue aprobada",
    "Hola {first_name},\n\nTu asesoría de {topic} quedó para el {date} de {start_time} a "
    "{end_time} con {facilitator} ({modality}). {virtual_link}\n\nSi no puedes asistir, "
    "cancélala hasta {cancel_hours} horas antes (solicitud #{request_id})." + SIGNATURE,
)


def seed(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    NotificationTemplate = apps.get_model("notifications", "NotificationTemplate")
    for code, value, description in PARAMETERS:
        GeneralParameter.objects.get_or_create(
            code=code,
            defaults={"value": value, "data_type": "INTEGER", "description": description},
        )
    for event, old_subject, subject, body in TEMPLATES:
        NotificationTemplate.objects.filter(
            event_type=event, request_type="ADVISORY", subject=old_subject
        ).update(subject=subject, body=body)
    name, event, subject, body = APPROVED
    templates = NotificationTemplate.objects
    if not (
        templates.filter(event_type=event, request_type="ADVISORY").exists()
        or templates.filter(name=name).exists()
    ):
        templates.create(
            name=name, event_type=event, request_type="ADVISORY", subject=subject, body=body
        )


class Migration(migrations.Migration):
    dependencies = [
        ("advisories", "0006_remove_schedules_and_slots"),
        ("notifications", "0007_notification_not_sent"),
        ("system_config", "0005_common_deadlines"),
    ]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
