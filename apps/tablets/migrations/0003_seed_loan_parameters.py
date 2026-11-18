"""Tablet loans by the hour (answer 1.8 and proposal F15 of the audit).

They replace the fixed 2-hour blocks of settings.TABLET_LOAN_SLOTS. A value the
administrator already set is kept.
"""

from django.db import migrations

PARAMETERS = [
    ("tablet-loan-hours", "3", "Duración por defecto de un préstamo de tablet, en horas."),
    ("tablet-max-loan-hours", "4", "Duración máxima de un préstamo de tablet, en horas."),
    (
        "tablet-max-days-ahead",
        "7",
        "Días de anticipación máximos para apartar una tablet (desde el mismo día).",
    ),
    (
        "tablet-pickup-minutes",
        "60",
        "Minutos después de la hora de inicio tras los que se libera una tablet no recogida.",
    ),
]


def seed(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    for code, value, description in PARAMETERS:
        GeneralParameter.objects.get_or_create(
            code=code,
            defaults={"value": value, "data_type": "INTEGER", "description": description},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("tablets", "0002_loans_iteration3"),
        ("system_config", "0005_common_deadlines"),
    ]

    # Reverse does nothing: unapplying must never delete a value in use.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
