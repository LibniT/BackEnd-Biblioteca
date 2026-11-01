"""HU-12 · Two staff members deciding the same request at the same time."""

import threading

from django.db import connection

from apps.core.models import RequestStatus, ServiceRequestHistory
from apps.trainings.services import APPROVE, REJECT, InvalidTransition, transition
from apps.trainings.tests.conftest import make_training, make_user


def test_two_simultaneous_decisions_only_one_wins(committed_db):
    requester = make_user("estudiante@unicesar.edu.co")
    staff = [make_user(f"staff{i}@unicesar.edu.co", role="Personal autorizado") for i in range(2)]
    training = make_training(requester)
    barrier = threading.Barrier(2)
    results = []

    def decide(actor, action, data):
        try:
            barrier.wait()
            transition(training, action, actor, **data)
            results.append(action)
        except InvalidTransition:
            results.append("conflict")
        finally:
            connection.close()

    threads = [
        threading.Thread(target=decide, args=(staff[0], APPROVE, {})),
        threading.Thread(target=decide, args=(staff[1], REJECT, {"reason": "Sin cupo."})),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert "conflict" in results
    assert len(results) == 2
    training.service_request.refresh_from_db()
    assert training.service_request.status in (RequestStatus.APPROVED, RequestStatus.REJECTED)
    assert ServiceRequestHistory.objects.filter(request=training.service_request).count() == 1
