"""Base data of the library: opening hours, holidays, advisory topics and training lines."""

import datetime

import pytest
from django.core.management import call_command

from apps.advisories.models import AdvisoryTopic
from apps.system_config.holidays import colombian_holidays
from apps.system_config.models import AttentionSchedule, Holiday
from apps.trainings.models import TrainingLine

D = datetime.date


def test_colombian_holidays_2026():
    assert [day for day, _ in colombian_holidays(2026)] == [
        D(2026, 1, 1),
        D(2026, 1, 12),
        D(2026, 3, 23),
        D(2026, 4, 2),
        D(2026, 4, 3),
        D(2026, 5, 1),
        D(2026, 5, 18),
        D(2026, 6, 8),
        D(2026, 6, 15),
        D(2026, 6, 29),
        D(2026, 7, 20),
        D(2026, 8, 7),
        D(2026, 8, 17),
        D(2026, 10, 12),
        D(2026, 11, 2),
        D(2026, 11, 16),
        D(2026, 12, 8),
        D(2026, 12, 25),
    ]


def test_moved_holidays_always_fall_on_monday():
    moved = {"Reyes Magos", "San José", "Ascensión del Señor", "Día de la Raza"}
    for year in range(2025, 2035):
        assert all(day.weekday() == 0 for day, name in colombian_holidays(year) if name in moved)


@pytest.mark.django_db
class TestSeedLibraryData:
    def test_loads_everything_once(self):
        call_command("seed_library_data", years=[2026])
        call_command("seed_library_data", years=[2026])

        hours = AttentionSchedule.objects.values_list("day_of_week", "opening_time", "closing_time")
        assert sorted(hours) == [
            (0, datetime.time(7), datetime.time(21)),
            (1, datetime.time(7), datetime.time(21)),
            (2, datetime.time(7), datetime.time(21)),
            (3, datetime.time(7), datetime.time(21)),
            (4, datetime.time(7), datetime.time(21)),
            (5, datetime.time(8), datetime.time(14)),
        ]
        assert Holiday.objects.count() == 18
        assert AdvisoryTopic.objects.count() == 5
        assert TrainingLine.objects.count() == 4

    def test_keeps_what_the_administrator_configured(self):
        AttentionSchedule.objects.create(
            day_of_week=0, opening_time=datetime.time(8), closing_time=datetime.time(12)
        )
        Holiday.objects.create(date=D(2026, 12, 25), name="Navidad (editado)")
        TrainingLine.objects.create(name="normas apa", description="propia")

        call_command("seed_library_data", years=[2026])

        assert AttentionSchedule.objects.count() == 1
        assert Holiday.objects.get(date=D(2026, 12, 25)).name == "Navidad (editado)"
        assert TrainingLine.objects.filter(name__iexact="normas apa").count() == 1
