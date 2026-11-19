"""Step 3 of 3: appointments no longer depend on schedules or slots, which are removed.

0005 already copied their topic, modality, facilitator, date and hours into each
appointment. This cannot be undone: the schedules and slots tables are dropped.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("advisories", "0005_copy_slot_data_to_appointments"),
        ("core", "0006_user_privacy_acceptance"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveField(
            model_name="advisoryschedule",
            name="facilitator",
        ),
        migrations.RemoveField(
            model_name="advisoryschedule",
            name="topic",
        ),
        migrations.RemoveField(
            model_name="advisoryscheduleday",
            name="schedule",
        ),
        migrations.RemoveField(
            model_name="advisoryslot",
            name="schedule",
        ),
        migrations.RemoveField(
            model_name="advisoryscheduleexception",
            name="schedule",
        ),
        migrations.RemoveField(
            model_name="advisoryappointment",
            name="slot",
        ),
        migrations.AlterModelOptions(
            name="advisoryappointment",
            options={
                "ordering": ["-created_at", "-pk"],
                "verbose_name": "cita de asesoría",
                "verbose_name_plural": "citas de asesoría",
            },
        ),
        migrations.AlterField(
            model_name="advisoryappointment",
            name="desired_date",
            field=models.DateField(verbose_name="fecha deseada"),
        ),
        migrations.AlterField(
            model_name="advisoryappointment",
            name="desired_time",
            field=models.TimeField(verbose_name="hora deseada"),
        ),
        migrations.AlterField(
            model_name="advisoryappointment",
            name="modality",
            field=models.CharField(
                choices=[
                    ("IN_PERSON", "Presencial"),
                    ("VIRTUAL", "Virtual"),
                    ("HYBRID", "Híbrida"),
                ],
                max_length=20,
                verbose_name="modalidad",
            ),
        ),
        migrations.AlterField(
            model_name="advisoryappointment",
            name="topic",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="appointments",
                to="advisories.advisorytopic",
                verbose_name="tema",
            ),
        ),
        migrations.AddIndex(
            model_name="advisoryappointment",
            index=models.Index(
                fields=["scheduled_date"], name="advisory_scheduled_date_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="advisoryappointment",
            constraint=models.CheckConstraint(
                condition=models.Q(("group_size__gt", 0)),
                name="advisory_group_size_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="advisoryappointment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("quality_rating__isnull", True),
                    models.Q(("quality_rating__gte", 1), ("quality_rating__lte", 5)),
                    _connector="OR",
                ),
                name="advisory_quality_rating_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="advisoryappointment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("scheduled_date__isnull", True),
                    models.Q(
                        ("end_time__gt", models.F("start_time")),
                        ("end_time__isnull", False),
                        ("start_time__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="advisory_scheduled_times_valid",
            ),
        ),
        migrations.DeleteModel(
            name="AdvisoryScheduleDay",
        ),
        migrations.DeleteModel(
            name="AdvisorySchedule",
        ),
        migrations.DeleteModel(
            name="AdvisoryScheduleException",
        ),
        migrations.DeleteModel(
            name="AdvisorySlot",
        ),
    ]
