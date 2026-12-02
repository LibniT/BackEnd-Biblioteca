from django.db import connection
from django.db.models import Prefetch, Q
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import attendance, rbac, requests, services
from .models import (
    Permission,
    Role,
    RolePermission,
    ServiceRequestHistory,
    User,
    UserPermission,
    UserRole,
)
from .permissions import CanLookUpPeople, HasPermissionCode
from .serializers import (
    ActivitySerializer,
    AssignRoleSerializer,
    AttendanceManualSerializer,
    AttendanceQRSerializer,
    AttendanceRecordSerializer,
    AttendanceScanSerializer,
    ExtraPermissionsSerializer,
    MyAccessSerializer,
    MyProfileUpdateSerializer,
    MyRequestDetailSerializer,
    MyRequestQuerySerializer,
    PendingUserSerializer,
    PermissionSerializer,
    PersonLookupSerializer,
    ProfileSerializer,
    ProfileUpdateSerializer,
    RegisterSerializer,
    RegistrationRequestSerializer,
    RequestSummarySerializer,
    RoleSerializer,
    UserActiveSerializer,
    UserRoleSerializer,
    UserWithRolesSerializer,
)

NO_REQUESTS_MESSAGE = "Aún no tienes solicitudes."


# --- JWT (HU-05) -----------------------------------------------------------------------

TOKEN_PAIR = inline_serializer(
    name="TokenPair", fields={"access": serializers.CharField(), "refresh": serializers.CharField()}
)
THROTTLED_RESPONSE = OpenApiResponse(description="Demasiados intentos: espera un minuto.")


class AuthThrottleMixin:
    """At most DEFAULT_THROTTLE_RATES["auth"] attempts per IP, so passwords cannot be
    guessed by brute force."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


@extend_schema(
    summary="Iniciar sesión",
    description="Devuelve el par de tokens. Credenciales inválidas: 401; cuenta desactivada "
    "o pendiente de aprobación (con la contraseña correcta): 403 con un mensaje distinto para "
    "cada caso; más de 10 intentos por minuto desde la misma IP: 429.",
    request=inline_serializer(
        name="TokenObtainRequest",
        fields={"email": serializers.EmailField(), "password": serializers.CharField()},
    ),
    responses={
        200: TOKEN_PAIR,
        401: OpenApiResponse(description="El correo o la contraseña no son correctos."),
        403: OpenApiResponse(description="Tu cuenta está desactivada."),
        429: THROTTLED_RESPONSE,
    },
    tags=["auth"],
)
class TokenObtainView(AuthThrottleMixin, TokenObtainPairView):
    pass


@extend_schema(
    summary="Renovar el token",
    description="Con ROTATE_REFRESH_TOKENS también devuelve un `refresh` nuevo. Una cuenta "
    "desactivada recibe 401.",
    responses={
        200: TOKEN_PAIR,
        401: OpenApiResponse(description="Token inválido."),
        429: THROTTLED_RESPONSE,
    },
    tags=["auth"],
)
class TokenRefreshThrottledView(AuthThrottleMixin, TokenRefreshView):
    pass


class RegisterView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(
        summary="Crear mi cuenta",
        description=(
            "Registro de estudiantes con el correo institucional (@unicesar.edu.co). Solo se "
            "comprueba el dominio; no se envía correo de verificación. La cuenta queda activa y "
            "sin rol, y se registra la aceptación de la política de datos (`accept_privacy` "
            "debe ser true). Programa y semestre son obligatorios. `user_type` distinto de "
            "STUDENT responde 400: docentes y administrativos usan "
            "POST /api/v1/registration-requests/. Después se inicia sesión con "
            "POST /api/v1/token/. Comparte el límite de 10 intentos por minuto de /token/ (429)."
        ),
        request=RegisterSerializer,
        responses={201: ProfileSerializer, 429: THROTTLED_RESPONSE},
        tags=["auth"],
    )
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(ProfileSerializer(user).data, status=status.HTTP_201_CREATED)


class RegistrationRequestView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(
        summary="Solicitar una cuenta de docente o administrativo",
        description=(
            "Mismos campos y validaciones que POST /register/, con `user_type` TEACHER o "
            "ADMINISTRATIVE. La cuenta queda pendiente: no inicia sesión hasta que la "
            "biblioteca la apruebe en POST /users/{id}/approve/. No devuelve tokens. Comparte "
            "el límite de 10 intentos por minuto de /token/ (429)."
        ),
        request=RegistrationRequestSerializer,
        responses={
            201: inline_serializer(
                name="RegistrationRequestAck", fields={"status": serializers.CharField()}
            ),
            429: THROTTLED_RESPONSE,
        },
        tags=["auth"],
    )
    def post(self, request):
        serializer = RegistrationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"status": "pending"}, status=status.HTTP_201_CREATED)


class HealthCheckView(APIView):
    """Simple check that the API is up and the database answers."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(
        summary="Estado del servicio",
        tags=["core"],
        responses=inline_serializer(
            name="HealthCheck",
            fields={"status": serializers.CharField(), "database": serializers.CharField()},
        ),
    )
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            database = "ok"
        except Exception:  # pragma: no cover - only when the DB is down
            database = "unavailable"
        status_code = 200 if database == "ok" else 503
        return Response({"status": "ok", "database": database}, status=status_code)


# --- RBAC: roles and permissions (RF-07 / HU-07) --------------------------------

USER_NOT_FOUND = "El usuario no existe."
ROLE_NOT_FOUND = "El rol no existe."


def _get_user(user_id) -> User:
    try:
        return User.objects.get(pk=user_id)
    except User.DoesNotExist as exc:
        raise NotFound(USER_NOT_FOUND) from exc


def _get_role(role_id) -> Role:
    try:
        return Role.objects.get(pk=role_id)
    except Role.DoesNotExist as exc:
        raise NotFound(ROLE_NOT_FOUND) from exc


def _roles_with_permissions():
    return Role.objects.prefetch_related(
        Prefetch("role_permissions", queryset=RolePermission.objects.select_related("permission"))
    )


def _users_with_roles():
    return User.objects.prefetch_related(
        Prefetch("user_roles", queryset=UserRole.objects.select_related("role")),
        Prefetch("extra_permissions", queryset=UserPermission.objects.select_related("permission")),
    )


@extend_schema(summary="Roles del sistema con sus permisos", tags=["rbac"])
class RoleListView(ListAPIView):
    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES
    serializer_class = RoleSerializer

    def get_queryset(self):
        return _roles_with_permissions().order_by("name")


@extend_schema(summary="Permisos disponibles", tags=["rbac"])
class PermissionListView(ListAPIView):
    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES
    serializer_class = PermissionSerializer
    queryset = Permission.objects.order_by("code")


@extend_schema(
    summary="Buscar usuarios para gestionar sus roles",
    description=(
        "Busca por correo, identificación institucional, nombres o apellidos. "
        "Si no hay coincidencias, `results` viene vacío y el frontend informa que "
        "el usuario no fue encontrado (HU-07, CA3)."
    ),
    parameters=[
        OpenApiParameter("search", str, description="Texto a buscar."),
        OpenApiParameter(
            "role", str, description="Solo usuarios con este rol, por código (p. ej. facilitador)."
        ),
    ],
    tags=["rbac"],
)
class UserSearchView(ListAPIView):
    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES
    serializer_class = UserWithRolesSerializer

    def get_queryset(self):
        queryset = (
            _users_with_roles()
            .filter(approved_at__isnull=False)
            .order_by("last_name", "first_name", "pk")
        )
        role = self.request.query_params.get("role", "").strip()
        if role:
            queryset = queryset.filter(
                pk__in=UserRole.objects.filter(role__code=role).values("user")
            )
        term = self.request.query_params.get("search", "").strip()
        if term:
            queryset = queryset.filter(
                Q(email__icontains=term)
                | Q(institutional_id__icontains=term)
                | Q(first_name__icontains=term)
                | Q(last_name__icontains=term)
            )
        return queryset


LOOKUP_MIN_LENGTH = 3


@extend_schema(
    summary="Buscar una persona para actuar a su nombre",
    description=(
        "Para reservar a nombre de otra persona o registrar a mano la asistencia de alguien "
        "con cuenta. Busca cuentas activas por nombres, apellidos, correo o identificación "
        f"(mínimo {LOOKUP_MIN_LENGTH} caracteres) y devuelve solo id, nombre, correo y tipo. "
        "Lo puede usar quien gestiona reservas, asesorías o capacitaciones, y los "
        "facilitadores."
    ),
    parameters=[OpenApiParameter("search", str, required=True, description="Texto a buscar.")],
    tags=["rbac"],
)
class PersonLookupView(ListAPIView):
    permission_classes = [CanLookUpPeople]
    serializer_class = PersonLookupSerializer

    def get_queryset(self):
        term = self.request.query_params.get("search", "").strip()
        if len(term) < LOOKUP_MIN_LENGTH:
            raise ValidationError(
                {"search": [f"Escribe al menos {LOOKUP_MIN_LENGTH} caracteres para buscar."]}
            )
        return (
            User.objects.filter(is_active=True)
            .filter(
                Q(email__icontains=term)
                | Q(institutional_id__icontains=term)
                | Q(first_name__icontains=term)
                | Q(last_name__icontains=term)
            )
            .order_by("last_name", "first_name", "pk")
        )


class UserDetailView(APIView):
    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES

    @extend_schema(
        summary="Activar o desactivar un usuario",
        description=(
            "Solo cambia `is_active` (HU-07). Una cuenta desactivada no puede iniciar sesión "
            "ni renovar su token, y su token actual deja de servir; sus solicitudes y roles "
            "se conservan. Responde 400 si intentas desactivar tu propia cuenta o cambiar un "
            "superusuario (eso se hace en el admin de Django), y 404 si el usuario no existe."
        ),
        request=UserActiveSerializer,
        responses={200: UserWithRolesSerializer},
        tags=["rbac"],
    )
    def patch(self, request, user_id):
        user = _get_user(user_id)
        serializer = UserActiveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rbac.set_user_active(
            user=user, is_active=serializer.validated_data["is_active"], changed_by=request.user
        )
        return Response(UserWithRolesSerializer(_users_with_roles().get(pk=user.pk)).data)

    @extend_schema(
        summary="Descartar una solicitud de cuenta",
        description=(
            "Borra una cuenta pendiente que la biblioteca no aprueba; la persona puede volver a "
            "solicitarla. Una cuenta ya aprobada no se borra (409): se desactiva con PATCH."
        ),
        responses={204: None},
        tags=["rbac"],
    )
    def delete(self, request, user_id):
        rbac.delete_pending_user(user_id=user_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(
    summary="Solicitudes de cuenta pendientes",
    description=(
        "Docentes y administrativos que esperan la aprobación, de la más antigua a la más "
        "reciente. No aparecen en GET /users/."
    ),
    tags=["rbac"],
)
class PendingUserListView(ListAPIView):
    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES
    serializer_class = PendingUserSerializer

    def get_queryset(self):
        return rbac.pending_users()


class UserApproveView(APIView):
    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES

    @extend_schema(
        summary="Aprobar una solicitud de cuenta",
        description=(
            "La cuenta puede iniciar sesión, sin ningún rol. Responde 409 si ya no está "
            "pendiente (aprobada antes, aunque luego se haya desactivado) y 404 si no existe."
        ),
        request=None,
        responses={204: None},
        tags=["rbac"],
    )
    def post(self, request, user_id):
        rbac.approve_user(user_id=user_id, approved_by=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserRoleListView(APIView):
    """Roles of one user: list them (GET) and assign a new one (POST)."""

    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES

    @extend_schema(
        summary="Roles asignados a un usuario",
        description="Responde 404 si el usuario no existe (HU-07, CA3).",
        responses=UserRoleSerializer(many=True),
        tags=["rbac"],
    )
    def get(self, request, user_id):
        user = _get_user(user_id)
        user_roles = user.user_roles.select_related("role", "assigned_by").order_by("role__name")
        return Response(UserRoleSerializer(user_roles, many=True).data)

    @extend_schema(
        summary="Asignar un rol a un usuario",
        description=(
            "Los permisos del rol quedan vigentes de inmediato (HU-07, CA1). "
            "Responde 400 si el usuario ya tiene el rol, si el rol está inactivo o si es "
            "`administrador` (se nombra con el comando `set_library_admin`)."
        ),
        request=AssignRoleSerializer,
        responses={201: UserRoleSerializer},
        tags=["rbac"],
    )
    def post(self, request, user_id):
        user = _get_user(user_id)
        serializer = AssignRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_role = rbac.assign_role(
            user=user, role=serializer.validated_data["role"], assigned_by=request.user
        )
        return Response(UserRoleSerializer(user_role).data, status=status.HTTP_201_CREATED)


class UserExtraPermissionsView(APIView):
    """The extra permissions of one person (#256, #296)."""

    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES

    @extend_schema(
        summary="Permisos adicionales de un usuario",
        responses=ExtraPermissionsSerializer,
        tags=["rbac"],
    )
    def get(self, request, user_id):
        return Response({"permissions": rbac.extra_permission_codes(_get_user(user_id))})

    @extend_schema(
        summary="Cambiar los permisos adicionales de un usuario",
        description=(
            "Reemplaza la lista: novedades (`portal.manage_content`), fotos de Inicio "
            "(`portal.manage_home_photos`) y parámetros (`system_config.manage_parameters`). "
            "Se suman a los de sus roles y solo valen mientras tenga al menos un rol activo: "
            "a quien no tiene rol responde 400. Lista vacía = ninguno."
        ),
        request=ExtraPermissionsSerializer,
        responses=ExtraPermissionsSerializer,
        tags=["rbac"],
    )
    def put(self, request, user_id):
        user = _get_user(user_id)
        data = ExtraPermissionsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        codes = rbac.set_extra_permissions(
            user=user, codes=data.validated_data["permissions"], granted_by=request.user
        )
        return Response({"permissions": codes})


class UserRoleDetailView(APIView):
    permission_classes = [HasPermissionCode]
    required_permission = rbac.MANAGE_ROLES

    @extend_schema(
        summary="Retirar un rol a un usuario",
        description=(
            "El usuario pierde los permisos del rol (HU-07, CA2). El rol `administrador` no "
            "se retira desde la app, ni siquiera a uno mismo: responde 400 (HU-07, CA4). Se "
            "cambia con el comando `set_library_admin`."
        ),
        responses={204: None},
        tags=["rbac"],
    )
    def delete(self, request, user_id, role_id):
        user = _get_user(user_id)
        role = _get_role(role_id)
        rbac.revoke_role(user=user, role=role, revoked_by=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyAccessView(APIView):
    """Roles and permission codes of the logged-in user."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Mis roles y permisos",
        description="El frontend lo usa para mostrar u ocultar opciones según el rol.",
        responses=MyAccessSerializer,
        tags=["rbac"],
    )
    def get(self, request):
        user = request.user
        data = {
            "roles": sorted(user.get_role_codes()),
            "permissions": sorted(user.get_role_permission_codes()),
            "extra_permissions": rbac.extra_permission_codes(user),
            "is_superuser": user.is_superuser,
        }
        return Response(MyAccessSerializer(data).data)


# --- User profile (RF-06 / HU-06) ---------------------------------------------------


class MyProfileView(APIView):
    """Profile of the logged-in user. Always works on request.user: there is no
    user id in the URL, so nobody can read or change another person's profile."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Mi perfil",
        description=(
            "Datos institucionales (solo lectura) y campos complementarios editables del "
            "usuario autenticado (HU-06, CA1)."
        ),
        responses=ProfileSerializer,
        tags=["core"],
    )
    def get(self, request):
        return Response(ProfileSerializer(request.user, context={"request": request}).data)

    @extend_schema(
        summary="Actualizar mi perfil",
        description=(
            "Actualiza solo los campos complementarios: `phone`, `program`, `department`, "
            "`semester`, `campus` (sede), `faculty`, `position` (cargo) y `photo` (HU-06, "
            "CA3). La foto va en multipart/form-data (JPG, PNG o WEBP, hasta 5 MB); se quita "
            "con `photo` vacío en multipart o `null` en JSON. Los datos institucionales "
            "(correo, identificación, nombres, apellidos, tipo de usuario) son de solo "
            "lectura: si se envían, se ignoran y "
            "conservan su valor (CA2). Los datos inválidos responden 400 con el mensaje de "
            "cada campo (CA4). Devuelve el perfil completo actualizado."
        ),
        request={
            "application/json": ProfileUpdateSerializer,
            "multipart/form-data": MyProfileUpdateSerializer,
        },
        responses=ProfileSerializer,
        tags=["core"],
    )
    def patch(self, request):
        serializer = MyProfileUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(ProfileSerializer(user, context={"request": request}).data)


class MyPrivacyAcceptanceView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Aceptar la política de datos",
        description=(
            "Registra que el usuario autenticado acepta la versión vigente de la política de "
            "tratamiento de datos (parámetro general `privacy-policy-version`), con la fecha. "
            "Úsalo cuando el perfil traiga `privacy_acceptance_required: true` (cuentas "
            "anteriores al registro o cambio de versión). Devuelve el perfil."
        ),
        request=None,
        responses=ProfileSerializer,
        tags=["core"],
    )
    def post(self, request):
        return Response(ProfileSerializer(services.accept_privacy_policy(request.user)).data)


# --- «Mis solicitudes» (HU-08) -----------------------------------------------------------


@extend_schema(
    summary="Mis solicitudes",
    description=(
        "Todas las solicitudes del usuario (capacitaciones, asesorías, reservas de espacio y "
        "préstamos de tablet), la más reciente primero, con su estado (CA1). Filtros: "
        "`status` y `service`. Sin solicitudes responde 200 con `results` vacío y `message` "
        "(CA3)."
    ),
    parameters=[MyRequestQuerySerializer],
    examples=[
        OpenApiExample(
            "Sin solicitudes",
            value={
                "count": 0,
                "next": None,
                "previous": None,
                "results": [],
                "message": NO_REQUESTS_MESSAGE,
            },
            response_only=True,
        )
    ],
    tags=["requests"],
)
class MyRequestListView(ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = RequestSummarySerializer

    def get_queryset(self):
        query = MyRequestQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return requests.user_requests(self.request.user, **query.validated_data)

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        summaries = [requests.summarize(service_request) for service_request in page]
        response = self.get_paginated_response(RequestSummarySerializer(summaries, many=True).data)
        if response.data["count"] == 0:
            response.data["message"] = NO_REQUESTS_MESSAGE
        return response


class MyRequestDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Detalle de una de mis solicitudes",
        description=(
            "Datos de la solicitud y su historial de estados (CA2). Una solicitud de otra "
            "persona o inexistente responde 404."
        ),
        responses={
            200: MyRequestDetailSerializer,
            404: OpenApiResponse(description="No existe o no es del usuario."),
        },
        tags=["requests"],
    )
    def get(self, request, pk):
        service_request = requests.request_detail(request.user, pk)
        if service_request is None:
            raise NotFound()
        summary = requests.summarize(service_request)
        data = {
            **summary.__dict__,
            "details": requests.service_details(service_request),
            "closed_at": service_request.closed_at,
            "history": service_request.history.all(),
        }
        return Response(MyRequestDetailSerializer(data).data)


@extend_schema(
    summary="Mi actividad",
    description=(
        "Cambios de estado de mis solicitudes de todos los servicios, el más reciente primero: "
        "creación, aprobación, cancelación, etc., con quién lo hizo y el motivo. Sale del "
        "mismo historial que el detalle de «Mis solicitudes». Paginado."
    ),
    tags=["requests"],
)
class MyActivityView(ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = ActivitySerializer

    def get_queryset(self):
        return (
            ServiceRequestHistory.objects.filter(request__requester=self.request.user)
            .select_related("request", "changed_by")
            .order_by("-created_at", "-pk")
        )


# --- Attendance with QR (decision 7) ------------------------------------------------------


class AttendanceQRView(APIView):
    @extend_schema(
        summary="Código QR de asistencia de una sesión",
        description=(
            "Para asesorías y capacitaciones aprobadas. Devuelve el `token` que el frontend "
            "convierte en código QR; sirve desde el inicio de la sesión hasta "
            "`attendance-qr-hours` (4) horas después. Lo pide quien atiende la asesoría o "
            "quien gestiona asesorías o capacitaciones (403 si no). 404 si no existe o no "
            "está aprobada."
        ),
        responses=AttendanceQRSerializer,
        tags=["attendance"],
    )
    def get(self, request, pk):
        service_request = attendance.session(pk)
        attendance.check_can_manage(request.user, service_request)
        valid_from, valid_until = attendance.window(service_request)
        return Response(
            AttendanceQRSerializer(
                {
                    "request_id": service_request.pk,
                    "token": attendance.issue_token(service_request),
                    "valid_from": valid_from,
                    "valid_until": valid_until,
                }
            ).data
        )


class AttendanceListView(APIView):
    @extend_schema(
        summary="Asistentes de una sesión",
        description="Quiénes asistieron, con su id de usuario (null si no tiene cuenta), "
        "nombre, tipo, programa, semestre y medio (`QR` o `MANUAL`). Mismo permiso que el "
        "código QR.",
        responses=AttendanceRecordSerializer(many=True),
        tags=["attendance"],
    )
    def get(self, request, pk):
        service_request = attendance.session(pk)
        attendance.check_can_manage(request.user, service_request)
        return Response(
            AttendanceRecordSerializer(service_request.attendance.all(), many=True).data
        )


class AttendanceManualView(APIView):
    @extend_schema(
        summary="Registrar asistencia a mano",
        description=(
            "Para quien no puede escanear (sin celular o sin cuenta). Con `user` los datos "
            "salen del perfil; sin cuenta, `full_name` es obligatorio y se pueden enviar "
            "`user_type`, `program` y `semester`. Se puede desde el inicio de la sesión, "
            "también después de que vence el QR. Mismo permiso que el código QR. 201 la "
            "primera vez y 200 si esa cuenta, o ese nombre sin cuenta, ya estaba registrado."
        ),
        request=AttendanceManualSerializer,
        responses={200: AttendanceRecordSerializer, 201: AttendanceRecordSerializer},
        tags=["attendance"],
    )
    def post(self, request, pk):
        service_request = attendance.session(pk)
        attendance.check_can_manage(request.user, service_request)
        data = AttendanceManualSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        record, created = attendance.register_manually(
            service_request, request.user, **data.validated_data
        )
        return Response(
            AttendanceRecordSerializer(record).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class AttendanceScanView(APIView):
    @extend_schema(
        summary="Registrar mi asistencia",
        description=(
            "El asistente envía el contenido del QR con su sesión iniciada. Se guardan su "
            "nombre, programa y semestre del perfil. 201 la primera vez y 200 si ya estaba "
            "registrado; 400 si el código no es válido o la asistencia no está abierta."
        ),
        request=AttendanceScanSerializer,
        responses={200: AttendanceRecordSerializer, 201: AttendanceRecordSerializer},
        tags=["attendance"],
    )
    def post(self, request):
        data = AttendanceScanSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        record, created = attendance.register(data.validated_data["token"], request.user)
        return Response(
            AttendanceRecordSerializer(record).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
