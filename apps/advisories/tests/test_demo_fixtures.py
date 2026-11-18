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
    """A user requests an advisory, the administrator approves it with a date and the user
    cancels it."""
    call_command("loaddata", "fixtures/advisories_demo.json", verbosity=0)
    admin = login("admin.demo@unicesar.edu.co")
    student = login("estudiante.demo@unicesar.edu.co")
    facilitator = User.objects.get(email="facilitador.demo@unicesar.edu.co")

    requested = student.post(
        reverse("advisories:appointment-list"),
        {
            "topic": 900001,
            "modality": "IN_PERSON",
            "need_description": "Normas APA para mi tesis",
            "desired_date": NEXT_MONDAY.isoformat(),
            "desired_time": "14:00",
            "group_size": 1,
            "accept_terms": True,
        },
        format="json",
    )
    assert requested.status_code == 201, requested.json()
    appointment_id = requested.json()["id"]

    approved = admin.post(
        reverse("advisories:manage-appointment-approve", args=[appointment_id]),
        {
            "scheduled_date": NEXT_MONDAY.isoformat(),
            "start_time": "14:00",
            "facilitator": str(facilitator.pk),
        },
        format="json",
    )
    assert approved.json()["status"] == RequestStatus.APPROVED, approved.json()
    cancelled = student.post(reverse("advisories:appointment-cancel", args=[appointment_id]))
    assert cancelled.json()["status"] == RequestStatus.CANCELLED


def test_tablets_demo():
    """A user requests a tablet; the library administrator delivers it and receives it back."""
    call_command(
        "loaddata", "fixtures/advisories_demo.json", "fixtures/tablets_demo.json", verbosity=0
    )
    staff = login("admin.demo@unicesar.edu.co")
    student = login("estudiante.demo@unicesar.edu.co")

    # Tablets are booked at most 7 days ahead: the next Monday to Friday.
    day = TODAY + datetime.timedelta(days=1)
    while day.weekday() > 4:
        day += datetime.timedelta(days=1)
    loan = student.post(
        reverse("tablets:loan-list"),
        {"date": day.isoformat(), "start_time": "10:00", "accept_terms": True},
        format="json",
    )
    assert loan.status_code == 201, loan.json()
    loan_id = loan.json()["id"]

    delivered = staff.post(
        reverse("tablets:manage-loan-deliver", args=[loan_id]),
        {"tablet": "DEMO-T01", "device_condition": "GOOD", "accessories": "Cargador, funda"},
    )
    assert delivered.json()["status"] == RequestStatus.IN_PROGRESS
    returned = staff.post(
        reverse("tablets:manage-loan-return", args=[loan_id]), {"device_condition": "GOOD"}
    )
    assert returned.json()["status"] == RequestStatus.COMPLETED
