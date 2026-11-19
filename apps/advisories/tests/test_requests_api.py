"""The user requests, cancels and reschedules an advisory (answers 1.1, decision 2)."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.advisories.models import AdvisoryAppointment
from apps.core.models import Modality, RequestStatus, ServiceRequest, UserType
from apps.notifications.models import EventType, Notification
from apps.system_config.models import AcademicPeriod, AttentionSchedule, Holiday

from .conftest import NEXT_MONDAY, client_for, make_appointment, make_user

pytestmark = pytest.mark.django_db

URL = reverse("advisories:appointment-list")


def cancel_url(appointment):
    return reverse("advisories:appointment-cancel", args=[appointment.pk])


def reschedule_url(appointment):
    return reverse("advisories:appointment-reschedule", args=[appointment.pk])


@pytest.fixture
def payload(topic):
    return {
        "topic": topic.pk,
        "modality": Modality.VIRTUAL,
        "need_description": "Citar en APA 7",
        "desired_date": NEXT_MONDAY.isoformat(),
        "desired_time": "10:00",
        "education_level": "UNDERGRADUATE",
        "faculty": "Ingenierías",
        "subject": "Trabajo de grado",
        "group_size": 2,
        "members": ["Luis Gómez"],
        "contact_phone": "300 123 4567",
        "accept_terms": True,
    }


def status_of(appointment):
    return ServiceRequest.objects.get(pk=appointment.service_request_id).status


class TestRequest:
    def test_waits_for_approval(self, student, payload, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["status"] == RequestStatus.PENDING
        assert body["scheduled_date"] is None and body["facilitator"] is None
        assert body["members"] == ["LUIS GÓMEZ"]
        assert body["contact_phone"] == "3001234567"
        # Program and semester come from the profile when not sent.
        assert (body["program"], body["semester"]) == ("Ingeniería de Sistemas", "5")
        notification = Notification.objects.get(user=student)
        assert notification.event_type == EventType.REQUEST_CREATED
        assert "Recibimos tu solicitud" in notification.subject

    def test_needs_three_days_of_notice(self, student, payload):
        payload["desired_date"] = (timezone.localdate() + datetime.timedelta(days=2)).isoformat()

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "anticipación" in response.json()["desired_date"][0]
        assert not AdvisoryAppointment.objects.exists()

    def test_not_on_holidays(self, student, payload):
        Holiday.objects.create(date=NEXT_MONDAY, name="Festivo")

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "no es un día hábil" in response.json()["desired_date"][0]

    def test_inside_the_opening_hours(self, student, payload):
        AttentionSchedule.objects.create(
            day_of_week=0, opening_time=datetime.time(7), closing_time=datetime.time(10, 30)
        )

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "horario de atención" in response.json()["desired_date"][0]

    def test_inside_an_active_academic_period_when_there_are_any(self, student, payload):
        AcademicPeriod.objects.create(
            name="Otro", start_date=datetime.date(2000, 1, 1), end_date=datetime.date(2000, 6, 30)
        )

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "periodos académicos" in response.json()["desired_date"][0]

    def test_terms_must_be_accepted(self, student, payload):
        payload["accept_terms"] = False

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "accept_terms" in response.json()

    def test_members_must_match_the_group_size(self, student, payload):
        payload["members"] = []

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "1 integrante" in response.json()["members"][0]

    def test_a_small_group_only(self, student, payload):
        payload["group_size"] = 6
        payload["members"] = ["A", "B", "C", "D", "E"]

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "capacitación" in response.json()["group_size"][0]

    def test_students_need_program_and_semester(self, payload):
        user = make_user("sin.datos@unicesar.edu.co", "9100")

        response = client_for(user).post(URL, payload, format="json")

        assert response.status_code == 400
        assert set(response.json()) == {"program", "semester"}

    def test_teachers_do_not(self, payload):
        user = make_user("docente@unicesar.edu.co", "9101", user_type=UserType.TEACHER)

        assert client_for(user).post(URL, payload, format="json").status_code == 201

    def test_only_in_person_or_virtual(self, student, payload):
        payload["modality"] = Modality.HYBRID

        assert client_for(student).post(URL, payload, format="json").status_code == 400

    def test_inactive_topic(self, student, topic, payload):
        topic.is_active = False
        topic.save()

        response = client_for(student).post(URL, payload, format="json")

        assert response.status_code == 400
        assert "topic" in response.json()

    def test_lists_only_mine(self, student, topic):
        make_appointment(student, topic)
        make_appointment(make_user("otra@unicesar.edu.co", "9102"), topic)

        assert client_for(student).get(URL).json()["count"] == 1


class TestCancel:
    @pytest.mark.parametrize("status", [RequestStatus.PENDING, RequestStatus.APPROVED])
    def test_until_one_day_before(self, student, topic, status):
        appointment = make_appointment(student, topic, status)

        response = client_for(student).post(cancel_url(appointment))

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.CANCELLED
        assert response.json()["cancelled_at"] is not None

    def test_not_less_than_24_hours_before(self, student, topic):
        soon = timezone.localtime() + datetime.timedelta(hours=20)
        start = soon.time().replace(microsecond=0)
        appointment = make_appointment(
            student,
            topic,
            RequestStatus.APPROVED,
            day=soon.date(),
            start=start,
            end=datetime.time(23, 59, 59),
        )
        if start >= datetime.time(23, 59, 59):
            pytest.skip("Right before midnight the range does not fit in one day.")

        response = client_for(student).post(cancel_url(appointment))

        assert response.status_code == 400
        assert "24 horas" in str(response.json())
        assert status_of(appointment) == RequestStatus.APPROVED

    def test_a_pending_request_can_always_be_withdrawn(self, student, topic):
        tomorrow = timezone.localdate() + datetime.timedelta(days=1)
        appointment = make_appointment(student, topic, day=tomorrow)

        response = client_for(student).post(cancel_url(appointment))

        assert response.status_code == 200
        assert status_of(appointment) == RequestStatus.CANCELLED

    def test_a_finished_one_is_409(self, student, topic):
        appointment = make_appointment(student, topic, RequestStatus.COMPLETED)

        assert client_for(student).post(cancel_url(appointment)).status_code == 409

    def test_someone_elses_is_404(self, student, topic):
        appointment = make_appointment(make_user("otra@unicesar.edu.co", "9102"), topic)

        assert client_for(student).post(cancel_url(appointment)).status_code == 404


def rate_url(appointment):
    return reverse("advisories:appointment-rate", args=[appointment.pk])


class TestRate:
    def test_the_requester_rates_once_after_attending(self, student, topic):
        appointment = make_appointment(student, topic, RequestStatus.COMPLETED, attended=True)
        client = client_for(student)

        response = client.post(
            rate_url(appointment), {"quality_rating": 4, "comment": " Muy útil "}, format="json"
        )
        again = client.post(rate_url(appointment), {"quality_rating": 5}, format="json")

        assert response.status_code == 200, response.json()
        assert (response.json()["quality_rating"], response.json()["quality_comment"]) == (
            4,
            "Muy útil",
        )
        assert again.status_code == 400
        appointment.refresh_from_db()
        assert appointment.quality_rating == 4

    @pytest.mark.parametrize("rating", [0, 6, None])
    def test_from_1_to_5(self, student, topic, rating):
        appointment = make_appointment(student, topic, RequestStatus.COMPLETED, attended=True)
        body = {} if rating is None else {"quality_rating": rating}

        response = client_for(student).post(rate_url(appointment), body, format="json")

        assert response.status_code == 400

    @pytest.mark.parametrize("attended", [False, None])
    def test_only_if_the_facilitator_recorded_the_attendance(self, student, topic, attended):
        appointment = make_appointment(student, topic, RequestStatus.COMPLETED, attended=attended)

        response = client_for(student).post(rate_url(appointment), {"quality_rating": 5})

        assert response.status_code == 400

    def test_not_before_it_is_finished(self, student, topic):
        appointment = make_appointment(student, topic, RequestStatus.APPROVED)

        response = client_for(student).post(rate_url(appointment), {"quality_rating": 5})

        assert response.status_code == 409

    def test_someone_elses_is_404(self, student, topic):
        appointment = make_appointment(student, topic, RequestStatus.COMPLETED, attended=True)
        other = make_user("otro@unicesar.edu.co", "9999")

        response = client_for(other).post(rate_url(appointment), {"quality_rating": 5})

        assert response.status_code == 404


class TestReschedule:
    def test_cancels_at_once_and_opens_a_new_pending_request(
        self, student, topic, facilitator, django_capture_on_commit_callbacks
    ):
        old = make_appointment(
            student, topic, RequestStatus.APPROVED, facilitator=facilitator, group_size=1
        )
        new_day = NEXT_MONDAY + datetime.timedelta(days=2)

        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(student).post(
                reschedule_url(old),
                {"desired_date": new_day.isoformat(), "desired_time": "15:00"},
                format="json",
            )

        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["status"] == RequestStatus.PENDING
        assert body["rescheduled_from"] == old.pk
        assert body["desired_date"] == new_day.isoformat()
        assert body["scheduled_date"] is None and body["facilitator"] is None
        assert body["need_description"] == old.need_description
        assert status_of(old) == RequestStatus.CANCELLED
        history = ServiceRequest.objects.get(pk=old.service_request_id).history.last()
        assert f"nueva solicitud #{body['request_id']}" in history.reason
        notification = Notification.objects.get(service_request_id=body["request_id"])
        assert notification.event_type == EventType.REQUEST_MODIFIED

    def test_the_new_date_follows_the_same_rules(self, student, topic):
        old = make_appointment(student, topic)

        response = client_for(student).post(
            reschedule_url(old),
            {"desired_date": timezone.localdate().isoformat(), "desired_time": "15:00"},
            format="json",
        )

        assert response.status_code == 400
        assert status_of(old) == RequestStatus.PENDING

    def test_a_cancelled_one_is_409(self, student, topic):
        old = make_appointment(student, topic, RequestStatus.CANCELLED)

        response = client_for(student).post(
            reschedule_url(old),
            {"desired_date": NEXT_MONDAY.isoformat(), "desired_time": "15:00"},
            format="json",
        )

        assert response.status_code == 409
