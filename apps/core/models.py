import uuid

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Exists, Q
from django.utils import timezone

# --- Abstract base models -----------------------------------------------------


class TimeStampedModel(models.Model):
    """Abstract base model: every table gets created_at and updated_at."""

    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        abstract = True


class ActiveModel(TimeStampedModel):
    """Abstract: lets a record be deactivated instead of deleted (RF-04, RF-09)."""

    is_active = models.BooleanField("activo", default=True)

    class Meta:
        abstract = True


class AuditModel(TimeStampedModel):
    """Abstract: who created and who last modified the record (traceability)."""

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="modificado por",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        abstract = True


# --- Shared choices -------------------------------------------------------------


class DayOfWeek(models.IntegerChoices):
    MONDAY = 0, "Lunes"
    TUESDAY = 1, "Martes"
    WEDNESDAY = 2, "Miércoles"
    THURSDAY = 3, "Jueves"
    FRIDAY = 4, "Viernes"
    SATURDAY = 5, "Sábado"
    SUNDAY = 6, "Domingo"


class Modality(models.TextChoices):
    IN_PERSON = "IN_PERSON", "Presencial"
    VIRTUAL = "VIRTUAL", "Virtual"
    HYBRID = "HYBRID", "Híbrida"


# --- Users, roles and permissions (RF-05, RF-06, RF-07) --------------------------


class UserType(models.TextChoices):
    STUDENT = "STUDENT", "Estudiante"
    TEACHER = "TEACHER", "Docente"
    ADMINISTRATIVE = "ADMINISTRATIVE", "Administrativo"


class Campus(models.TextChoices):
    """Sede of the University where the person studies or works."""

    VALLEDUPAR = "VALLEDUPAR", "Valledupar"
    AGUACHICA = "AGUACHICA", "Aguachica"


class EducationLevel(models.TextChoices):
    UNDERGRADUATE = "UNDERGRADUATE", "Pregrado"
    POSTGRADUATE = "POSTGRADUATE", "Posgrado"
    OTHER = "OTHER", "Otro"


class RequesterData(models.Model):
    """The requester's data as confirmed in the request form ("Tus datos").

    A copy taken when the request is made: the form comes prefilled from the profile
    and the person can correct it. Name, e-mail and identification come from the account.
    """

    contact_phone = models.CharField("teléfono de contacto", max_length=20, blank=True)
    campus = models.CharField("sede", max_length=20, choices=Campus.choices, blank=True)
    education_level = models.CharField(
        "nivel de formación", max_length=20, choices=EducationLevel.choices, blank=True
    )
    faculty = models.CharField("facultad", max_length=150, blank=True)
    program = models.CharField("programa académico", max_length=150, blank=True)
    semester = models.CharField("semestre", max_length=10, blank=True)

    class Meta:
        abstract = True


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("El correo electrónico es obligatorio.")
        user = self.model(email=self.normalize_email(email).lower(), **extra_fields)
        if password:
            user.set_password(password)
        else:
            # Institutional users authenticate with the University's provider.
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("user_type", UserType.ADMINISTRATIVE)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("El superusuario debe tener is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("El superusuario debe tener is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, ActiveModel):
    """Person who logs in with the institutional account (RF-05, RF-06).

    Created on the first institutional login (HU-05). user_type says who the
    person is at the University; Role says what they can do inside the system.
    Permissions come from the user's active roles
    (UserRole -> Role -> RolePermission -> Permission).

    password, is_staff and is_superuser are only used by the Django admin
    (createsuperuser); institutional users get an unusable password.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institutional_id = models.CharField("identificación institucional", max_length=20, unique=True)
    first_name = models.CharField("nombres", max_length=100)
    last_name = models.CharField("apellidos", max_length=100)
    email = models.EmailField("correo electrónico", max_length=254, unique=True)
    user_type = models.CharField("tipo de usuario", max_length=20, choices=UserType.choices)
    program = models.CharField("programa académico", max_length=150, blank=True)
    department = models.CharField("dependencia", max_length=150, blank=True)
    semester = models.CharField("semestre", max_length=10, blank=True)
    phone = models.CharField("teléfono", max_length=20, blank=True)
    campus = models.CharField("sede", max_length=20, choices=Campus.choices, blank=True)
    faculty = models.CharField("facultad", max_length=150, blank=True)
    position = models.CharField(
        "cargo", max_length=100, blank=True, help_text="Cargo del personal (constancia)."
    )
    photo = models.ImageField("foto de perfil", upload_to="avatars/", blank=True)
    signature = models.JSONField(
        "firma",
        null=True,
        blank=True,
        help_text="Firma del personal para las constancias: {path, width, height, signed_at}.",
    )
    # Proof of the authorization to process personal data (Ley 1581 de 2012).
    privacy_accepted_at = models.DateTimeField("aceptó la política de datos", null=True, blank=True)
    privacy_version = models.CharField(
        "versión de la política aceptada", max_length=100, blank=True
    )
    # Teachers and administrative staff wait for the library's approval: a pending account
    # has is_active=False and approved_at=None. Every other path creates it approved, and a
    # later suspension only touches is_active, so it never looks pending again.
    approved_at = models.DateTimeField("aprobada el", null=True, blank=True, default=timezone.now)
    approved_by = models.ForeignKey(
        "self",
        verbose_name="aprobada por",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    is_staff = models.BooleanField("acceso al admin", default=False)
    is_superuser = models.BooleanField("superusuario", default=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["institutional_id", "first_name", "last_name"]

    class Meta:
        ordering = ["last_name", "first_name"]
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    def __str__(self) -> str:
        return self.get_full_name() or self.email

    def get_full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def get_short_name(self) -> str:
        return self.first_name

    # Permissions are granted through the system's own roles. Codes follow
    # Django's "app_label.action_model" format, so the admin understands them.

    def get_role_codes(self) -> set[str]:
        if not self.is_active:
            return set()
        return set(
            self.user_roles.filter(role__is_active=True).values_list("role__code", flat=True)
        )

    def has_role(self, role_code: str) -> bool:
        return role_code in self.get_role_codes()

    def get_role_permission_codes(self) -> set[str]:
        """The permissions of the active roles plus the person's extra permissions, which
        only count while the person has at least one active role."""
        if not self.is_active:
            return set()
        if not hasattr(self, "_role_permission_cache"):
            has_role = UserRole.objects.filter(user=self, role__is_active=True)
            self._role_permission_cache = set(
                Permission.objects.filter(
                    Q(
                        role_permissions__role__user_roles__user=self,
                        role_permissions__role__is_active=True,
                    )
                    | (Q(user_grants__user=self) & Exists(has_role))
                ).values_list("code", flat=True)
            )
        return self._role_permission_cache

    def has_perm(self, perm, obj=None) -> bool:
        if self.is_active and self.is_superuser:
            return True
        return obj is None and perm in self.get_role_permission_codes()

    def has_perms(self, perm_list, obj=None) -> bool:
        return all(self.has_perm(perm, obj) for perm in perm_list)

    def has_module_perms(self, app_label) -> bool:
        if self.is_active and self.is_superuser:
            return True
        prefix = f"{app_label}."
        return any(code.startswith(prefix) for code in self.get_role_permission_codes())


class RoleManager(models.Manager):
    def get_by_natural_key(self, code):
        return self.get(code=code)


class Role(ActiveModel):
    """A function inside the system that groups permissions (RF-07)."""

    code = models.SlugField(
        "código",
        max_length=50,
        unique=True,
        help_text="Identificador fijo del rol (p. ej. «facilitador»); el nombre puede cambiar.",
    )
    name = models.CharField("nombre", max_length=50, unique=True)
    description = models.TextField("descripción", blank=True)

    # Fixtures refer to the seeded roles by code (fixtures/*_demo.json).
    objects = RoleManager()

    class Meta:
        ordering = ["name"]
        verbose_name = "rol"
        verbose_name_plural = "roles"

    def __str__(self) -> str:
        return self.name

    def natural_key(self):
        return (self.code,)


class Permission(TimeStampedModel):
    """An action that can be allowed. Assigned to roles, never directly to users.

    The code uses Django's "app_label.action_model" format (e.g. "spaces.change_space")
    so the admin understands it too.
    """

    code = models.CharField("código", max_length=100, unique=True)
    name = models.CharField("nombre", max_length=150)
    description = models.TextField("descripción", blank=True)

    class Meta:
        ordering = ["code"]
        verbose_name = "permiso"
        verbose_name_plural = "permisos"

    def __str__(self) -> str:
        return self.code


class UserRole(TimeStampedModel):
    """A role assigned to a user, with who assigned it and when."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="user_roles",
    )
    role = models.ForeignKey(
        Role, verbose_name="rol", on_delete=models.PROTECT, related_name="user_roles"
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="asignado por",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_user_roles",
        help_text="Vacío cuando lo asigna el sistema.",
    )

    assigned_at = models.DateTimeField("fecha de asignación", auto_now_add=True)

    class Meta:
        verbose_name = "rol de usuario"
        verbose_name_plural = "roles de usuario"
        constraints = [
            models.UniqueConstraint(fields=["user", "role"], name="unique_user_role"),
        ]

    def __str__(self) -> str:
        return f"{self.user} → {self.role}"


class UserPermission(TimeStampedModel):
    """A permission given to one person besides their roles (#256, #296).

    Only a few can be given this way (rbac.EXTRA_PERMISSIONS), and only to someone with
    at least one role: they add to the roles, they never replace them.
    """

    user = models.ForeignKey(
        "User", on_delete=models.CASCADE, related_name="extra_permissions", verbose_name="usuario"
    )
    permission = models.ForeignKey(
        "Permission", on_delete=models.CASCADE, related_name="user_grants", verbose_name="permiso"
    )
    granted_by = models.ForeignKey(
        "User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="otorgado por",
    )

    class Meta:
        verbose_name = "permiso adicional"
        verbose_name_plural = "permisos adicionales"
        constraints = [
            models.UniqueConstraint(fields=["user", "permission"], name="unique_user_permission")
        ]

    def __str__(self) -> str:
        return f"{self.user} · {self.permission_id}"


class RolePermission(TimeStampedModel):
    """A permission granted to a role."""

    role = models.ForeignKey(
        Role, verbose_name="rol", on_delete=models.CASCADE, related_name="role_permissions"
    )
    permission = models.ForeignKey(
        Permission,
        verbose_name="permiso",
        on_delete=models.CASCADE,
        related_name="role_permissions",
    )

    class Meta:
        verbose_name = "permiso de rol"
        verbose_name_plural = "permisos de rol"
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="unique_role_permission"),
        ]

    def __str__(self) -> str:
        return f"{self.role} → {self.permission}"


# --- Service requests (RF-08): central entity shared by every module ---------------


class RequestType(models.TextChoices):
    TRAINING = "TRAINING", "Capacitación"
    ADVISORY = "ADVISORY", "Asesoría"
    SPACE_RESERVATION = "SPACE_RESERVATION", "Reserva de espacio"
    TABLET_LOAN = "TABLET_LOAN", "Préstamo de tablet"


class RequestStatus(models.TextChoices):
    PENDING = "PENDING", "Pendiente"
    APPROVED = "APPROVED", "Aprobada"
    REJECTED = "REJECTED", "Rechazada"
    CANCELLED = "CANCELLED", "Cancelada"
    RESCHEDULE_PROPOSED = "RESCHEDULE_PROPOSED", "Nueva fecha propuesta"
    IN_PROGRESS = "IN_PROGRESS", "En curso"
    OVERDUE = "OVERDUE", "Vencida"
    COMPLETED = "COMPLETED", "Finalizada"


class ReasonCategory(models.TextChoices):
    """Closed reason of a rejection or cancellation (Power BI contract, Motivo_Categoria).

    The written reason stays as free text; this one is what the statistics count.
    """

    NOT_AVAILABLE = "NOT_AVAILABLE", "Sin disponibilidad"
    NOT_ACADEMIC = "NOT_ACADEMIC", "No corresponde a un proceso académico"
    OUTSIDE_HOURS = "OUTSIDE_HOURS", "Fuera del horario de atención"
    REQUIREMENTS_NOT_MET = "REQUIREMENTS_NOT_MET", "No cumple requisitos o condiciones de uso"
    OVER_CAPACITY = "OVER_CAPACITY", "Supera la capacidad del espacio"
    INSTITUTIONAL_BLOCK = "INSTITUTIONAL_BLOCK", "Bloqueo por actividad institucional"
    CANCELLED_BY_USER = "CANCELLED_BY_USER", "Cancelada por el usuario"
    EXPIRED_UNAPPROVED = "EXPIRED_UNAPPROVED", "Venció sin ser aprobada"
    NOT_PICKED_UP = "NOT_PICKED_UP", "No se recogió a tiempo"
    OTHER = "OTHER", "Otro motivo"


# What the staff may choose. The other categories are set by the system: the requester's
# own cancellation, a space block and the automatic closings.
REJECT_CATEGORIES = [
    ReasonCategory.NOT_AVAILABLE,
    ReasonCategory.NOT_ACADEMIC,
    ReasonCategory.OUTSIDE_HOURS,
    ReasonCategory.REQUIREMENTS_NOT_MET,
    ReasonCategory.OVER_CAPACITY,
    ReasonCategory.INSTITUTIONAL_BLOCK,
    ReasonCategory.OTHER,
]
# The staff may also cancel on the requester's behalf (they asked by phone, in person).
STAFF_CANCEL_CATEGORIES = [*REJECT_CATEGORIES, ReasonCategory.CANCELLED_BY_USER]
# Tablets: the staff also close by hand the loans nobody picked up.
TABLET_CANCEL_CATEGORIES = [*STAFF_CANCEL_CATEGORIES, ReasonCategory.NOT_PICKED_UP]


class ServiceRequest(TimeStampedModel):
    """Every request of every service. The status lives only here (RF-08).

    Each module keeps its details in a 1:1 table: TrainingRequest,
    AdvisoryAppointment, SpaceReservation or TabletLoan.
    """

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="solicitante",
        on_delete=models.PROTECT,
        related_name="service_requests",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="registrada por",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="service_requests_created",
        help_text="Personal que creó la solicitud en nombre de un tercero (RF-19).",
    )
    service = models.ForeignKey(
        "portal.Service",
        verbose_name="servicio",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="requests",
    )
    request_type = models.CharField("tipo de solicitud", max_length=30, choices=RequestType.choices)
    status = models.CharField(
        "estado", max_length=30, choices=RequestStatus.choices, default=RequestStatus.PENDING
    )
    closed_at = models.DateTimeField("fecha de cierre", null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "solicitud"
        verbose_name_plural = "solicitudes"
        indexes = [
            models.Index(fields=["requester", "status"], name="request_requester_status_idx"),
            models.Index(fields=["request_type", "status"], name="request_type_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.get_request_type_display()} #{self.pk} · {self.get_status_display()}"


class ServiceRequestHistory(TimeStampedModel):
    """Each status change of a request: who did it and why (traceability)."""

    request = models.ForeignKey(
        ServiceRequest, verbose_name="solicitud", on_delete=models.CASCADE, related_name="history"
    )
    previous_status = models.CharField(
        "estado anterior", max_length=30, choices=RequestStatus.choices, blank=True
    )
    new_status = models.CharField("estado nuevo", max_length=30, choices=RequestStatus.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="cambiado por",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="request_status_changes",
        help_text="Vacío cuando el cambio lo hace el sistema.",
    )
    reason = models.TextField("motivo", blank=True)
    reason_category = models.CharField(
        "categoría del motivo",
        max_length=30,
        choices=ReasonCategory.choices,
        blank=True,
        # Database default: the code running during the deploy writes rows without it.
        db_default="",
        help_text="Solo en rechazos y cancelaciones; vacía en lo anterior a la versión 2.4.0.",
    )

    class Meta:
        ordering = ["created_at"]
        verbose_name = "historial de solicitud"
        verbose_name_plural = "historial de solicitudes"

    def __str__(self) -> str:
        return f"#{self.request_id}: {self.previous_status or '—'} → {self.new_status}"


class DocumentType(models.TextChoices):
    SUPPORT = "SUPPORT", "Soporte de la solicitud"
    RESULT = "RESULT", "Evidencia o resultado"
    OTHER = "OTHER", "Otro"


class RequestDocument(TimeStampedModel):
    """A file attached to a request (RF-12)."""

    request = models.ForeignKey(
        ServiceRequest, verbose_name="solicitud", on_delete=models.CASCADE, related_name="documents"
    )
    file = models.FileField("archivo", upload_to="requests/%Y/%m/")
    file_name = models.CharField("nombre del archivo", max_length=255)
    document_type = models.CharField(
        "tipo de documento",
        max_length=20,
        choices=DocumentType.choices,
        default=DocumentType.OTHER,
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="cargado por",
        on_delete=models.PROTECT,
        related_name="uploaded_documents",
    )

    uploaded_at = models.DateTimeField("fecha de carga", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "documento de solicitud"
        verbose_name_plural = "documentos de solicitud"

    def __str__(self) -> str:
        return self.file_name


class AttendanceMethod(models.TextChoices):
    QR = "QR", "Código QR"
    MANUAL = "MANUAL", "Registro a mano"


class AttendanceRecord(TimeStampedModel):
    """Someone who attended an advisory or a training (decision 7).

    Most people scan the QR; the facilitator records by hand whoever has no phone or no
    account (then `user` is empty). The name, program, semester and type are copied from
    the profile, as the librarian asked, so the list does not change if the profile
    changes later.
    """

    service_request = models.ForeignKey(
        ServiceRequest,
        verbose_name="solicitud",
        on_delete=models.CASCADE,
        related_name="attendance",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="asistente",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="attendance_records",
        help_text="Vacío si se registró a mano a alguien sin cuenta.",
    )
    full_name = models.CharField("nombre completo", max_length=201)
    program = models.CharField("programa académico", max_length=150, blank=True)
    semester = models.CharField("semestre", max_length=10, blank=True)
    user_type = models.CharField(
        "tipo de usuario", max_length=20, choices=UserType.choices, blank=True
    )
    method = models.CharField(
        "medio", max_length=10, choices=AttendanceMethod.choices, default=AttendanceMethod.QR
    )
    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="registrado por",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Quien lo registró a mano; vacío si escaneó el QR.",
    )

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = "asistencia"
        verbose_name_plural = "asistencias"
        constraints = [
            models.UniqueConstraint(
                fields=["service_request", "user"], name="unique_attendance_per_request"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.full_name} · #{self.service_request_id}"
