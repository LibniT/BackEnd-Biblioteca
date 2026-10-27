"""Seed the e-mail templates of advisories (HU-14) and tablet loans (HU-22, HU-24).

They reuse the generic events with a request type, as 0003 does for trainings: a
template for a request type wins over the generic one. Besides {first_name},
{full_name}, {request_id} and {request_type}, each gets the variables its module passes:

- Advisories: {topic}, {facilitator}, {date}, {start_time}, {end_time}, {cancel_hours}.
- Tablet loans: {tablet}, {date}, {start_time}, {end_time}; overdue ones also {due},
  and the staff one {requester_name} and {requester_email}.

It only creates what is missing: templates the administrator already edited are kept.
"""

from django.db import migrations

SIGNATURE = "\n\nBiblioteca Universidad Popular del Cesar"

# (name, event_type, request_type, subject, body)
TEMPLATES = [
    (
        "Asesoría agendada",
        "REQUEST_CREATED",
        "ADVISORY",
        "Tu asesoría de {topic} quedó agendada",
        "Hola {first_name},\n\nAgendamos tu asesoría de {topic} con {facilitator} el {date} "
        "de {start_time} a {end_time} (cita #{request_id}). Si no puedes asistir, "
        "cancélala hasta {cancel_hours} horas antes." + SIGNATURE,
    ),
    (
        "Asesoría cancelada",
        "REQUEST_CANCELLED",
        "ADVISORY",
        "Tu asesoría de {topic} fue cancelada",
        "Hola {first_name},\n\nCancelamos tu asesoría de {topic} del {date} a las "
        "{start_time} (cita #{request_id}). El cupo quedó libre para otra persona." + SIGNATURE,
    ),
    (
        "Asesoría reprogramada",
        "REQUEST_MODIFIED",
        "ADVISORY",
        "Tu asesoría de {topic} fue reprogramada",
        "Hola {first_name},\n\nTu asesoría de {topic} con {facilitator} quedó para el {date} "
        "de {start_time} a {end_time} (cita #{request_id})." + SIGNATURE,
    ),
    (
        "Préstamo de tablet reservado",
        "REQUEST_CREATED",
        "TABLET_LOAN",
        "Reservamos una tablet para el {date}",
        "Hola {first_name},\n\nReservamos la tablet {tablet} para el {date} de {start_time} a "
        "{end_time} (préstamo #{request_id}). Recógela en la Biblioteca y devuélvela antes de "
        "las {end_time}." + SIGNATURE,
    ),
    (
        "Préstamo de tablet vencido (usuario)",
        "LOAN_OVERDUE_USER",
        "TABLET_LOAN",
        "Tu préstamo de tablet está vencido",
        "Hola {first_name},\n\nEl préstamo #{request_id} de la tablet {tablet} venció el {due}. "
        "Devuélvela en la Biblioteca lo antes posible." + SIGNATURE,
    ),
    (
        "Préstamo de tablet vencido (responsable)",
        "LOAN_OVERDUE_STAFF",
        "TABLET_LOAN",
        "Préstamo de tablet vencido: {tablet}",
        "Hola {first_name},\n\nEl préstamo #{request_id} de la tablet {tablet} a "
        "{requester_name} ({requester_email}) venció el {due} y no se ha devuelto." + SIGNATURE,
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
        ("notifications", "0003_seed_email_templates"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
