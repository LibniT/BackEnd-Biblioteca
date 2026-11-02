import pytest
from django.core.cache import cache
from django.db import connection
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def _clear_cache():
    """The login throttle counts requests in the cache; each test starts from zero."""
    cache.clear()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def _restore_seeded_rows(django_db_blocker):
    yield
    with django_db_blocker.unblock():
        connection.creation.deserialize_db_from_string(connection._test_serialized_contents)


@pytest.fixture
def committed_db(_restore_seeded_rows, transactional_db, django_db_serialized_rollback):
    """A database whose writes are really committed, for tests with several connections
    (concurrency). Use it in a module without a django_db mark.

    The flush that empties the tables at the end also removes the rows the data
    migrations seed (roles, permissions, e-mail templates), and the next run with
    --reuse-db would start without them. django_db_serialized_rollback keeps a copy
    and _restore_seeded_rows, set up first so it is torn down after the flush, puts
    it back.
    """
