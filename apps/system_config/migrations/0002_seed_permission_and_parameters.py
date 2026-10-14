"""Seed the permission to manage the general parameters and the known parameters
(RF-28 / HU-28).

- Gives `system_config.manage_parameters` to the Administrador role created by core.0002.
- Creates the parameters the modules already read, with the same value they use by
  default, so the administrator sees and can change them (e.g. minimum notice times).

It only creates what is missing: values the administrator already changed are kept.
"""

from django.db import migrations

PERMISSIONS = [
    (
        "system_config.manage_parameters",
        "Gestionar parámetros generales",
        "Permite configurar periodos académicos, días festivos, horarios de atención y "
        "parámetros generales del sistema (HU-28).",
    ),
]

ROLE_PERMISSIONS = [
    ("Administrador", "system_config.manage_parameters"),
]

# (code, value, data_type, description). Keep each value equal to the default the
# module uses when the parameter is missing.
GENERAL_PARAMETERS = [
    (
        "training-min-notice-days",
        "1",
        "INTEGER",
        "Días mínimos de anticipación para solicitar una capacitación (HU-10).",
    ),
]


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")

    for code, name, description in PERMISSIONS:
        Permission.objects.get_or_create(
            code=code, defaults={"name": name, "description": description}
        )
    for role_name, code in ROLE_PERMISSIONS:
        RolePermission.objects.get_or_create(
            role=Role.objects.get(name=role_name),
            permission=Permission.objects.get(code=code),
        )
    for code, value, data_type, description in GENERAL_PARAMETERS:
        GeneralParameter.objects.get_or_create(
            code=code,
            defaults={"value": value, "data_type": data_type, "description": description},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("system_config", "0001_initial"),
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete permissions or values in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
