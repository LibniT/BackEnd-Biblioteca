"""Demo data for the space reservation inbox and blocks (HU-19 / HU-20).

Local use only: the demo users share a known password, so the command refuses to
run with DEBUG=False. It is idempotent: it only creates what is missing and never
deletes or overwrites existing rows (an existing user keeps its password).

    python manage.py seed_spaces_demo

To repeat a demo after its reservations were approved, rejected or cancelled:

    python manage.py seed_spaces_demo --reset

--reset first deletes ONLY what belongs to the demo users, and then seeds again. A
demo user is one of the USERS e-mails that still has DEMO_PASSWORD; real
institutional users (unusable password) or an account with another password never
match. For those users it deletes:
  - their space reservation requests (with their SpaceReservation and status history),
  - the notifications sent to them or about those requests,
  - the blocks they created.
Spaces, opening hours, users and roles are kept. Reservations of other users that a
demo block cancelled stay cancelled: reset cannot know their previous state.
"""

import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import (
    DayOfWeek,
    RequestStatus,
    RequestType,
    Role,
    ServiceRequest,
    ServiceRequestHistory,
    User,
    UserRole,
    UserType,
)
from apps.notifications.models import Notification
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceSchedule, SpaceStatus

DEMO_PASSWORD = "Demo1234!"

SPACES = [
    (
        "Biblioteca",
        40,
        "Sala general de lectura y estudio de la Biblioteca CRAI.",
    ),
    (
        "Sala de Juntas",
        12,
        "Sala para reuniones, sustentaciones y trabajo en grupo, con pantalla y videobeam.",
    ),
    (
        "Hemeroteca",
        20,
        "Sala de consulta de revistas, periódicos y publicaciones seriadas.",
    ),
]

WEEKDAYS = [
    DayOfWeek.MONDAY,
    DayOfWeek.TUESDAY,
    DayOfWeek.WEDNESDAY,
    DayOfWeek.THURSDAY,
    DayOfWeek.FRIDAY,
]
WEEKDAY_HOURS = (datetime.time(7, 0), datetime.time(18, 0))
SATURDAY_HOURS = (datetime.time(8, 0), datetime.time(12, 0))

# (email, institutional_id, first_name, last_name, user_type, role code; None = no role)
USERS = [
    (
        "admin@unicesar.edu.co",
        "9001",
        "Administrador",
        "Demo",
        UserType.ADMINISTRATIVE,
        "administrador",
    ),
    (
        "staff@unicesar.edu.co",
        "9002",
        "Personal",
        "Espacios",
        UserType.ADMINISTRATIVE,
        "gestor_espacios",
    ),
    (
        "estudiante@unicesar.edu.co",
        "1001",
        "Estudiante",
        "Demo",
        UserType.STUDENT,
        None,
    ),
]

CREATED_REASON = "Solicitud creada por el usuario (datos de demostración)."
APPROVED_REASON = "Reserva aprobada (datos de demostración)."
BLOCK_REASON = "Mantenimiento programado (datos de demostración)."


def next_weekdays(start: datetime.date, count: int) -> list[datetime.date]:
    """The next `count` Monday-to-Friday dates after `start`, so the demo reservations
    always fall on days the spaces are open."""
    days = []
    day = start
    while len(days) < count:
        day += datetime.timedelta(days=1)
        if day.weekday() < 5:
            days.append(day)
    return days


class Command(BaseCommand):
    help = (
        "Crea datos de demostración de espacios, usuarios, reservas y un bloqueo "
        "(solo para entornos locales). Sin --reset no borra nada."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help=(
                "Antes de sembrar, borra las reservas, notificaciones y bloqueos de los "
                "usuarios de demo (correo de demo y contraseña de demo) para repetir la demo."
            ),
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "seed_spaces_demo solo se ejecuta con DEBUG=True: crea usuarios con una "
                "contraseña conocida y no debe usarse en producción."
            )
        self.summary: dict[str, list[int]] = {}
        with transaction.atomic():
            if options["reset"]:
                self.reset_demo_data()
            spaces = self.seed_spaces()
            users = self.seed_users()
            self.seed_reservations(spaces, users)
            self.seed_block(spaces, users)
        self.print_summary()

    # --- Reset -----------------------------------------------------------------------

    def demo_users(self) -> list[User]:
        """USERS e-mails that still have the demo password (see the module docstring)."""
        candidates = User.objects.filter(email__in=[row[0] for row in USERS])
        return [user for user in candidates if user.check_password(DEMO_PASSWORD)]

    def reset_demo_data(self) -> None:
        users = self.demo_users()
        requests = ServiceRequest.objects.filter(
            request_type=RequestType.SPACE_RESERVATION, requester__in=users
        )
        notifications, _ = Notification.objects.filter(
            Q(user__in=users) | Q(service_request__in=requests)
        ).delete()
        reservations = SpaceReservation.objects.filter(service_request__in=requests).count()
        # Deleting the request cascades to its SpaceReservation and its history.
        requests.delete()
        blocks, _ = SpaceBlock.objects.filter(created_by__in=users).delete()
        owners = ", ".join(user.email for user in users) or "ningún usuario de demo"
        self.stdout.write(
            f"Reset: {reservations} reservas, {notifications} notificaciones y {blocks} "
            f"bloqueos de demo borrados ({owners})."
        )

    # --- Steps -----------------------------------------------------------------------

    def seed_spaces(self) -> dict[str, Space]:
        spaces = {}
        for name, capacity, description in SPACES:
            space, created = Space.objects.get_or_create(
                name=name,
                defaults={
                    "capacity": capacity,
                    "description": description,
                    "status": SpaceStatus.ACTIVE,
                    "requires_approval": True,
                },
            )
            self.count("Espacios", created)
            spaces[name] = space
            hours = [(day, *WEEKDAY_HOURS) for day in WEEKDAYS]
            hours.append((DayOfWeek.SATURDAY, *SATURDAY_HOURS))
            for day, start_time, end_time in hours:
                _, created = SpaceSchedule.objects.get_or_create(
                    space=space,
                    day_of_week=day,
                    start_time=start_time,
                    defaults={"end_time": end_time},
                )
                self.count("Horarios", created)
        return spaces

    def seed_users(self) -> dict[str, User]:
        users = {}
        for email, institutional_id, first_name, last_name, user_type, role_code in USERS:
            role = Role.objects.filter(code=role_code).first() if role_code else None
            if role_code and role is None:
                raise CommandError(
                    f'No existe el rol "{role_code}". Ejecuta primero: python manage.py migrate'
                )
            user = User.objects.filter(email=email).first()
            if user is None:
                if User.objects.filter(institutional_id=institutional_id).exists():
                    raise CommandError(
                        f"La identificación {institutional_id} ya pertenece a otro usuario; "
                        f"no se puede crear {email}."
                    )
                user = User.objects.create_user(
                    email=email,
                    password=DEMO_PASSWORD,
                    institutional_id=institutional_id,
                    first_name=first_name,
                    last_name=last_name,
                    user_type=user_type,
                )
                self.count("Usuarios", True)
            else:
                self.count("Usuarios", False)
            if role:
                _, created = UserRole.objects.get_or_create(user=user, role=role)
                self.count("Roles asignados", created)
            # The community has no role: the student is "comunidad".
            users[role_code or "comunidad"] = user
        return users

    def seed_reservations(self, spaces: dict[str, Space], users: dict[str, User]) -> None:
        student = users["comunidad"]
        staff = users["gestor_espacios"]
        first_day, second_day = next_weekdays(timezone.localdate(), 2)
        reservations = [
            # (space, date, start, end, status, purpose, attendees)
            (
                "Biblioteca",
                first_day,
                datetime.time(9, 0),
                datetime.time(11, 0),
                RequestStatus.PENDING,
                "Sesión de estudio grupal (para aprobar o rechazar en la demo).",
                15,
            ),
            (
                "Sala de Juntas",
                first_day,
                datetime.time(14, 0),
                datetime.time(16, 0),
                RequestStatus.PENDING,
                "Reunión del semillero de investigación (para rechazar con motivo).",
                8,
            ),
            (
                "Biblioteca",
                second_day,
                datetime.time(10, 0),
                datetime.time(12, 0),
                RequestStatus.APPROVED,
                "Taller de normas APA (para cancelar con motivo).",
                25,
            ),
        ]
        self.demo_slots = []
        for space_name, date, start_time, end_time, status, purpose, attendees in reservations:
            space = spaces[space_name]
            self.demo_slots.append((space, date, start_time, end_time))
            exists = SpaceReservation.objects.filter(
                space=space, date=date, start_time=start_time, end_time=end_time
            ).exists()
            self.count("Reservas", not exists)
            if exists:
                continue
            # Rows are created directly (not through create_space_reservation) so the
            # demo does not send e-mails.
            service_request = ServiceRequest.objects.create(
                requester=student,
                request_type=RequestType.SPACE_RESERVATION,
                status=status,
            )
            SpaceReservation.objects.create(
                service_request=service_request,
                space=space,
                date=date,
                start_time=start_time,
                end_time=end_time,
                purpose=purpose,
                estimated_attendees=attendees,
            )
            ServiceRequestHistory.objects.create(
                request=service_request,
                previous_status="",
                new_status=RequestStatus.PENDING,
                changed_by=student,
                reason=CREATED_REASON,
            )
            if status == RequestStatus.APPROVED:
                ServiceRequestHistory.objects.create(
                    request=service_request,
                    previous_status=RequestStatus.PENDING,
                    new_status=RequestStatus.APPROVED,
                    changed_by=staff,
                    reason=APPROVED_REASON,
                )

    def seed_block(self, spaces: dict[str, Space], users: dict[str, User]) -> None:
        admin = users["administrador"]
        block_day = next_weekdays(timezone.localdate(), 3)[-1]
        _, created = SpaceBlock.objects.get_or_create(
            space=spaces["Hemeroteca"],
            start_date=block_day,
            end_date=block_day,
            start_time=None,
            end_time=None,
            defaults={"reason": BLOCK_REASON, "created_by": admin, "updated_by": admin},
        )
        self.count("Bloqueos", created)

    # --- Output ----------------------------------------------------------------------

    def count(self, label: str, created: bool) -> None:
        counts = self.summary.setdefault(label, [0, 0])
        counts[0 if created else 1] += 1

    def print_summary(self) -> None:
        self.stdout.write("Datos de demostración de espacios:")
        for label, (created, existing) in self.summary.items():
            self.stdout.write(f"  {label}: {created} creados, {existing} ya existían")
        # Dates are relative to today, so the demo script needs them (and the ids).
        self.stdout.write("Reservas de demo (id · espacio · fecha · horario · estado):")
        for space, date, start_time, end_time in self.demo_slots:
            reservation = (
                SpaceReservation.objects.filter(
                    space=space, date=date, start_time=start_time, end_time=end_time
                )
                .select_related("service_request")
                .first()
            )
            self.stdout.write(
                f"  #{reservation.pk} · {space.name} · {date.isoformat()} · "
                f"{start_time:%H:%M}-{end_time:%H:%M} · {reservation.service_request.status}"
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Listo. Usuarios de demo: {', '.join(u[0] for u in USERS)} "
                f"(contraseña: {DEMO_PASSWORD}, solo para entornos locales; los que ya "
                f"existían conservan la suya)."
            )
        )
