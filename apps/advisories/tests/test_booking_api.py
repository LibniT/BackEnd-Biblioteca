"""HU-14 · Agendar, cancelar y reprogramar asesorías."""

import datetime

import pytest
from django.urls import reverse

from apps.advisories.models import AdvisoryTopic, SlotStatus
from apps.advisories.services import generate_slots
from apps.advisories.tests.conftest import (
    NEXT_MONDAY,
    client_for,
    make_schedule,
    make_user,
)
from apps.core.models import RequestStatus
from apps.notifications.models import EventType, Notification
from apps.system_config.models import GeneralParameter

pytestmark = pytest.mark.django_db

APPOINTMENTS_URL = reverse("advisories:appointment-list")


@pytest.fixture
def schedule(topic, facilitator):
    schedule = make_schedule(topic, facilitator)
    generate_slots(schedule)
    return schedule


@pytest.fixture
def slot(schedule):
    return schedule.slots.order_by("date", "start_time").first()


@pytest.fixture
def client(student):
    return client_for(student)


def book(client, slot, need="Normas APA para mi trabajo de grado"):
    return client.post(APPOINTMENTS_URL, {"slot": slot.pk, "need_description": need})


class TestSlots:
    def test_lists_future_slots_with_places(self, client, topic, schedule, slot):
        response = client.get(reverse("advisories:topic-slots", args=[topic.pk]))

        assert response.status_code == 200
        body = response.json()
        assert len(body["slots"]) == 4
        assert body["slots"][0] == {
            "id": slot.pk,
            "date": NEXT_MONDAY.isoformat(),
            "start_time": "08:00:00",
            "end_time": "09:00:00",
            "facilitator": "Luis Pérez",
            "modality": "IN_PERSON",
            "free": 1,
        }
        assert body["message"] is None and body["suggestions"] is None

    def test_full_slots_are_not_listed(self, client, topic, slot):
        book(client_for(make_user("otra@unicesar.edu.co", "9200")), slot)
        rows = client.get(reverse("advisories:topic-slots", args=[topic.pk])).json()["slots"]
        assert slot.pk not in [row["id"] for row in rows]

    def test_anonymous_is_401(self, api_client, topic):
        url = reverse("advisories:topic-slots", args=[topic.pk])
        assert api_client.get(url).status_code == 401

    def test_ca4_no_slots_gives_suggestions(self, client, topic, schedule):
        empty = AdvisoryTopic.objects.create(name="Zotero")
        url = reverse("advisories:topic-slots", args=[empty.pk])

        body = client.get(url).json()

        assert body["slots"] == []
        assert body["message"] == "No hay franjas con cupo para este tema en esas fechas."
        assert body["suggestions"]["next_date"] is None
        assert body["suggestions"]["other_topics"] == [
            {"id": topic.pk, "name": topic.name, "next_date": NEXT_MONDAY.isoformat()}
        ]

    def test_from_and_to_limit_the_range(self, client, topic, schedule):
        url = reverse("advisories:topic-slots", args=[topic.pk])
        second_week = NEXT_MONDAY + datetime.timedelta(days=7)

        body = client.get(url, {"from": second_week.isoformat()}).json()

        assert {row["date"] for row in body["slots"]} == {second_week.isoformat()}

    def test_ca4_next_date_after_the_range(self, client, topic, schedule):
        url = reverse("advisories:topic-slots", args=[topic.pk])
        day_before = NEXT_MONDAY - datetime.timedelta(days=1)

        body = client.get(url, {"to": day_before.isoformat()}).json()
        assert body["slots"] == []
        assert body["suggestions"]["next_date"] == NEXT_MONDAY.isoformat()


class TestCA1Book:
    def test_books_and_sends_the_confirmation(self, client, slot, student):
        response = book(client, slot)

        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["status"] == RequestStatus.APPROVED
        assert body["topic"] == "Normas APA"
        notification = Notification.objects.get(user=student)
        assert notification.event_type == EventType.REQUEST_CREATED
        assert notification.subject == "Tu asesoría de Normas APA quedó agendada"
        assert "con Luis Pérez" in notification.body

    def test_the_e_mail_is_sent_after_the_commit(
        self, client, slot, student, django_capture_on_commit_callbacks, mailoutbox
    ):
        with django_capture_on_commit_callbacks(execute=True):
            assert book(client, slot).status_code == 201

        assert [mail.to for mail in mailoutbox] == [[student.email]]
        assert mailoutbox[0].subject == "Tu asesoría de Normas APA quedó agendada"

    def test_need_is_required(self, client, slot):
        response = client.post(APPOINTMENTS_URL, {"slot": slot.pk})
        assert response.status_code == 400
        assert response.json()["need_description"] == ["Describe tu necesidad de atención."]

    def test_lists_my_appointments_only(self, client, slot, schedule):
        book(client, slot)
        other_slot = schedule.slots.exclude(pk=slot.pk).first()
        book(client_for(make_user("otra@unicesar.edu.co", "9201")), other_slot)

        rows = client.get(APPOINTMENTS_URL).json()["results"]
        assert [row["slot"] for row in rows] == [slot.pk]


class TestCA2Taken:
    def test_a_full_slot_is_409(self, client, slot):
        book(client_for(make_user("otra@unicesar.edu.co", "9202")), slot)

        response = book(client, slot)

        assert response.status_code == 409
        assert response.json()["detail"] == "La franja se ocupó mientras reservabas. Elige otra."


class TestCA3Cancel:
    def cancel_url(self, appointment_id):
        return reverse("advisories:appointment-cancel", args=[appointment_id])

    def test_within_the_deadline_frees_the_place_and_notifies(self, client, slot, student):
        appointment_id = book(client, slot).json()["id"]

        response = client.post(self.cancel_url(appointment_id))

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.CANCELLED
        slot.refresh_from_db()
        assert slot.status == SlotStatus.AVAILABLE
        assert Notification.objects.filter(
            user=student, event_type=EventType.REQUEST_CANCELLED
        ).exists()
        assert book(client_for(make_user("otra@unicesar.edu.co", "9203")), slot).status_code == 201

    def test_after_the_deadline_is_400(self, client, slot):
        appointment_id = book(client, slot).json()["id"]
        # The administrator sets the deadline in the general parameters (HU-28).
        GeneralParameter.objects.filter(code="cancel-min-hours").update(value=str(24 * 365))

        response = client.post(self.cancel_url(appointment_id))

        assert response.status_code == 400
        assert response.json()["detail"] == [
            "Solo puedes cancelar o reprogramar hasta 8760 horas antes de la cita."
        ]

    def test_without_the_parameter_the_setting_applies(self, client, slot, settings):
        GeneralParameter.objects.filter(code="cancel-min-hours").delete()
        settings.ADVISORY_CANCEL_HOURS = 24 * 365
        appointment_id = book(client, slot).json()["id"]

        assert client.post(self.cancel_url(appointment_id)).status_code == 400

    def test_cannot_cancel_someone_elses_appointment(self, client, slot):
        other = client_for(make_user("otra@unicesar.edu.co", "9204"))
        appointment_id = book(other, slot).json()["id"]
        assert client.post(self.cancel_url(appointment_id)).status_code == 404


class TestReschedule:
    def reschedule(self, client, appointment_id, slot):
        url = reverse("advisories:appointment-reschedule", args=[appointment_id])
        return client.post(url, {"slot": slot.pk})

    def test_moves_the_appointment_in_one_step(self, client, schedule, slot, student):
        old_id = book(client, slot).json()["id"]
        new_slot = schedule.slots.exclude(pk=slot.pk).first()

        response = self.reschedule(client, old_id, new_slot)

        assert response.status_code == 201, response.json()
        body = response.json()
        assert (body["slot"], body["rescheduled_from"]) == (new_slot.pk, old_id)
        rows = client.get(APPOINTMENTS_URL).json()["results"]
        statuses = {row["id"]: row["status"] for row in rows}
        assert statuses == {old_id: RequestStatus.CANCELLED, body["id"]: RequestStatus.APPROVED}
        assert Notification.objects.filter(
            user=student, event_type=EventType.REQUEST_MODIFIED
        ).exists()

    def test_a_full_new_slot_keeps_the_old_appointment(self, client, schedule, slot):
        old_id = book(client, slot).json()["id"]
        new_slot = schedule.slots.exclude(pk=slot.pk).first()
        book(client_for(make_user("otra@unicesar.edu.co", "9205")), new_slot)

        assert self.reschedule(client, old_id, new_slot).status_code == 409
        rows = client.get(APPOINTMENTS_URL).json()["results"]
        assert [(row["id"], row["status"]) for row in rows] == [(old_id, RequestStatus.APPROVED)]
