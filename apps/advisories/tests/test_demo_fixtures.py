"""The demo fixtures load and support the demo flows of Iteration 3."""

import datetime

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import RequestStatus, User

pytestmark = pytest.mark.django_db

PASSWORD = "Demo1234!"
TODAY = timezone.localdate()
NEXT_MONDAY = TODAY + datetime.timedelta(days=7 - TODAY.weekday() + 7)


def login(email):
    client = APIClient()
    token = client.post(
        reverse("core:token-obtain-pair"), {"email": email, "password": PASSWORD}
    ).json()["access"]
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def test_advisories_demo():
    """An admin configures a schedule; a user books and cancels an advisory."""
    call_command("loaddata", "fixtures/advisories_demo.json", verbosity=0)
    admin = login("admin.demo@unicesar.edu.co")
    student = login("estudiante.demo@unicesar.edu.co")
    facilitator = User.objects.get(email="facilitador.demo@unicesar.edu.co")

    schedule = admin.post(
        reverse("advisories:manage-schedule-list"),
        {
            "topic": 900001,
            "facilitator": str(facilitator.pk),
            "days": [0, 2],
            "start_date": NEXT_MONDAY.isoformat(),
            "end_date": (NEXT_MONDAY + datetime.timedelta(days=13)).isoformat(),
            "start_time": "14:00",
            "end_time": "16:00",
            "slot_duration": 60,
            "capacity": 1,
            "modality": "IN_PERSON",
        },
        format="json",
    )
    assert schedule.status_code == 201, schedule.json()

    slots = student.get(reverse("advisories:topic-slots", args=[900001])).json()["slots"]
    booked = student.post(
        reverse("advisories:appointment-list"),
        {"slot": slots[0]["id"], "need_description": "Normas APA para mi tesis"},
    )
    assert booked.status_code == 201
    cancelled = student.post(reverse("advisories:appointment-cancel", args=[booked.json()["id"]]))
    assert cancelled.json()["status"] == RequestStatus.CANCELLED


def test_tablets_demo():
    """A user requests a tablet; the library administrator delivers it and receives it back."""
    call_command(
        "loaddata", "fixtures/advisories_demo.json", "fixtures/tablets_demo.json", verbosity=0
    )
    staff = login("admin.demo@unicesar.edu.co")
    student = login("estudiante.demo@unicesar.edu.co")

    loan = student.post(
        reverse("tablets:loan-list"),
        {"date": NEXT_MONDAY.isoformat(), "start_time": "10:00", "accept_terms": True},
        format="json",
    )
    assert loan.status_code == 201, loan.json()
    loan_id = loan.json()["id"]

    delivered = staff.post(
        reverse("tablets:manage-loan-deliver", args=[loan_id]),
        {"device_condition": "GOOD", "accessories": "Cargador, funda"},
    )
    assert delivered.json()["status"] == RequestStatus.IN_PROGRESS
    returned = staff.post(
        reverse("tablets:manage-loan-return", args=[loan_id]), {"device_condition": "GOOD"}
    )
    assert returned.json()["status"] == RequestStatus.COMPLETED
