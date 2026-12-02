"""Two approvals of the same account request at once (each thread has its own connection)."""

import threading

from django.db import connection
from rest_framework.exceptions import APIException

from apps.core.models import User, UserType
from apps.core.rbac import approve_user


def test_two_simultaneous_approvals_activate_once(committed_db):
    admin = User.objects.create_user(
        email="admin@unicesar.edu.co",
        institutional_id="9001",
        first_name="Bea",
        last_name="Ruiz",
        user_type=UserType.ADMINISTRATIVE,
    )
    pending = User.objects.create_user(
        email="luis@unicesar.edu.co",
        institutional_id="2001",
        first_name="Luis",
        last_name="Gil",
        user_type=UserType.TEACHER,
        is_active=False,
        approved_at=None,
    )
    barrier = threading.Barrier(2)
    outcomes = []

    def approve():
        try:
            barrier.wait()
            approve_user(user_id=pending.pk, approved_by=admin)
            outcomes.append(204)
        except APIException as exc:
            outcomes.append(exc.status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=approve) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(outcomes) == [204, 409]
    pending.refresh_from_db()
    assert pending.is_active and pending.approved_by == admin
