"""Three staff roles (core.0004) and the set_library_admin command."""

import importlib
from io import StringIO

import pytest
from django.apps import apps
from django.core.management import CommandError, call_command

from apps.core.models import Role, User, UserRole, UserType
from apps.core.rbac import ADMIN_ROLE_CODE, FACILITATOR_ROLE_CODE

pytestmark = pytest.mark.django_db

restructure = importlib.import_module("apps.core.migrations.0004_restructure_roles").restructure


def make_user(email, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.ADMINISTRATIVE)
    return User.objects.create_user(email=email, institutional_id=email.split("@")[0], **extra)


def role_codes(user):
    return User.objects.get(pk=user.pk).get_role_codes()


class TestRestructureMigration:
    def test_old_roles_move_or_disappear(self):
        trainer = make_user("formacion@unicesar.edu.co")
        loans = make_user("prestamos@unicesar.edu.co")
        community = make_user("comunidad@unicesar.edu.co")
        for user, name in [
            (trainer, "Personal autorizado"),
            (loans, "Responsable de préstamos"),
            (community, "Usuario"),
        ]:
            old, _ = Role.objects.get_or_create(name=name, defaults={"code": f"viejo-{user.pk}"})
            UserRole.objects.create(user=user, role=old)

        restructure(apps, None)

        assert role_codes(trainer) == {FACILITATOR_ROLE_CODE}
        assert User.objects.get(pk=trainer.pk).has_perm("trainings.manage_requests")
        assert role_codes(loans) == set()
        assert role_codes(community) == set()
        assert set(Role.objects.values_list("code", flat=True)) == {
            "administrador",
            "facilitador",
            "gestor_espacios",
        }

    def test_running_it_again_changes_nothing(self):
        before = list(Role.objects.order_by("code").values_list("code", "name"))
        restructure(apps, None)
        assert list(Role.objects.order_by("code").values_list("code", "name")) == before


class TestSetLibraryAdmin:
    def run(self, email):
        out = StringIO()
        call_command("set_library_admin", email, stdout=out)
        return out.getvalue()

    def test_names_one_holder_and_removes_the_previous_one(self):
        previous = make_user("antes@unicesar.edu.co")
        UserRole.objects.create(user=previous, role=Role.objects.get(code=ADMIN_ROLE_CODE))
        new = make_user("nueva@unicesar.edu.co")

        output = self.run("NUEVA@unicesar.edu.co")

        assert role_codes(new) == {ADMIN_ROLE_CODE}
        assert role_codes(previous) == set()
        assert "antes@unicesar.edu.co" in output

    def test_running_it_twice_keeps_the_holder(self):
        user = make_user("nueva@unicesar.edu.co")
        self.run(user.email)
        self.run(user.email)
        assert UserRole.objects.filter(role__code=ADMIN_ROLE_CODE).count() == 1

    @pytest.mark.parametrize("active", [True, False])
    def test_unknown_or_inactive_user_fails(self, active):
        make_user("inactiva@unicesar.edu.co", is_active=False)
        email = "nadie@unicesar.edu.co" if active else "inactiva@unicesar.edu.co"
        with pytest.raises(CommandError):
            self.run(email)
