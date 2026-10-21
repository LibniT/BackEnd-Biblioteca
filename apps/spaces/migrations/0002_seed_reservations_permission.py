"""Seed the role and permission to manage space reservations (HU-19 / HU-20).

Creates the "Personal de espacios" role and the `spaces.manage_reservations`
permission, and gives that permission to the new role and to Administrador. It only
creates what is missing, so running it on a database that already has them is safe.
"""

from django.db import migrations

ROLES = [
    (
        "Personal de espacios",
        "Atiende la bandeja de reservas de espacios: aprueba, rechaza, reprograma, cancela "
        "y crea reservas para terceros.",
    ),
]

PERMISSIONS = [
    (
        "spaces.manage_reservations",
        "Gestionar reservas de espacios",
        "Permite aprobar, rechazar, modificar, cancelar y crear reservas de espacios en "
        "nombre de terceros, y gestionar bloqueos (HU-19 y HU-20).",
    ),
]

ROLE_PERMISSIONS = [
    ("Personal de espacios", "spaces.manage_reservations"),
    ("Administrador", "spaces.manage_reservations"),
]


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    for name, description in ROLES:
        Role.objects.get_or_create(name=name, defaults={"description": description})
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
        ("spaces", "0001_initial"),
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete roles or permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
