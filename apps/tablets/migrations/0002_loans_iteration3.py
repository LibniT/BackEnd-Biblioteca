"""Late minutes on returns, the OVERDUE incident type and the loans permission.

Incidents registered by the system (check_overdue_loans) have no reporter. The
`tablets.manage_loans` permission (HU-21, HU-23, HU-24) goes to the seeded
"Responsable de préstamos" and "Administrador" roles; only what is missing is created.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

CODE = "tablets.manage_loans"
ROLES = ["Responsable de préstamos", "Administrador"]


def seed(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    Permission = apps.get_model("core", "Permission")
    RolePermission = apps.get_model("core", "RolePermission")

    permission, _ = Permission.objects.get_or_create(
        code=CODE,
        defaults={
            "name": "Gestionar préstamos de tablets",
            "description": "Permite administrar el inventario de tablets, registrar entregas, "
            "devoluciones y novedades, y consultar incidencias (HU-21, HU-23, HU-24).",
        },
    )
    for role in Role.objects.filter(name__in=ROLES):
        RolePermission.objects.get_or_create(role=role, permission=permission)


class Migration(migrations.Migration):

    dependencies = [
        ('tablets', '0001_initial'),
        ('core', '0002_seed_roles_and_permissions'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='loanreturn',
            name='late_minutes',
            field=models.PositiveIntegerField(default=0, verbose_name='minutos de retraso'),
        ),
        migrations.AlterField(
            model_name='loanincident',
            name='incident_type',
            field=models.CharField(choices=[('DAMAGE', 'Daño'), ('MISSING_ACCESSORY', 'Accesorio faltante'), ('LATE_RETURN', 'Devolución tardía'), ('OVERDUE', 'Préstamo vencido'), ('LOSS', 'Pérdida'), ('OTHER', 'Otra')], max_length=30, verbose_name='tipo de novedad'),
        ),
        migrations.AlterField(
            model_name='loanincident',
            name='reported_by',
            field=models.ForeignKey(blank=True, help_text='Vacío cuando la registra el sistema (préstamo vencido).', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reported_incidents', to=settings.AUTH_USER_MODEL, verbose_name='reportada por'),
        ),
        # Reverse does nothing: unapplying must never delete permissions in use.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
