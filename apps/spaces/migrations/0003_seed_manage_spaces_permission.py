"""Seed the permission to manage the space catalog (HU-16) and give it to Administrador.

It only creates what is missing, so running it on a database that already has it is safe.
"""

from django.db import migrations

CODE = "spaces.manage_spaces"


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    permission, _ = Permission.objects.get_or_create(
        code=CODE,
        defaults={
            "name": "Gestionar espacios",
            "description": "Permite crear, editar, eliminar y cambiar el estado de los "
            "espacios y sus horarios (HU-16).",
        },
    )
    admin = Role.objects.filter(name="Administrador").first()
    if admin is not None:
        RolePermission.objects.get_or_create(role=admin, permission=permission)


class Migration(migrations.Migration):
    dependencies = [
        ("spaces", "0002_seed_reservations_permission"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
