"""Parameters of the institutional e-mail (Configuración > Notificaciones y correo).

`email-sender-name` and `email-signature` start with a value; `email-reply-to` is created
by the administration when the library has a reply address. The logo is not a parameter:
the e-mails are plain text.
"""

from django.db import migrations

PARAMETERS = [
    (
        "email-sender-name",
        "Biblioteca UPC",
        "Nombre del remitente de los correos; la dirección es la del servidor de correo.",
    ),
    (
        "email-signature",
        "Biblioteca · Universidad Popular del Cesar",
        "Firma al final de cada correo. Vacía, el correo va sin firma.",
    ),
]


def apply(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    for code, value, description in PARAMETERS:
        GeneralParameter.objects.get_or_create(
            code=code,
            defaults={"value": value, "data_type": "STRING", "description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("system_config", "0006_training_max_participants")]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
