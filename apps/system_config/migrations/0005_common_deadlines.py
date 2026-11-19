"""Same deadlines for spaces, advisories and trainings (table 2.5 of the librarian's answers).

- `min-notice-days` = 3: days in advance to request. Replaces `training-min-notice-days`.
- `cancel-min-hours` = 24: the requester cancels until 1 day before. It now applies to the
  three services; a value the administrator already changed (not the seeded 2) is kept.
"""

from django.db import migrations


def apply(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    GeneralParameter.objects.get_or_create(
        code="min-notice-days",
        defaults={
            "value": "3",
            "data_type": "INTEGER",
            "description": (
                "Días mínimos de anticipación para solicitar una reserva de espacio, una "
                "asesoría o una capacitación."
            ),
        },
    )
    GeneralParameter.objects.filter(code="training-min-notice-days").delete()
    GeneralParameter.objects.filter(code="cancel-min-hours", value="2").update(value="24")
    GeneralParameter.objects.filter(code="cancel-min-hours").update(
        description=(
            "Horas antes del servicio hasta las que el usuario puede cancelar o reprogramar una "
            "reserva de espacio, una asesoría o una capacitación."
        )
    )


class Migration(migrations.Migration):
    dependencies = [("system_config", "0004_seed_privacy_policy_version")]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
