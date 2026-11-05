"""Seed `cancel-min-hours`, the minimum time to cancel an advisory (HU-28).

Same value as settings.ADVISORY_CANCEL_HOURS, the default advisories use when the
parameter is missing. A value the administrator already set is kept.
"""

from django.db import migrations


def seed(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    GeneralParameter.objects.get_or_create(
        code="cancel-min-hours",
        defaults={
            "value": "2",
            "data_type": "INTEGER",
            "description": (
                "Horas antes de una asesoría hasta las que el usuario puede cancelarla o "
                "reprogramarla (HU-14, HU-28)."
            ),
        },
    )


class Migration(migrations.Migration):
    dependencies = [("system_config", "0002_seed_permission_and_parameters")]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
