import datetime

import pytest

from apps.system_config.business_days import (
    int_parameter,
    is_business_day,
    is_within_attention_hours,
    next_business_day,
)
from apps.system_config.models import (
    AttentionSchedule,
    GeneralParameter,
    Holiday,
    ParameterDataType,
)

pytestmark = pytest.mark.django_db

FRIDAY = datetime.date(2026, 10, 9)
SATURDAY = datetime.date(2026, 10, 10)
MONDAY = datetime.date(2026, 10, 12)


def test_monday_to_friday_by_default():
    assert is_business_day(FRIDAY)
    assert not is_business_day(SATURDAY)
    assert next_business_day(SATURDAY) == MONDAY


def test_holidays_are_skipped():
    Holiday.objects.create(date=MONDAY, name="Día de la Diversidad Étnica y Cultural")
    assert not is_business_day(MONDAY)
    assert next_business_day(SATURDAY) == MONDAY + datetime.timedelta(days=1)


def test_attention_schedule_defines_the_weekdays():
    AttentionSchedule.objects.create(
        day_of_week=5, opening_time=datetime.time(8), closing_time=datetime.time(12)
    )
    assert is_business_day(SATURDAY)
    assert not is_business_day(FRIDAY)


def test_attention_hours():
    AttentionSchedule.objects.create(
        day_of_week=4, opening_time=datetime.time(8), closing_time=datetime.time(12)
    )
    assert is_within_attention_hours(FRIDAY, datetime.time(9))
    assert not is_within_attention_hours(FRIDAY, datetime.time(12))
    assert is_within_attention_hours(MONDAY, datetime.time(20))  # no schedule for Monday


def test_int_parameter_falls_back_to_default():
    assert int_parameter("missing", 3) == 3
    GeneralParameter.objects.create(code="bad", value="x", data_type=ParameterDataType.INTEGER)
    assert int_parameter("bad", 3) == 3
    GeneralParameter.objects.create(code="ok", value="5", data_type=ParameterDataType.INTEGER)
    assert int_parameter("ok", 3) == 5
