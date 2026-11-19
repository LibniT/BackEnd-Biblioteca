"""Attendance with a QR code in advisories and trainings (decision 7), and the parameter
`attendance-qr-hours` (4): how long after the start of a session the QR still works.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def seed(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    GeneralParameter.objects.get_or_create(
        code="attendance-qr-hours",
        defaults={
            "value": "4",
            "data_type": "INTEGER",
            "description": "Horas desde el inicio de la sesión en que sirve el QR de asistencia.",
        },
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0006_user_privacy_acceptance"),
        ("system_config", "0005_common_deadlines"),
    ]

    operations = [
        migrations.CreateModel(
            name="AttendanceRecord",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="creado"),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="actualizado"),
                ),
                (
                    "full_name",
                    models.CharField(max_length=201, verbose_name="nombre completo"),
                ),
                (
                    "program",
                    models.CharField(blank=True, max_length=150, verbose_name="programa académico"),
                ),
                (
                    "semester",
                    models.CharField(blank=True, max_length=10, verbose_name="semestre"),
                ),
                (
                    "service_request",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="attendance",
                        to="core.servicerequest",
                        verbose_name="solicitud",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="attendance_records",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="asistente",
                    ),
                ),
            ],
            options={
                "verbose_name": "asistencia",
                "verbose_name_plural": "asistencias",
                "ordering": ["created_at", "pk"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("service_request", "user"),
                        name="unique_attendance_per_request",
                    )
                ],
            },
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
