"""Three staff roles instead of six (docs/plan_roles.md).

- Administrador -> `administrador` («Administración de la biblioteca»); keeps its permissions.
- Facilitador -> `facilitador`, plus `trainings.manage_requests`. Whoever had
  «Personal autorizado» becomes Facilitador.
- Personal de espacios -> `gestor_espacios` («Gestor de espacios»), plus `spaces.manage_spaces`.
  The same row is renamed, so whoever had it keeps it.
- «Personal autorizado», «Responsable de préstamos» and «Usuario» are deleted with their
  assignments: tablet loans are handled by the administrator and the community has no role.

It depends on every migration that seeds roles or permissions, so on a new database it runs
after all of them. Reverse does nothing, like the other data migrations.
"""

from django.db import migrations

ROLES = [
    # (code, old name, new name, description, permissions to add)
    (
        "administrador",
        "Administrador",
        "Administración de la biblioteca",
        "Gestiona contenidos, roles, parámetros, espacios, tablets, asesorías, capacitaciones "
        "y estadísticas. Se nombra con el comando set_library_admin.",
        [],
    ),
    (
        "facilitador",
        "Facilitador",
        "Facilitador",
        "Atiende sus asesorías y la bandeja de solicitudes de capacitación.",
        ["trainings.manage_requests"],
    ),
    (
        "gestor_espacios",
        "Personal de espacios",
        "Gestor de espacios",
        "Gestiona el catálogo de espacios, las reservas y los bloqueos.",
        ["spaces.manage_spaces", "spaces.manage_reservations"],
    ),
]
# Old role -> code of the role its users move to (None: they just lose it).
REMOVED = {
    "Personal autorizado": "facilitador",
    "Responsable de préstamos": None,
    "Usuario": None,
}


def restructure(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")
    UserRole = apps.get_model("core", "UserRole")

    for code, old_name, name, description, permissions in ROLES:
        role = (
            Role.objects.filter(code=code).first()
            or Role.objects.filter(name=old_name).first()
            or Role(code=code)
        )
        role.code, role.name, role.description = code, name, description
        role.save()
        for permission in Permission.objects.filter(code__in=permissions):
            RolePermission.objects.get_or_create(role=role, permission=permission)

    for old_name, target_code in REMOVED.items():
        old = Role.objects.filter(name=old_name).first()
        if old is None:
            continue
        if target_code:
            target = Role.objects.get(code=target_code)
            for user_role in UserRole.objects.filter(role=old):
                UserRole.objects.get_or_create(
                    user_id=user_role.user_id,
                    role=target,
                    defaults={"assigned_by_id": user_role.assigned_by_id},
                )
        # UserRole.role is PROTECT: the assignments go first.
        UserRole.objects.filter(role=old).delete()
        old.delete()

    # Roles created by hand in the admin: their code comes from their id.
    for role in Role.objects.filter(code__isnull=True):
        role.code = f"rol-{role.pk}"
        role.save(update_fields=["code"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0003_role_code"),
        ("advisories", "0003_seed_manage_advisories_permission"),
        ("portal", "0004_seed_resource_permission"),
        ("spaces", "0003_seed_manage_spaces_permission"),
        ("statistics", "0003_seed_view_reports_permission"),
        ("system_config", "0002_seed_permission_and_parameters"),
        ("tablets", "0002_loans_iteration3"),
        ("trainings", "0002_seed_manage_requests_permission"),
        ("trainings", "0004_seed_manage_lines_permission"),
    ]

    operations = [
        migrations.RunPython(restructure, migrations.RunPython.noop),
    ]
