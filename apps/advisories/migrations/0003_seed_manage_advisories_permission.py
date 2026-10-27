"""Seed the permission to configure advisories (HU-13) and give it to Administrador.

It only creates what is missing, so running it on a database that already has it is safe.
"""

from django.db import migrations

CODE = "advisories.manage_advisories"


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    permission, _ = Permission.objects.get_or_create(
        code=CODE,
        defaults={
            "name": "Configurar asesorías",
            "description": "Permite gestionar temas, jornadas y excepciones de asesorías (HU-13).",
        },
    )
    for role in Role.objects.filter(name="Administrador"):
        RolePermission.objects.get_or_create(role=role, permission=permission)


class Migration(migrations.Migration):
    dependencies = [
        ("advisories", "0002_initial"),
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
