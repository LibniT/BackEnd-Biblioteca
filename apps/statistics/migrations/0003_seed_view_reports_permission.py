"""Seed the permission to see and export statistics (HU-26) and give it to Administrador.

It only creates what is missing, so running it on a database that already has it is safe.
"""

from django.db import migrations

CODE = "statistics.view_reports"


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    permission, _ = Permission.objects.get_or_create(
        code=CODE,
        defaults={
            "name": "Consultar estadísticas",
            "description": "Permite consultar los indicadores de uso y exportar los reportes "
            "(HU-26).",
        },
    )
    for role in Role.objects.filter(name="Administrador"):
        RolePermission.objects.get_or_create(role=role, permission=permission)


class Migration(migrations.Migration):
    dependencies = [
        ("statistics", "0002_one_record_per_request"),
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
