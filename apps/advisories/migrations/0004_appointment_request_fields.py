"""Advisories become requests approved by the librarian (answers 1.1 and decision 2).

Step 1 of 3: the new columns of AdvisoryAppointment. topic, desired_date and desired_time
start empty; 0005 fills them from the slot of each existing appointment and 0006 makes
them required and removes schedules and slots.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def char(verbose_name, max_length=150, **extra):
    return models.CharField(verbose_name, max_length=max_length, blank=True, **extra)


class Migration(migrations.Migration):
    dependencies = [
        ("advisories", "0003_seed_manage_advisories_permission"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="advisoryappointment",
            name="topic",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="appointments",
                to="advisories.advisorytopic",
                verbose_name="tema",
            ),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="modality",
            field=models.CharField(
                choices=[
                    ("IN_PERSON", "Presencial"),
                    ("VIRTUAL", "Virtual"),
                    ("HYBRID", "Híbrida"),
                ],
                default="IN_PERSON",
                max_length=20,
                verbose_name="modalidad",
            ),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="desired_date",
            field=models.DateField(null=True, verbose_name="fecha deseada"),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="desired_time",
            field=models.TimeField(null=True, verbose_name="hora deseada"),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="education_level",
            field=char(
                "nivel de formación",
                max_length=20,
                choices=[
                    ("UNDERGRADUATE", "Pregrado"),
                    ("POSTGRADUATE", "Posgrado"),
                    ("OTHER", "Otro"),
                ],
            ),
        ),
        migrations.AddField(
            model_name="advisoryappointment", name="faculty", field=char("facultad")
        ),
        migrations.AddField(
            model_name="advisoryappointment", name="program", field=char("programa académico")
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="semester",
            field=char("semestre", max_length=10),
        ),
        migrations.AddField(
            model_name="advisoryappointment", name="subject", field=char("asignatura")
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="group_size",
            field=models.PositiveSmallIntegerField(default=1, verbose_name="cantidad de personas"),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="members",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text="Nombres de los demás integrantes.",
                verbose_name="integrantes",
            ),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="contact_phone",
            field=char("teléfono de contacto", max_length=20),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="scheduled_date",
            field=models.DateField(blank=True, null=True, verbose_name="fecha asignada"),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="start_time",
            field=models.TimeField(blank=True, null=True, verbose_name="hora de inicio"),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="end_time",
            field=models.TimeField(blank=True, null=True, verbose_name="hora de fin"),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="facilitator",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="advisory_appointments",
                to=settings.AUTH_USER_MODEL,
                verbose_name="facilitador",
            ),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="virtual_link",
            field=models.URLField(
                blank=True, max_length=500, verbose_name="enlace de la sesión virtual"
            ),
        ),
        migrations.AddField(
            model_name="advisoryappointment",
            name="quality_rating",
            field=models.PositiveSmallIntegerField(
                blank=True, help_text="De 1 a 5.", null=True, verbose_name="calificación de la calidad"
            ),
        ),
    ]
