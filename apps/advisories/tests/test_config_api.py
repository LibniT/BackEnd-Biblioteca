"""HU-13 · Configurar asesorías y jornadas."""

import datetime

import pytest
from django.urls import reverse

from apps.advisories.models import AdvisorySchedule, AdvisoryTopic, SlotStatus
from apps.advisories.services import generate_slots
from apps.advisories.tests.conftest import (
    NEXT_MONDAY,
    client_for,
    make_appointment,
    make_schedule,
)
from apps.core.models import DayOfWeek

pytestmark = pytest.mark.django_db

SCHEDULES_URL = reverse("advisories:manage-schedule-list")
TOPICS_URL = reverse("advisories:manage-topic-list")


def exceptions_url(schedule):
    return reverse("advisories:manage-exception-list", args=[schedule.pk])


@pytest.fixture
def admin_client(admin_user):
    return client_for(admin_user)


@pytest.fixture
def payload(topic, facilitator):
    return {
        "topic": topic.pk,
        "facilitator": str(facilitator.pk),
        "days": [DayOfWeek.MONDAY, DayOfWeek.WEDNESDAY],
        "start_date": NEXT_MONDAY.isoformat(),
        "end_date": (NEXT_MONDAY + datetime.timedelta(days=6)).isoformat(),
        "start_time": "14:00",
        "end_time": "16:00",
        "slot_duration": 30,
        "capacity": 2,
        "modality": "IN_PERSON",
    }


class TestPermissions:
    def test_anonymous_is_401_and_users_without_permission_403(self, api_client, student):
        assert api_client.get(SCHEDULES_URL).status_code == 401
        assert client_for(student).get(SCHEDULES_URL).status_code == 403


class TestTopics:
    def test_create_and_unique_name_ignoring_case(self, admin_client):
        assert admin_client.post(TOPICS_URL, {"name": "Zotero"}).status_code == 201
        response = admin_client.post(TOPICS_URL, {"name": "zotero"})
        assert response.status_code == 400
        assert response.json()["name"] == ["Ya existe un tema con este nombre."]

    def test_search_by_name(self, admin_client, topic):
        AdvisoryTopic.objects.create(name="Zotero")

        response = admin_client.get(TOPICS_URL, {"search": "apa"})

        assert [t["name"] for t in response.json()["results"]] == ["Normas APA"]

    def test_search_by_description_or_facilitator(self, admin_client, topic, facilitator):
        other = AdvisoryTopic.objects.create(name="Zotero", description="Gestor de referencias")
        make_schedule(other, facilitator)  # facilitator: Luis Pérez

        def names(term):
            response = admin_client.get(TOPICS_URL, {"search": term})
            return [t["name"] for t in response.json()["results"]]

        assert names("citas") == ["Normas APA"]
        assert names("gestor") == ["Zotero"]
        assert names("luis") == ["Zotero"]

    def test_a_topic_with_schedules_cannot_be_deleted(self, admin_client, topic, facilitator):
        make_schedule(topic, facilitator)
        url = reverse("advisories:manage-topic-detail", args=[topic.pk])
        assert admin_client.delete(url).status_code == 400
        assert AdvisoryTopic.objects.filter(pk=topic.pk).exists()


class TestCA1SlotsAreGenerated:
    def test_a_valid_schedule_generates_its_slots(self, admin_client, payload):
        response = admin_client.post(SCHEDULES_URL, payload, format="json")

        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["days"] == [DayOfWeek.MONDAY, DayOfWeek.WEDNESDAY]
        assert body["appointments_to_review"] == []
        schedule = AdvisorySchedule.objects.get(pk=body["id"])
        # 2 days x 4 slots of 30 minutes between 14:00 and 16:00, 2 places each.
        assert schedule.slots.count() == 8
        assert set(schedule.slots.values_list("capacity", flat=True)) == {2}

    def test_editing_regenerates_the_slots(self, admin_client, payload):
        schedule_id = admin_client.post(SCHEDULES_URL, payload, format="json").json()["id"]
        url = reverse("advisories:manage-schedule-detail", args=[schedule_id])

        response = admin_client.patch(url, {"days": [DayOfWeek.MONDAY]}, format="json")

        assert response.status_code == 200
        schedule = AdvisorySchedule.objects.get(pk=schedule_id)
        assert schedule.slots.filter(status=SlotStatus.AVAILABLE).count() == 4

    @pytest.mark.parametrize(
        "changes, field",
        [
            ({"end_time": "13:00"}, "end_time"),
            ({"slot_duration": 180}, "slot_duration"),
            ({"days": []}, "days"),
            ({"end_date": "2020-01-01"}, "end_date"),
        ],
    )
    def test_invalid_schedules_are_400(self, admin_client, payload, changes, field):
        response = admin_client.post(SCHEDULES_URL, {**payload, **changes}, format="json")
        assert response.status_code == 400
        assert field in response.json()

    def test_the_facilitator_needs_the_facilitator_role(self, admin_client, payload, student):
        response = admin_client.post(
            SCHEDULES_URL, {**payload, "facilitator": str(student.pk)}, format="json"
        )
        assert response.status_code == 400
        assert response.json()["facilitator"] == [
            "El facilitador debe ser un usuario activo con el rol Facilitador."
        ]


class TestCA2Overlap:
    def test_overlapping_schedule_of_the_same_facilitator_is_400(
        self, admin_client, payload, topic, facilitator
    ):
        make_schedule(
            topic,
            facilitator,
            days=(DayOfWeek.WEDNESDAY,),
            start_time=datetime.time(15, 0),
            end_time=datetime.time(17, 0),
        )

        response = admin_client.post(SCHEDULES_URL, payload, format="json")

        assert response.status_code == 400
        assert "Ajusta los días, el horario o la vigencia" in response.json()["detail"][0]
        assert AdvisorySchedule.objects.count() == 1


class TestCA3Exceptions:
    @pytest.fixture
    def schedule(self, topic, facilitator):
        schedule = make_schedule(topic, facilitator)
        generate_slots(schedule)
        return schedule

    def test_free_slots_are_deactivated_and_booked_ones_listed(
        self, admin_client, schedule, student
    ):
        booked = schedule.slots.get(date=NEXT_MONDAY, start_time=datetime.time(8))
        appointment = make_appointment(booked, student)

        response = admin_client.post(
            exceptions_url(schedule),
            {"date": NEXT_MONDAY.isoformat(), "reason": "Capacitación docente"},
            format="json",
        )

        assert response.status_code == 201, response.json()
        review = response.json()["appointments_to_review"]
        assert [row["id"] for row in review] == [appointment.pk]
        assert review[0]["requester_email"] == student.email
        free = schedule.slots.get(date=NEXT_MONDAY, start_time=datetime.time(9))
        assert free.status == SlotStatus.CANCELLED

    def test_excluded_dates_are_not_offered_and_come_back_when_deleted(
        self, admin_client, schedule, student, topic
    ):
        slots_url = reverse("advisories:topic-slots", args=[topic.pk])
        exception_id = admin_client.post(
            exceptions_url(schedule), {"date": NEXT_MONDAY.isoformat()}, format="json"
        ).json()["id"]

        dates = {row["date"] for row in client_for(student).get(slots_url).json()["slots"]}
        assert NEXT_MONDAY.isoformat() not in dates

        url = reverse("advisories:manage-exception-detail", args=[schedule.pk, exception_id])
        assert admin_client.delete(url).status_code == 204
        dates = {row["date"] for row in client_for(student).get(slots_url).json()["slots"]}
        assert NEXT_MONDAY.isoformat() in dates

    @pytest.mark.parametrize(
        "body, field",
        [
            ({"date": "2020-01-06"}, "date"),
            ({"exception_type": "PARTIAL"}, "start_time"),
            ({"start_time": "08:00", "end_time": "09:00"}, "start_time"),
        ],
    )
    def test_invalid_exceptions_are_400(self, admin_client, schedule, body, field):
        response = admin_client.post(
            exceptions_url(schedule), {"date": NEXT_MONDAY.isoformat(), **body}, format="json"
        )
        assert response.status_code == 400
        assert field in response.json()
