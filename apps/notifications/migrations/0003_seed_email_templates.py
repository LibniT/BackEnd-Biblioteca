"""Seed the e-mail templates of HU-27 (RF-27).

Generic templates (empty request type) apply to every service; a template for a
request type wins over them. Every template gets {first_name}, {full_name},
{request_id} and {request_type}; the reminder and the training ones also get the
variables their module passes.

It only creates what is missing: templates the administrator already edited are kept.
"""

from django.db import migrations

SIGNATURE = "\n\nBiblioteca Universidad Popular del Cesar"

# (name, event_type, request_type, subject, body)
TEMPLATES = [
    (
        "Solicitud creada",
        "REQUEST_CREATED",
        "",
        "Recibimos tu solicitud #{request_id}",
        "Hola {first_name},\n\nRegistramos tu solicitud #{request_id} ({request_type}). "
        "Su estado es Pendiente: te avisaremos cuando el personal de la Biblioteca la "
        "revise." + SIGNATURE,
    ),
    (
        "Solicitud aprobada",
        "REQUEST_APPROVED",
        "",
        "Tu solicitud #{request_id} fue aprobada",
        "Hola {first_name},\n\nTu solicitud #{request_id} ({request_type}) fue aprobada."
        + SIGNATURE,
    ),
    (
        "Solicitud rechazada",
        "REQUEST_REJECTED",
        "",
        "Tu solicitud #{request_id} fue rechazada",
        "Hola {first_name},\n\nTu solicitud #{request_id} ({request_type}) fue rechazada. "
        "Si tienes dudas, comunícate con la Biblioteca." + SIGNATURE,
    ),
    (
        "Solicitud modificada",
        "REQUEST_MODIFIED",
        "",
        "Tu solicitud #{request_id} fue modificada",
        "Hola {first_name},\n\nTu solicitud #{request_id} ({request_type}) fue modificada. "
        "Revisa los nuevos datos en el sistema." + SIGNATURE,
    ),
    (
        "Solicitud cancelada",
        "REQUEST_CANCELLED",
        "",
        "Tu solicitud #{request_id} fue cancelada",
        "Hola {first_name},\n\nTu solicitud #{request_id} ({request_type}) fue cancelada."
        + SIGNATURE,
    ),
    (
        "Recordatorio de reserva",
        "REMINDER",
        "SPACE_RESERVATION",
        "Recordatorio: tu reserva de {space} es el {date}",
        "Hola {first_name},\n\nTe recordamos tu reserva de {space} el {date} de "
        "{start_time} a {end_time} (solicitud #{request_id})." + SIGNATURE,
    ),
    (
        "Capacitación creada",
        "REQUEST_CREATED",
        "TRAINING",
        "Recibimos tu solicitud de capacitación",
        "Hola {first_name},\n\nRegistramos tu solicitud de capacitación en «{training_line}» "
        "para el {desired_date} a las {desired_time}. Su estado es Pendiente: te "
        "avisaremos cuando el personal de la Biblioteca la revise." + SIGNATURE,
    ),
]


def seed(apps, schema_editor):
    NotificationTemplate = apps.get_model("notifications", "NotificationTemplate")
    templates = NotificationTemplate.objects
    for name, event_type, request_type, subject, body in TEMPLATES:
        # Both the name and the (event, type) pair are unique.
        if (
            templates.filter(event_type=event_type, request_type=request_type).exists()
            or templates.filter(name=name).exists()
        ):
            continue
        templates.create(
            name=name,
            event_type=event_type,
            request_type=request_type,
            subject=subject,
            body=body,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("notifications", "0002_notification_event_type"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
