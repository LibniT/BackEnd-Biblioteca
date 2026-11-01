"""Seed the permission to manage training requests (HU-12).

It goes to Administrador and Personal autorizado. It only creates what is missing,
so running it on a database that already has it is safe.
"""

from django.db import migrations

CODE = "trainings.manage_requests"
ROLES = ["Administrador", "Personal autorizado"]


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    permission, _ = Permission.objects.get_or_create(
        code=CODE,
        defaults={
            "name": "Gestionar solicitudes de capacitación",
            "description": "Permite revisar, aprobar, rechazar, reprogramar, asignar y cerrar "
            "solicitudes de capacitación (HU-12).",
        },
    )
    for role in Role.objects.filter(name__in=ROLES):
        RolePermission.objects.get_or_create(role=role, permission=permission)


class Migration(migrations.Migration):
    dependencies = [
        ("trainings", "0001_initial"),
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
