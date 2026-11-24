"""`training-max-participants` = 25: the training lines are for groups of 20 to 25 people.

With more people the requester splits the group into two requests.
"""

from django.db import migrations


def apply(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    GeneralParameter.objects.get_or_create(
        code="training-max-participants",
        defaults={
            "value": "25",
            "data_type": "INTEGER",
            "description": "Máximo de participantes en una solicitud de capacitación.",
        },
    )


class Migration(migrations.Migration):
    dependencies = [("system_config", "0005_common_deadlines")]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
