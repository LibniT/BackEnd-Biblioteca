"""HU-22 · Two people requesting the last tablet at the same time."""

import threading

from django.db import connection

from apps.tablets.services import NoTabletAvailable, request_loan
from apps.tablets.tests.conftest import EIGHT, NEXT_MONDAY, make_tablet, make_user


def test_two_simultaneous_requests_for_the_last_tablet(committed_db):
    """HU-22: only one of two people asking at once for the last tablet gets it."""
    make_tablet("T-01")
    users = [make_user(f"u{i}@unicesar.edu.co", f"85{i}") for i in range(2)]
    barrier = threading.Barrier(2)
    results = []

    def request(user):
        try:
            barrier.wait()
            request_loan(user, NEXT_MONDAY, EIGHT)
            results.append("lent")
        except NoTabletAvailable:
            results.append("none")
        finally:
            connection.close()

    threads = [threading.Thread(target=request, args=(user,)) for user in users]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == ["lent", "none"]
