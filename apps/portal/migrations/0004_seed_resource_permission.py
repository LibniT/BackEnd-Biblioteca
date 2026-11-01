"""Seed the permission to manage academic resources (RF-03 / HU-03).

Gives `portal.manage_resources` to the Administrador role created by core.0002. It
only creates what is missing, so running it on a database that already has the
permission is safe.
"""

from django.db import migrations

PERMISSIONS = [
    (
        "portal.manage_resources",
        "Gestionar recursos académicos",
        "Permite crear, editar, desactivar y eliminar las bases de datos suscritas y los "
        "recursos institucionales del portal, y sus categorías (HU-03).",
    ),
]

ROLE_PERMISSIONS = [
    ("Administrador", "portal.manage_resources"),
]


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    for code, name, description in PERMISSIONS:
        Permission.objects.get_or_create(
            code=code, defaults={"name": name, "description": description}
        )
    for role_name, code in ROLE_PERMISSIONS:
        RolePermission.objects.get_or_create(
            role=Role.objects.get(name=role_name),
            permission=Permission.objects.get(code=code),
        )


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0003_seed_content_permission"),
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
