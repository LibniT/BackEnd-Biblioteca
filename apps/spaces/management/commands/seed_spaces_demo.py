"""Demo data for the space reservation inbox and blocks (HU-19 / HU-20).

Local use only: the demo users share a known password, so the command refuses to
run with DEBUG=False. It is idempotent: it only creates what is missing and never
deletes or overwrites existing rows (an existing user keeps its password).

    python manage.py seed_spaces_demo
"""

import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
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

# (email, institutional_id, first_name, last_name, user_type, role)
USERS = [
    (
        "admin@unicesar.edu.co",
        "9001",
        "Administrador",
        "Demo",
        UserType.ADMINISTRATIVE,
        "Administrador",
    ),
    (
        "staff@unicesar.edu.co",
        "9002",
        "Personal",
        "Espacios",
        UserType.ADMINISTRATIVE,
        "Personal de espacios",
    ),
    (
        "estudiante@unicesar.edu.co",
        "1001",
        "Estudiante",
        "Demo",
        UserType.STUDENT,
        "Usuario",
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
        "(solo para entornos locales; no borra nada)."
    )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "seed_spaces_demo solo se ejecuta con DEBUG=True: crea usuarios con una "
                "contraseña conocida y no debe usarse en producción."
            )
        self.summary: dict[str, list[int]] = {}
        with transaction.atomic():
            spaces = self.seed_spaces()
            users = self.seed_users()
            self.seed_reservations(spaces, users)
            self.seed_block(spaces, users)
        self.print_summary()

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
        for email, institutional_id, first_name, last_name, user_type, role_name in USERS:
            try:
                role = Role.objects.get(name=role_name)
            except Role.DoesNotExist as exc:
                raise CommandError(
                    f'No existe el rol "{role_name}". Ejecuta primero: python manage.py migrate'
                ) from exc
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
            _, created = UserRole.objects.get_or_create(user=user, role=role)
            self.count("Roles asignados", created)
            users[role_name] = user
        return users

    def seed_reservations(self, spaces: dict[str, Space], users: dict[str, User]) -> None:
        student = users["Usuario"]
        staff = users["Personal de espacios"]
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
        for space_name, date, start_time, end_time, status, purpose, attendees in reservations:
            space = spaces[space_name]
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
        admin = users["Administrador"]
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
        self.stdout.write(
            self.style.SUCCESS(
                f"Listo. Usuarios de demo: {', '.join(u[0] for u in USERS)} "
                f"(contraseña: {DEMO_PASSWORD}, solo para entornos locales; los que ya "
                f"existían conservan la suya)."
            )
        )
