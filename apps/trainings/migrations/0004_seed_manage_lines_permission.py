"""Seed the permission to manage training lines (HU-09) and give it to Administrador.

It only creates what is missing, so running it on a database that already has it is safe.
"""

from django.db import migrations

CODE = "trainings.manage_lines"


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    permission, _ = Permission.objects.get_or_create(
        code=CODE,
        defaults={
            "name": "Gestionar líneas de formación",
            "description": "Permite crear, modificar, activar y desactivar líneas de "
            "formación (HU-09).",
        },
    )
    for role in Role.objects.filter(name="Administrador"):
        RolePermission.objects.get_or_create(role=role, permission=permission)


class Migration(migrations.Migration):
    dependencies = [
        ("trainings", "0003_line_name_case_insensitive"),
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
