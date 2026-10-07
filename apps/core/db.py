"""Reusable database constraints."""

from django.db import models


def time_range_constraint(name: str, start: str = "start_time", end: str = "end_time"):
    """The end time must be after the start time."""
    return models.CheckConstraint(condition=models.Q(**{f"{end}__gt": models.F(start)}), name=name)


def date_range_constraint(name: str, start: str = "start_date", end: str = "end_date"):
    """The end date cannot be before the start date."""
    return models.CheckConstraint(condition=models.Q(**{f"{end}__gte": models.F(start)}), name=name)


def positive_constraint(field: str, name: str):
    """The value must be greater than zero."""
    return models.CheckConstraint(condition=models.Q(**{f"{field}__gt": 0}), name=name)
