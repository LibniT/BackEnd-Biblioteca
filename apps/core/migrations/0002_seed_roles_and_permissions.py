"""Seed the system roles and base permissions (RF-07 / HU-07).

Runs with `migrate`, so every database (local, CI, Supabase, production) starts
with the same roles. It only creates what is missing: existing rows are left as
they are, so running it on a database that already has the roles is safe.
"""

from django.db import migrations

ROLES = [
    (
        "Administrador",
        "Gestiona contenidos, roles, parámetros, espacios, tablets y estadísticas.",
    ),
    (
        "Personal autorizado",
        "Revisa y gestiona solicitudes de capacitación, reservas de espacios y bloqueos.",
    ),
    ("Facilitador", "Atiende asesorías y registra el resultado de sus citas."),
    ("Responsable de préstamos", "Registra entregas, devoluciones y novedades de tablets."),
    ("Usuario", "Rol base de toda persona autenticada: consulta y crea sus solicitudes."),
]

PERMISSIONS = [
    (
        "core.manage_roles",
        "Gestionar roles y permisos de usuarios",
        "Permite asignar y retirar roles a los usuarios (HU-07).",
    ),
]

ROLE_PERMISSIONS = [
    ("Administrador", "core.manage_roles"),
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
        ("core", "0001_initial"),
    ]

    operations = [
        # Reverse does nothing: unapplying must never delete roles in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
