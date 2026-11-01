"""The "request completed" event and the e-mail templates of training management (HU-12).

Besides {first_name}, {full_name}, {request_id} and {request_type}, training
templates get {training_line}, {desired_date}, {desired_time}, {proposed_date},
{proposed_time}, {reason} and {result}.

It only creates what is missing: templates the administrator already edited are kept.
"""

from django.db import migrations, models

SIGNATURE = "\n\nBiblioteca Universidad Popular del Cesar"

# (name, event_type, request_type, subject, body)
TEMPLATES = [
    (
        "Capacitación aprobada",
        "REQUEST_APPROVED",
        "TRAINING",
        "Tu capacitación en «{training_line}» fue aprobada",
        "Hola {first_name},\n\nTu solicitud de capacitación #{request_id} en «{training_line}» "
        "quedó aprobada para el {desired_date} a las {desired_time}." + SIGNATURE,
    ),
    (
        "Capacitación rechazada",
        "REQUEST_REJECTED",
        "TRAINING",
        "Tu solicitud de capacitación #{request_id} fue rechazada",
        "Hola {first_name},\n\nNo pudimos aprobar tu solicitud de capacitación #{request_id} en "
        "«{training_line}». Motivo: {reason}" + SIGNATURE,
    ),
    (
        "Capacitación con nueva fecha propuesta",
        "RESCHEDULE_PROPOSED",
        "TRAINING",
        "Te proponemos otra fecha para tu capacitación",
        "Hola {first_name},\n\nPara tu solicitud de capacitación #{request_id} en "
        "«{training_line}» te proponemos el {proposed_date} a las {proposed_time}. Ingresa a "
        "«Mis solicitudes» para aceptarla o rechazarla." + SIGNATURE,
    ),
    (
        "Capacitación finalizada",
        "REQUEST_COMPLETED",
        "TRAINING",
        "Tu capacitación en «{training_line}» quedó cerrada",
        "Hola {first_name},\n\nRegistramos la realización de tu capacitación #{request_id} en "
        "«{training_line}» y cerramos la solicitud. Gracias por usar los servicios de la "
        "Biblioteca." + SIGNATURE,
    ),
    (
        "Capacitación cancelada",
        "REQUEST_CANCELLED",
        "TRAINING",
        "Tu solicitud de capacitación #{request_id} fue cancelada",
        "Hola {first_name},\n\nCancelamos tu solicitud de capacitación #{request_id} en "
        "«{training_line}». Motivo: {reason}" + SIGNATURE,
    ),
]

EVENT_CHOICES = [
    ("REQUEST_CREATED", "Solicitud creada"),
    ("REQUEST_APPROVED", "Solicitud aprobada"),
    ("REQUEST_REJECTED", "Solicitud rechazada"),
    ("REQUEST_MODIFIED", "Solicitud modificada"),
    ("REQUEST_CANCELLED", "Solicitud cancelada"),
    ("REQUEST_COMPLETED", "Solicitud finalizada"),
    ("RESCHEDULE_PROPOSED", "Nueva fecha propuesta"),
    ("REMINDER", "Recordatorio previo"),
    ("LOAN_OVERDUE_USER", "Préstamo vencido (usuario)"),
    ("LOAN_OVERDUE_STAFF", "Préstamo vencido (responsable)"),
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
        ("notifications", "0004_seed_advisory_and_tablet_templates"),
    ]

    operations = [
        migrations.AlterField(
            model_name="notification",
            name="event_type",
            field=models.CharField(
                blank=True, choices=EVENT_CHOICES, max_length=30, verbose_name="evento"
            ),
        ),
        migrations.AlterField(
            model_name="notificationtemplate",
            name="event_type",
            field=models.CharField(choices=EVENT_CHOICES, max_length=30, verbose_name="evento"),
        ),
        # Reverse does nothing: templates may already have been edited or used.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
