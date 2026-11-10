"""HU-16 · Catálogo de espacios: administración, horarios y listado público."""

import datetime
import importlib
import io
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient

from apps.core.models import (
    Permission,
    RequestStatus,
    RequestType,
    Role,
    RolePermission,
    ServiceRequest,
    User,
    UserRole,
    UserType,
)
from apps.core.rbac import ADMIN_ROLE_CODE
from apps.spaces import serializers as space_serializers
from apps.spaces.models import (
    Space,
    SpaceKind,
    SpaceLocation,
    SpaceReservation,
    SpaceSchedule,
    SpaceStatus,
)
from apps.spaces.views import MANAGE_SPACES
from apps.system_config.models import GeneralParameter

pytestmark = pytest.mark.django_db

LIST_URL = reverse("spaces:space-list")
MANAGE_LIST_URL = reverse("spaces:manage-space-list")


def detail_url(pk):
    return reverse("spaces:space-detail", kwargs={"pk": pk})


def manage_url(pk):
    return reverse("spaces:manage-space-detail", kwargs={"pk": pk})


def status_url(pk):
    return reverse("spaces:manage-space-status", kwargs={"pk": pk})


def schedules_url(space_pk):
    return reverse("spaces:manage-schedule-list", kwargs={"space_pk": space_pk})


def schedule_url(space_pk, pk):
    return reverse("spaces:manage-schedule-detail", kwargs={"space_pk": space_pk, "pk": pk})


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_space(name, **extra):
    extra.setdefault("capacity", 10)
    return Space.objects.create(name=name, **extra)


def make_schedule(space, day, start, end, **extra):
    return SpaceSchedule.objects.create(
        space=space,
        day_of_week=day,
        start_time=datetime.time(*start),
        end_time=datetime.time(*end),
        **extra,
    )


def image_file(fmt="PNG", name="sala.png", size=(8, 8)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "teal").save(buffer, format=fmt)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=f"image/{fmt.lower()}")


@pytest.fixture(autouse=True)
def media_in_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def admin():
    # Until the seed migration exists, the test grants the permission itself.
    permission, _ = Permission.objects.get_or_create(
        code=MANAGE_SPACES, defaults={"name": "Gestionar espacios"}
    )
    role = Role.objects.get(code=ADMIN_ROLE_CODE)
    RolePermission.objects.get_or_create(role=role, permission=permission)
    user = make_user("admin@unicesar.edu.co", "9001", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=role)
    return user


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


@pytest.fixture
def student_client():
    return client_for(make_user("ana@unicesar.edu.co", "1001"))


class TestPublicCatalog:
    def test_lists_only_active_spaces_with_active_hours(self, api_client):
        sala = make_space("Sala de Juntas", capacity=12)
        make_schedule(sala, 1, (14, 0), (18, 0))
        make_schedule(sala, 0, (8, 0), (12, 0))
        make_schedule(sala, 2, (8, 0), (12, 0), is_active=False)
        make_space("Hemeroteca", status=SpaceStatus.MAINTENANCE)
        make_space("Bodega", status=SpaceStatus.INACTIVE)

        response = api_client.get(LIST_URL)

        assert response.status_code == 200
        body = response.json()
        assert body["message"] is None
        assert [s["name"] for s in body["spaces"]] == ["Sala de Juntas"]
        space = body["spaces"][0]
        assert space["capacity"] == 12
        assert [(h["day_of_week"], h["start_time"]) for h in space["schedules"]] == [
            (0, "08:00:00"),
            (1, "14:00:00"),
        ]
        assert "status" not in space

    def test_message_when_there_are_no_active_spaces(self, api_client):
        make_space("Bodega", status=SpaceStatus.INACTIVE)

        body = api_client.get(LIST_URL).json()

        assert body["spaces"] == []
        assert body["message"] == "En este momento no hay espacios disponibles para reservar."

    def test_detail_of_active_space(self, api_client):
        sala = make_space("Sala de Juntas")

        response = api_client.get(detail_url(sala.pk))

        assert response.status_code == 200
        assert response.json()["name"] == "Sala de Juntas"

    @pytest.mark.parametrize("status", [SpaceStatus.MAINTENANCE, SpaceStatus.INACTIVE])
    def test_detail_of_unavailable_space_is_404(self, api_client, status):
        sala = make_space("Sala de Juntas", status=status)
        assert api_client.get(detail_url(sala.pk)).status_code == 404


class TestCA1CreateAndEdit:
    def test_create_without_photo(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            {"name": "Sala de Juntas", "capacity": 12, "description": "Segundo piso"},
            format="json",
        )

        assert response.status_code == 201
        body = response.json()
        assert body["status"] == SpaceStatus.ACTIVE
        assert body["status_display"] == "Activo"
        assert body["requires_approval"] is True
        assert body["photo"] is None
        assert Space.objects.get(name="Sala de Juntas").capacity == 12

    @pytest.mark.parametrize(
        ("fmt", "name"), [("PNG", "sala.png"), ("JPEG", "sala.jpg"), ("WEBP", "sala.webp")]
    )
    def test_create_with_photo(self, admin_client, fmt, name):
        response = admin_client.post(
            MANAGE_LIST_URL,
            {"name": "Sala de Juntas", "capacity": 12, "photo": image_file(fmt, name)},
            format="multipart",
        )

        assert response.status_code == 201
        assert response.json()["photo"].endswith(name.split(".")[-1])
        assert Space.objects.get().photo.name.startswith("spaces/")

    def test_edit_and_remove_photo(self, admin_client):
        created = admin_client.post(
            MANAGE_LIST_URL,
            {"name": "Sala", "capacity": 5, "photo": image_file()},
            format="multipart",
        ).json()

        edited = admin_client.patch(
            manage_url(created["id"]), {"capacity": 8, "photo": ""}, format="multipart"
        )

        assert edited.status_code == 200
        space = Space.objects.get(pk=created["id"])
        assert space.capacity == 8
        assert not space.photo

    def test_status_cannot_change_through_edit(self, admin_client):
        sala = make_space("Sala")

        response = admin_client.patch(
            manage_url(sala.pk), {"status": SpaceStatus.INACTIVE}, format="json"
        )

        assert response.status_code == 200
        sala.refresh_from_db()
        assert sala.status == SpaceStatus.ACTIVE

    def test_manage_list_includes_every_status_and_filters(self, admin_client):
        make_space("Activa")
        make_space("En arreglo", status=SpaceStatus.MAINTENANCE)
        make_space("Cerrada", status=SpaceStatus.INACTIVE)

        def names(**params):
            return {s["name"] for s in admin_client.get(MANAGE_LIST_URL, params).json()["results"]}

        assert names() == {"Activa", "En arreglo", "Cerrada"}
        assert names(status="MAINTENANCE") == {"En arreglo"}
        assert admin_client.get(MANAGE_LIST_URL, {"status": "ROTO"}).status_code == 400

    def test_delete_space_without_reservations(self, admin_client):
        sala = make_space("Sala")

        assert admin_client.delete(manage_url(sala.pk)).status_code == 204
        assert not Space.objects.exists()


class TestKindAndLocation:
    def test_admin_saves_them_and_the_public_sees_them(self, admin_client, api_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            {
                "name": "Sala de Juntas",
                "capacity": 12,
                "kind": SpaceKind.MEETING_ROOM,
                "location": SpaceLocation.LIBRARY_FLOOR_2,
            },
            format="json",
        )

        assert response.status_code == 201
        assert response.json()["kind_display"] == "Sala de reuniones"
        public = api_client.get(LIST_URL).json()["spaces"][0]
        assert public["kind"] == "MEETING_ROOM"
        assert public["location_display"] == "Biblioteca piso 2"

    def test_they_are_optional(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL, {"name": "Sala", "capacity": 4}, format="json"
        )

        assert response.status_code == 201
        assert response.json()["kind"] == ""
        assert response.json()["location"] == ""

    def test_invalid_values_are_400_in_spanish(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            {"name": "Sala", "capacity": 4, "kind": "Sala", "location": "Piso 3"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["kind"][0].startswith("Tipo no válido. Usa: STUDY_ROOM")
        assert response.json()["location"][0].startswith("Ubicación no válida.")


class TestCopySpaceCatalog:
    """Migration spaces.0006: the values the portal kept in the `space-catalog` parameter."""

    def run(self, value):
        from django.apps import apps

        GeneralParameter.objects.create(code="space-catalog", value=value)
        importlib.import_module(
            "apps.spaces.migrations.0006_copy_space_catalog"
        ).copy_space_catalog(apps, None)

    def test_copies_codes_and_spanish_names(self):
        sala = make_space("Sala de Juntas")
        cubiculo = make_space("Cubículo 1")
        already = make_space("Laboratorio", kind=SpaceKind.LABORATORY)

        self.run(
            json.dumps(
                {
                    str(sala.pk): {"kind": "MEETING_ROOM", "location": "LIBRARY_FLOOR_1"},
                    str(cubiculo.pk): {"kind": "cubículo", "location": "Biblioteca piso 2"},
                    str(already.pk): {"kind": "STUDY_ROOM", "location": "Sótano"},
                    "999999": {"kind": "CUBICLE"},
                }
            )
        )

        sala.refresh_from_db()
        cubiculo.refresh_from_db()
        already.refresh_from_db()
        assert (sala.kind, sala.location) == ("MEETING_ROOM", "LIBRARY_FLOOR_1")
        assert (cubiculo.kind, cubiculo.location) == ("CUBICLE", "LIBRARY_FLOOR_2")
        assert (already.kind, already.location) == ("LABORATORY", "")

    @pytest.mark.parametrize("value", ["no es json", "[1, 2]", '{"x": {"kind": "CUBICLE"}}'])
    def test_bad_values_change_nothing(self, value):
        sala = make_space("Sala de Juntas")

        self.run(value)

        sala.refresh_from_db()
        assert sala.kind == ""


class TestCA2Validation:
    def test_missing_fields_are_reported_in_spanish(self, admin_client):
        errors = admin_client.post(MANAGE_LIST_URL, {}, format="json").json()

        assert errors["name"] == ["El nombre del espacio es obligatorio."]
        assert errors["capacity"] == ["La capacidad es obligatoria."]

    @pytest.mark.parametrize(
        ("capacity", "message"),
        [
            (0, "La capacidad debe ser de al menos 1 persona."),
            (-3, "La capacidad debe ser de al menos 1 persona."),
            ("diez", "La capacidad debe ser un número entero."),
        ],
    )
    def test_invalid_capacity(self, admin_client, capacity, message):
        response = admin_client.post(
            MANAGE_LIST_URL, {"name": "Sala", "capacity": capacity}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["capacity"] == [message]

    def test_duplicated_name_ignores_case(self, admin_client):
        make_space("Sala de Juntas")

        response = admin_client.post(
            MANAGE_LIST_URL, {"name": "sala de juntas", "capacity": 4}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["name"] == ["Ya existe un espacio con este nombre."]

    def test_gif_is_rejected(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            {"name": "Sala", "capacity": 4, "photo": image_file("GIF", "sala.gif")},
            format="multipart",
        )

        assert response.status_code == 400
        assert response.json()["photo"] == ["La fotografía debe ser una imagen JPG, PNG o WEBP."]

    def test_file_that_is_not_an_image_is_rejected(self, admin_client):
        fake = SimpleUploadedFile("sala.jpg", b"no soy una imagen", content_type="image/jpeg")

        response = admin_client.post(
            MANAGE_LIST_URL, {"name": "Sala", "capacity": 4, "photo": fake}, format="multipart"
        )

        assert response.status_code == 400
        assert response.json()["photo"] == ["La fotografía debe ser una imagen JPG, PNG o WEBP."]

    def test_photo_too_large_is_rejected(self, admin_client, monkeypatch):
        monkeypatch.setattr(space_serializers, "MAX_PHOTO_BYTES", 10)

        response = admin_client.post(
            MANAGE_LIST_URL,
            {"name": "Sala", "capacity": 4, "photo": image_file()},
            format="multipart",
        )

        assert response.status_code == 400
        assert response.json()["photo"] == ["La fotografía no puede pesar más de 5 MB."]
        assert not Space.objects.exists()


class TestStatus:
    @pytest.mark.parametrize("status", [SpaceStatus.MAINTENANCE, SpaceStatus.INACTIVE])
    def test_unavailable_space_leaves_the_public_catalog(self, admin_client, api_client, status):
        sala = make_space("Sala")

        response = admin_client.post(status_url(sala.pk), {"status": status}, format="json")

        assert response.status_code == 200
        assert response.json()["status"] == status
        assert api_client.get(LIST_URL).json()["spaces"] == []

    def test_reactivate(self, admin_client, api_client):
        sala = make_space("Sala", status=SpaceStatus.INACTIVE)

        admin_client.post(status_url(sala.pk), {"status": SpaceStatus.ACTIVE}, format="json")

        assert [s["name"] for s in api_client.get(LIST_URL).json()["spaces"]] == ["Sala"]

    def test_invalid_or_missing_status(self, admin_client):
        sala = make_space("Sala")

        invalid = admin_client.post(status_url(sala.pk), {"status": "ROTO"}, format="json")
        missing = admin_client.post(status_url(sala.pk), {}, format="json")

        assert invalid.json()["status"][0].startswith("Estado no válido")
        assert missing.json()["status"] == ["Envía el nuevo estado en `status`."]

    def test_unknown_space_is_404(self, admin_client):
        assert admin_client.post(status_url(999999), {"status": "ACTIVE"}).status_code == 404


class TestSchedules:
    def test_create_and_list_in_order(self, admin_client):
        sala = make_space("Sala")
        make_schedule(sala, 0, (14, 0), (18, 0))

        response = admin_client.post(
            schedules_url(sala.pk),
            {"day_of_week": 0, "start_time": "08:00", "end_time": "12:00"},
            format="json",
        )

        assert response.status_code == 201
        assert response.json()["day_of_week_display"] == "Lunes"
        ranges = admin_client.get(schedules_url(sala.pk)).json()
        assert [r["start_time"] for r in ranges] == ["08:00:00", "14:00:00"]

    def test_closing_after_opening(self, admin_client):
        sala = make_space("Sala")

        response = admin_client.post(
            schedules_url(sala.pk),
            {"day_of_week": 0, "start_time": "12:00", "end_time": "08:00"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["end_time"] == [
            "La hora de cierre debe ser posterior a la hora de apertura."
        ]

    def test_overlap_on_the_same_day_is_rejected(self, admin_client):
        sala = make_space("Sala")
        make_schedule(sala, 0, (8, 0), (12, 0))

        response = admin_client.post(
            schedules_url(sala.pk),
            {"day_of_week": 0, "start_time": "11:00", "end_time": "13:00"},
            format="json",
        )

        assert response.status_code == 400
        assert "08:00-12:00" in response.json()["start_time"][0]

    def test_other_spaces_and_days_do_not_clash(self, admin_client):
        sala = make_space("Sala")
        otra = make_space("Otra")
        make_schedule(otra, 0, (8, 0), (12, 0))
        make_schedule(sala, 1, (8, 0), (12, 0))

        response = admin_client.post(
            schedules_url(sala.pk),
            {"day_of_week": 0, "start_time": "08:00", "end_time": "12:00"},
            format="json",
        )

        assert response.status_code == 201

    def test_same_start_is_rejected_even_if_inactive(self, admin_client):
        sala = make_space("Sala")
        make_schedule(sala, 0, (8, 0), (12, 0), is_active=False)

        response = admin_client.post(
            schedules_url(sala.pk),
            {"day_of_week": 0, "start_time": "08:00", "end_time": "10:00"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["start_time"] == [
            "Este espacio ya tiene un horario ese día que empieza a esa hora."
        ]

    def test_edit_keeps_its_own_range_and_delete(self, admin_client):
        sala = make_space("Sala")
        horario = make_schedule(sala, 0, (8, 0), (12, 0))

        edited = admin_client.patch(
            schedule_url(sala.pk, horario.pk), {"end_time": "13:00"}, format="json"
        )

        assert edited.status_code == 200
        horario.refresh_from_db()
        assert horario.end_time == datetime.time(13)
        assert admin_client.delete(schedule_url(sala.pk, horario.pk)).status_code == 204

    def test_schedule_of_another_space_is_404(self, admin_client):
        sala = make_space("Sala")
        otra = make_space("Otra")
        horario = make_schedule(otra, 0, (8, 0), (12, 0))

        assert admin_client.get(schedule_url(sala.pk, horario.pk)).status_code == 404

    def test_schedules_appear_in_the_admin_detail(self, admin_client):
        sala = make_space("Sala")
        make_schedule(sala, 4, (8, 0), (12, 0), is_active=False)

        detail = admin_client.get(manage_url(sala.pk)).json()

        assert [(h["day_of_week"], h["is_active"]) for h in detail["schedules"]] == [(4, False)]


class TestPermissions:
    @pytest.mark.parametrize(
        ("method", "url_name"),
        [("get", "list"), ("post", "list"), ("patch", "detail"), ("delete", "detail")],
    )
    def test_user_without_permission_is_rejected(self, student_client, method, url_name):
        sala = make_space("Sala")
        url = MANAGE_LIST_URL if url_name == "list" else manage_url(sala.pk)

        response = getattr(student_client, method)(url, {}, format="json")

        assert response.status_code == 403
        assert response.json()["detail"] == "No tienes permiso para realizar esta acción."

    def test_user_without_permission_cannot_change_status_or_hours(self, student_client):
        sala = make_space("Sala")

        assert student_client.post(status_url(sala.pk), {"status": "INACTIVE"}).status_code == 403
        assert student_client.get(schedules_url(sala.pk)).status_code == 403
        sala.refresh_from_db()
        assert sala.status == SpaceStatus.ACTIVE

    def test_anonymous_cannot_manage(self, api_client):
        assert api_client.get(MANAGE_LIST_URL).status_code == 401

    def test_public_catalog_needs_no_session(self, api_client):
        sala = make_space("Sala")
        assert api_client.get(LIST_URL).status_code == 200
        assert api_client.get(detail_url(sala.pk)).status_code == 200

    def test_superuser_passes_without_the_seeded_permission(self):
        root = User.objects.create_superuser(
            email="root@unicesar.edu.co",
            password="x-Strong-Pass-1",
            institutional_id="1",
            first_name="Root",
            last_name="Admin",
        )
        assert client_for(root).get(MANAGE_LIST_URL).status_code == 200


def reserve(space, requester, day, status=RequestStatus.PENDING, start=9, end=10):
    request = ServiceRequest.objects.create(
        requester=requester, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=request,
        space=space,
        date=day,
        start_time=datetime.time(start),
        end_time=datetime.time(end),
        purpose="Reunión",
        estimated_attendees=4,
    )


FUTURE = datetime.date(2030, 3, 4)
PAST = datetime.date(2020, 3, 4)


class TestCA3FutureReservations:
    @pytest.fixture
    def requester(self):
        return make_user("luis@unicesar.edu.co", "1002", first_name="Luis", last_name="Gómez")

    @pytest.mark.parametrize("status", [SpaceStatus.MAINTENANCE, SpaceStatus.INACTIVE])
    def test_warns_and_changes_nothing(self, admin_client, requester, status):
        sala = make_space("Sala")
        reservation = reserve(sala, requester, FUTURE, status=RequestStatus.APPROVED)

        response = admin_client.post(status_url(sala.pk), {"status": status}, format="json")

        assert response.status_code == 409
        body = response.json()
        assert body["detail"].startswith("El espacio tiene 1 reserva(s) futura(s).")
        assert body["reservations"] == [
            {
                "id": reservation.pk,
                "request_id": reservation.service_request_id,
                "date": "2030-03-04",
                "start_time": "09:00:00",
                "end_time": "10:00:00",
                "status": RequestStatus.APPROVED,
                "status_display": "Aprobada",
                "requester": "Luis Gómez",
                "requester_email": "luis@unicesar.edu.co",
            }
        ]
        sala.refresh_from_db()
        assert sala.status == SpaceStatus.ACTIVE

    def test_confirm_applies_it_and_keeps_the_reservations(self, admin_client, requester):
        sala = make_space("Sala")
        reservation = reserve(sala, requester, FUTURE)

        response = admin_client.post(
            status_url(sala.pk), {"status": SpaceStatus.INACTIVE, "confirm": True}, format="json"
        )

        assert response.status_code == 200
        sala.refresh_from_db()
        assert sala.status == SpaceStatus.INACTIVE
        reservation.service_request.refresh_from_db()
        assert reservation.service_request.status == RequestStatus.PENDING

    def test_lists_them_in_date_order(self, admin_client, requester):
        sala = make_space("Sala")
        later = reserve(sala, requester, FUTURE + datetime.timedelta(days=2))
        sooner = reserve(sala, requester, FUTURE)

        body = admin_client.post(status_url(sala.pk), {"status": "INACTIVE"}, format="json").json()

        assert [r["id"] for r in body["reservations"]] == [sooner.pk, later.pk]

    @pytest.mark.parametrize(
        ("day", "status"),
        [
            (PAST, RequestStatus.APPROVED),
            (FUTURE, RequestStatus.CANCELLED),
            (FUTURE, RequestStatus.REJECTED),
        ],
    )
    def test_past_or_closed_reservations_do_not_warn(self, admin_client, requester, day, status):
        sala = make_space("Sala")
        reserve(sala, requester, day, status=status)

        response = admin_client.post(status_url(sala.pk), {"status": "INACTIVE"}, format="json")

        assert response.status_code == 200

    def test_reservations_of_other_spaces_do_not_warn(self, admin_client, requester):
        sala = make_space("Sala")
        reserve(make_space("Otra"), requester, FUTURE)

        response = admin_client.post(status_url(sala.pk), {"status": "INACTIVE"}, format="json")

        assert response.status_code == 200

    def test_activating_never_warns(self, admin_client, requester):
        sala = make_space("Sala", status=SpaceStatus.MAINTENANCE)
        reserve(sala, requester, FUTURE)

        response = admin_client.post(status_url(sala.pk), {"status": "ACTIVE"}, format="json")

        assert response.status_code == 200
