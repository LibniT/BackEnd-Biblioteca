"""The single periodic job that closes past reservations, loans and appointments."""

import pytest
from django.core.management import CommandError, call_command

from apps.core.models import ServiceRequest

pytestmark = pytest.mark.django_db

COMMAND_MODULE = "apps.core.management.commands.close_past_requests"


def test_reports_what_each_module_closed(monkeypatch, capsys):
    monkeypatch.setattr(f"{COMMAND_MODULE}.close_past_reservations", lambda: (2, 1, 0))
    monkeypatch.setattr(f"{COMMAND_MODULE}.close_unclaimed_loans", lambda: (3, 0))
    monkeypatch.setattr(f"{COMMAND_MODULE}.close_unrecorded_appointments", lambda: (4, 0))

    call_command("close_past_requests")

    out = capsys.readouterr().out
    assert "Reservas finalizadas: 2" in out
    assert "Reservas canceladas sin aprobar: 1" in out
    assert "Préstamos cancelados sin recoger: 3" in out
    assert "Asesorías finalizadas sin registro: 4" in out


def test_fails_when_something_could_not_be_closed(monkeypatch):
    monkeypatch.setattr(f"{COMMAND_MODULE}.close_past_reservations", lambda: (0, 0, 1))
    monkeypatch.setattr(f"{COMMAND_MODULE}.close_unclaimed_loans", lambda: (0, 2))
    monkeypatch.setattr(f"{COMMAND_MODULE}.close_unrecorded_appointments", lambda: (0, 0))

    with pytest.raises(CommandError, match="3 solicitud"):
        call_command("close_past_requests")


def test_runs_on_an_empty_database(capsys):
    call_command("close_past_requests")

    assert "Reservas finalizadas: 0" in capsys.readouterr().out
    assert not ServiceRequest.objects.exists()
