"""Seed `privacy-policy-version`, the personal data policy users accept (Ley 1581 de 2012).

Changing its value asks every user to accept the policy again. A value the administrator
already set is kept.
"""

from django.db import migrations


def seed(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    GeneralParameter.objects.get_or_create(
        code="privacy-policy-version",
        defaults={
            "value": "Acuerdo 019 de 2020",
            "data_type": "STRING",
            "description": (
                "Versión de la Política de Tratamiento y Protección de Datos Personales que "
                "aceptan los usuarios. Al cambiarla, todos deben aceptarla de nuevo."
            ),
        },
    )


class Migration(migrations.Migration):
    dependencies = [("system_config", "0003_seed_cancel_min_hours")]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
