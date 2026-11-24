"""Seed the permission to manage the photos of the home screen (#290).

Gives `portal.manage_home_photos` to the administrador role. A person without the role
can get it as an extra permission (core.UserPermission). It only creates what is
missing, so running it again is safe.
"""

from django.db import migrations

CODE = "portal.manage_home_photos"


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    permission, _ = Permission.objects.get_or_create(
        code=CODE,
        defaults={
            "name": "Gestionar fotos de Inicio",
            "description": "Permite subir, editar, ordenar, publicar u ocultar las fotos del "
            "carrusel de Inicio (máximo 5 publicadas).",
        },
    )
    for role in Role.objects.filter(code="administrador"):
        RolePermission.objects.get_or_create(role=role, permission=permission)


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0006_guide_homephoto"),
        ("core", "0009_attendancerecord_method_and_more"),
    ]

    # Reverse does nothing: unapplying must never delete permissions in use.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
