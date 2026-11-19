"""Name the library administrator: one holder of the `administrador` role at a time.

The role is not assigned from the app (rbac.assign_role refuses it), so whoever runs the
server names it here. The previous holder loses it. The technical superuser is separate.

    python manage.py set_library_admin nombre.apellido@unicesar.edu.co
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import Role, User, UserRole
from apps.core.rbac import ADMIN_ROLE_CODE


class Command(BaseCommand):
    help = "Nombra al administrador de la biblioteca y se lo quita a quien lo tuviera."

    def add_arguments(self, parser):
        parser.add_argument("email", help="Correo institucional del nuevo administrador.")

    def handle(self, *args, email, **options):
        user = User.objects.filter(email__iexact=email.strip()).first()
        if user is None:
            raise CommandError(f"No existe un usuario con el correo {email}.")
        if not user.is_active:
            raise CommandError(f"La cuenta {user.email} está desactivada.")
        role = Role.objects.get(code=ADMIN_ROLE_CODE)

        with transaction.atomic():
            previous = list(
                UserRole.objects.filter(role=role)
                .exclude(user=user)
                .values_list("user__email", flat=True)
            )
            UserRole.objects.filter(role=role).exclude(user=user).delete()
            UserRole.objects.get_or_create(user=user, role=role)

        self.stdout.write(f"{user.email} es ahora el administrador de la biblioteca.")
        if previous:
            self.stdout.write(f"Dejan de serlo: {', '.join(sorted(previous))}.")
