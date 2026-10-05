from django.contrib.auth.models import AbstractUser
from django.db import models


class TimeStampedModel(models.Model):
    """Abstract base model: every table gets created_at and updated_at."""

    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        abstract = True


class User(AbstractUser):
    """Custom user model (AUTH_USER_MODEL).

    It exists from the very first migration so that institutional data
    (HU-05 / HU-06: role, program, document, etc.) can be added later
    without rebuilding the database.
    """

    email = models.EmailField("correo electrónico", unique=True)

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    def __str__(self) -> str:
        return self.get_full_name() or self.username
