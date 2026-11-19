"""HU-12 · Estados de una solicitud de capacitación y sus transiciones (CA1-CA4)."""

import datetime

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.core.models import Permission, RequestStatus, Role, ServiceRequestHistory
from apps.notifications.models import EventType, Notification
from apps.statistics.models import StatisticalRecord
from apps.system_config.models import Holiday
from apps.trainings.services import (
    ACCEPT_DATE,
    APPROVE,
    ASSIGN,
    CANCEL,
    CANCEL_OWN,
    CLOSE,
    DECLINE_DATE,
    PROPOSE_DATE,
    REJECT,
    REQUESTER_ACTIONS,
    TRANSITIONS,
    InvalidTransition,
    transition,
)
from apps.trainings.tests.conftest import TEN, a_business_day, make_training, make_user

pytestmark = pytest.mark.django_db

ALL_STATUSES = list(RequestStatus)
NOON = datetime.time(12, 0)


def valid_data(action, staff):
    """The data each action needs to succeed."""
    return {
        REJECT: {"reason": "No hay salas disponibles."},
        CANCEL: {"reason": "El grupo ya no la necesita."},
        CANCEL_OWN: {"reason": "El grupo ya no la necesita."},
        PROPOSE_DATE: {"proposed_date": a_business_day(), "proposed_time": NOON},
        ASSIGN: {"responsible": staff},
        CLOSE: {"responsible": staff, "result": "Se explicó Scopus.", "actual_participants": 20},
    }.get(action, {})


def status_of(training):
    training.service_request.refresh_from_db()
    return training.service_request.status


class TestTransitionMap:
    @pytest.mark.parametrize(
        ("action", "source"),
        [(action, source) for action, (sources, _) in TRANSITIONS.items() for source in sources],
    )
    def test_every_allowed_transition_works(self, action, source, requester, staff):
        training = make_training(requester, status=source)
        actor = requester if action in REQUESTER_ACTIONS else staff
        if action in (ACCEPT_DATE, DECLINE_DATE):
            training.proposed_date, training.proposed_time = a_business_day(), NOON
            training.save()

        transition(training, action, actor, **valid_data(action, staff))

        target = TRANSITIONS[action][1] or source
        assert status_of(training) == target
        history = ServiceRequestHistory.objects.filter(request=training.service_request).last()
        assert (history.previous_status, history.new_status) == (source, target)
        assert history.changed_by == actor

    @pytest.mark.parametrize(
        ("action", "source"),
        [
            (action, source)
            for action, (sources, _) in TRANSITIONS.items()
            for source in ALL_STATUSES
            if source not in sources
        ],
    )
    def test_every_other_transition_is_a_conflict(self, action, source, requester, staff):
        training = make_training(requester, status=source)
        actor = requester if action in REQUESTER_ACTIONS else staff

        with pytest.raises(InvalidTransition) as error:
            transition(training, action, actor, **valid_data(action, staff))

        assert error.value.status_code == 409
        assert "No se puede" in str(error.value.detail)
        assert status_of(training) == source
        assert not ServiceRequestHistory.objects.filter(request=training.service_request).exists()

    def test_unknown_action_is_a_programming_error(self, requester, staff):
        with pytest.raises(ValueError):
            transition(make_training(requester), "archive", staff)


class TestCA1Decisions:
    def test_approve_notifies_the_requester(
        self, requester, staff, django_capture_on_commit_callbacks
    ):
        training = make_training(requester)

        with django_capture_on_commit_callbacks(execute=True):
            transition(training, APPROVE, staff)

        assert status_of(training) == RequestStatus.APPROVED
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [requester.email]
        assert "fue aprobada" in mail.outbox[0].subject

    def test_propose_date_keeps_the_date_until_the_user_answers(self, requester, staff):
        training = make_training(requester)
        original = training.desired_date
        new_day = a_business_day() + datetime.timedelta(days=7)

        training = transition(
            training, PROPOSE_DATE, staff, proposed_date=new_day, proposed_time=NOON
        )

        assert status_of(training) == RequestStatus.RESCHEDULE_PROPOSED
        assert (training.proposed_date, training.proposed_time) == (new_day, NOON)
        assert training.desired_date == original
        assert Notification.objects.get().event_type == EventType.RESCHEDULE_PROPOSED

    def test_propose_date_rejects_a_past_date(self, requester, staff):
        with pytest.raises(ValidationError) as error:
            transition(
                make_training(requester),
                PROPOSE_DATE,
                staff,
                proposed_date=datetime.date(2020, 1, 6),
                proposed_time=NOON,
            )
        assert "proposed_date" in error.value.detail

    def test_propose_date_on_a_holiday_suggests_another_day(self, requester, staff):
        day = a_business_day()
        Holiday.objects.create(date=day, name="Festivo de prueba")

        with pytest.raises(ValidationError) as error:
            transition(
                make_training(requester), PROPOSE_DATE, staff, proposed_date=day, proposed_time=NOON
            )

        assert "no es un día hábil" in str(error.value.detail["proposed_date"][0])
        assert "Fecha sugerida" in str(error.value.detail["proposed_date"][0])


class TestCA2RejectNeedsAReason:
    @pytest.mark.parametrize("reason", ["", "   ", None])
    def test_reject_without_reason_is_refused(self, requester, staff, reason):
        training = make_training(requester)

        with pytest.raises(ValidationError) as error:
            transition(training, REJECT, staff, reason=reason)

        assert error.value.detail["reason"] == ["Indica el motivo del rechazo."]
        assert status_of(training) == RequestStatus.PENDING

    def test_reject_records_the_reason_and_closes(self, requester, staff):
        training = make_training(requester)

        transition(training, REJECT, staff, reason="No hay salas disponibles.")

        training.service_request.refresh_from_db()
        assert training.service_request.closed_at is not None
        assert training.service_request.history.last().reason == "No hay salas disponibles."

    def test_cancel_without_reason_is_refused(self, requester, staff):
        with pytest.raises(ValidationError):
            transition(make_training(requester), CANCEL, staff, reason="")


class TestCA3AssignRecordAndClose:
    def test_close_saves_the_result_and_notifies(
        self, requester, staff, django_capture_on_commit_callbacks
    ):
        training = make_training(requester, status=RequestStatus.APPROVED)

        with django_capture_on_commit_callbacks(execute=True):
            training = transition(
                training,
                CLOSE,
                staff,
                responsible=staff,
                result="Se explicó Scopus.",
                actual_participants=18,
            )

        assert status_of(training) == RequestStatus.COMPLETED
        assert training.responsible == staff
        assert training.result == "Se explicó Scopus."
        assert training.actual_participants == 18
        assert training.held_at is not None
        assert "quedó cerrada" in mail.outbox[0].subject
        assert StatisticalRecord.objects.get().final_status == RequestStatus.COMPLETED

    def test_close_uses_the_assigned_responsible(self, requester, staff):
        training = make_training(requester, status=RequestStatus.APPROVED)
        transition(training, ASSIGN, staff, responsible=staff)

        training = transition(training, CLOSE, staff, result="Listo.", actual_participants=0)

        assert training.responsible == staff

    def test_close_without_responsible_is_refused(self, requester, staff):
        training = make_training(requester, status=RequestStatus.APPROVED)

        with pytest.raises(ValidationError) as error:
            transition(training, CLOSE, staff, result="Listo.", actual_participants=5)

        assert "responsible" in error.value.detail

    @pytest.mark.parametrize(
        ("data", "field"),
        [
            ({"result": "", "actual_participants": 5}, "result"),
            ({"result": "Listo.", "actual_participants": None}, "actual_participants"),
            ({"result": "Listo.", "actual_participants": -1}, "actual_participants"),
        ],
    )
    def test_close_needs_result_and_participants(self, requester, staff, data, field):
        training = make_training(requester, status=RequestStatus.APPROVED)

        with pytest.raises(ValidationError) as error:
            transition(training, CLOSE, staff, responsible=staff, **data)

        assert field in error.value.detail
        assert status_of(training) == RequestStatus.APPROVED

    def test_assign_keeps_the_status_and_leaves_a_trace(self, requester, staff):
        training = make_training(requester)

        training = transition(training, ASSIGN, staff, responsible=staff)

        assert training.responsible == staff
        assert status_of(training) == RequestStatus.PENDING
        assert "Marta" in training.service_request.history.last().reason
        assert not Notification.objects.exists()

    def test_responsible_must_be_training_staff(self, requester, staff):
        outsider = make_user("otro@unicesar.edu.co")

        with pytest.raises(ValidationError) as error:
            transition(make_training(requester), ASSIGN, staff, responsible=outsider)

        assert "responsible" in error.value.detail

    def test_inactive_staff_cannot_be_responsible(self, requester, staff):
        former = make_user("antes@unicesar.edu.co", role="facilitador", is_active=False)

        with pytest.raises(ValidationError):
            transition(make_training(requester), ASSIGN, staff, responsible=former)


class TestCA4ProposedDateNeedsTheUser:
    def proposed(self, requester):
        training = make_training(requester, status=RequestStatus.RESCHEDULE_PROPOSED)
        training.proposed_date = a_business_day() + datetime.timedelta(days=7)
        training.proposed_time = NOON
        training.save()
        return training

    def test_accepting_moves_the_date_and_approves(self, requester):
        training = self.proposed(requester)
        proposed_date = training.proposed_date

        training = transition(training, ACCEPT_DATE, requester)

        assert status_of(training) == RequestStatus.APPROVED
        assert (training.desired_date, training.desired_time) == (proposed_date, NOON)
        assert training.proposal_accepted is True

    def test_declining_goes_back_to_pending(self, requester):
        training = self.proposed(requester)
        original = training.desired_date

        training = transition(training, DECLINE_DATE, requester)

        assert status_of(training) == RequestStatus.PENDING
        assert training.desired_date == original
        assert training.proposal_accepted is False

    @pytest.mark.parametrize("action", [ACCEPT_DATE, DECLINE_DATE])
    def test_only_the_requester_answers(self, requester, staff, action):
        training = self.proposed(requester)

        with pytest.raises(NotFound):
            transition(training, action, staff)

        assert status_of(training) == RequestStatus.RESCHEDULE_PROPOSED

    def test_staff_can_reject_while_waiting_for_the_user(self, requester, staff):
        training = self.proposed(requester)

        transition(training, REJECT, staff, reason="Se venció el plazo.")

        assert status_of(training) == RequestStatus.REJECTED


def test_manage_permission_goes_to_admin_and_facilitator():
    permission = Permission.objects.get(code="trainings.manage_requests")
    roles = set(
        Role.objects.filter(role_permissions__permission=permission).values_list("code", flat=True)
    )
    assert roles == {"administrador", "facilitador"}


def test_desired_time_is_kept_when_the_proposal_is_declined(requester):
    training = make_training(requester, status=RequestStatus.RESCHEDULE_PROPOSED)
    training.proposed_date, training.proposed_time = a_business_day(), NOON
    training.save()

    training = transition(training, DECLINE_DATE, requester)

    assert training.desired_time == TEN


class TestRequesterCancellationDeadline:
    """Table 2.5: the requester cancels until 1 day before; the staff at any time."""

    def test_the_requester_cannot_cancel_less_than_24_hours_before(self, requester, staff):
        soon = timezone.localtime() + datetime.timedelta(hours=20)
        training = make_training(
            requester,
            RequestStatus.APPROVED,
            desired_date=soon.date(),
            desired_time=soon.time().replace(microsecond=0),
        )

        with pytest.raises(ValidationError) as error:
            transition(training, CANCEL_OWN, requester, reason="Ya no")

        assert "24 horas" in str(error.value.detail)
        assert status_of(training) == RequestStatus.APPROVED

    def test_a_request_not_approved_yet_can_always_be_withdrawn(self, requester, staff):
        soon = timezone.localtime() + datetime.timedelta(hours=20)
        training = make_training(
            requester, desired_date=soon.date(), desired_time=soon.time().replace(microsecond=0)
        )

        transition(training, CANCEL_OWN, requester, reason="Ya no")

        assert status_of(training) == RequestStatus.CANCELLED

    def test_the_staff_can_still_cancel(self, requester, staff):
        soon = timezone.localtime() + datetime.timedelta(hours=20)
        training = make_training(
            requester, desired_date=soon.date(), desired_time=soon.time().replace(microsecond=0)
        )

        transition(training, CANCEL, staff, reason="Se canceló el evento.")

        assert status_of(training) == RequestStatus.CANCELLED
