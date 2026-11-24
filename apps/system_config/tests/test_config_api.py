"""HU-28 · API de parámetros generales, festivos, horarios y validación de fechas."""

import datetime

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Role, User, UserRole, UserType
from apps.core.rbac import ADMIN_ROLE_CODE
from apps.system_config.business_days import (
    DEFAULT_MIN_NOTICE_DAYS,
    MIN_NOTICE_PARAMETER,
    int_parameter,
)
from apps.system_config.models import (
    AcademicPeriod,
    AttentionSchedule,
    GeneralParameter,
    Holiday,
    ParameterDataType,
)

pytestmark = pytest.mark.django_db

PERIODS_URL = reverse("system_config:period-list")
HOLIDAYS_URL = reverse("system_config:holiday-list")
SCHEDULES_URL = reverse("system_config:schedule-list")
PARAMETERS_URL = reverse("system_config:parameter-list")
CHECK_URL = reverse("system_config:calendar-check")

FRIDAY = datetime.date(2026, 10, 9)
SATURDAY = datetime.date(2026, 10, 10)
MONDAY = datetime.date(2026, 10, 12)


def period_url(pk):
    return reverse("system_config:period-detail", kwargs={"pk": pk})


def holiday_url(pk):
    return reverse("system_config:holiday-detail", kwargs={"pk": pk})


def schedule_url(pk):
    return reverse("system_config:schedule-detail", kwargs={"pk": pk})


def parameter_url(code):
    return reverse("system_config:parameter-detail", kwargs={"code": code})


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_schedule(day, opening, closing, **extra):
    return AttentionSchedule.objects.create(
        day_of_week=day,
        opening_time=datetime.time(*opening),
        closing_time=datetime.time(*closing),
        **extra,
    )


@pytest.fixture
def admin():
    # The Administrador role gets system_config.manage_parameters from system_config.0002.
    user = make_user("admin@unicesar.edu.co", "9001", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=Role.objects.get(code=ADMIN_ROLE_CODE))
    return user


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


@pytest.fixture
def student_client():
    return client_for(make_user("ana@unicesar.edu.co", "1001"))


class TestAcademicPeriods:
    def test_create_and_list_most_recent_first(self, admin_client, api_client):
        AcademicPeriod.objects.create(
            name="2026-1", start_date=datetime.date(2026, 2, 1), end_date=datetime.date(2026, 6, 15)
        )

        response = admin_client.post(
            PERIODS_URL,
            {"name": "2026-2", "start_date": "2026-08-01", "end_date": "2026-12-05"},
            format="json",
        )

        assert response.status_code == 201
        assert response.json()["is_active"] is True
        names = [p["name"] for p in api_client.get(PERIODS_URL).json()["results"]]
        assert names == ["2026-2", "2026-1"]

    def test_filter_by_is_active(self, api_client):
        AcademicPeriod.objects.create(
            name="2025-2", start_date=datetime.date(2025, 8, 1), end_date=datetime.date(2025, 12, 5)
        )
        AcademicPeriod.objects.create(
            name="2025-1",
            start_date=datetime.date(2025, 2, 1),
            end_date=datetime.date(2025, 6, 15),
            is_active=False,
        )

        results = api_client.get(PERIODS_URL, {"is_active": "false"}).json()["results"]

        assert [p["name"] for p in results] == ["2025-1"]
        assert api_client.get(PERIODS_URL, {"is_active": "quizas"}).status_code == 400

    def test_end_before_start_is_rejected(self, admin_client):
        response = admin_client.post(
            PERIODS_URL,
            {"name": "2026-2", "start_date": "2026-12-05", "end_date": "2026-08-01"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["end_date"] == [
            "La fecha de fin no puede ser anterior a la fecha de inicio."
        ]

    def test_active_periods_cannot_overlap(self, admin_client):
        AcademicPeriod.objects.create(
            name="2026-1", start_date=datetime.date(2026, 2, 1), end_date=datetime.date(2026, 6, 15)
        )

        response = admin_client.post(
            PERIODS_URL,
            {"name": "Intersemestral", "start_date": "2026-06-10", "end_date": "2026-07-20"},
            format="json",
        )

        assert response.status_code == 400
        assert "«2026-1»" in response.json()["start_date"][0]

    def test_inactive_period_may_overlap(self, admin_client):
        AcademicPeriod.objects.create(
            name="2026-1", start_date=datetime.date(2026, 2, 1), end_date=datetime.date(2026, 6, 15)
        )

        response = admin_client.post(
            PERIODS_URL,
            {
                "name": "Borrador",
                "start_date": "2026-06-10",
                "end_date": "2026-07-20",
                "is_active": False,
            },
            format="json",
        )

        assert response.status_code == 201

    def test_editing_a_period_does_not_clash_with_itself(self, admin_client):
        period = AcademicPeriod.objects.create(
            name="2026-1", start_date=datetime.date(2026, 2, 1), end_date=datetime.date(2026, 6, 15)
        )

        response = admin_client.patch(
            period_url(period.pk), {"end_date": "2026-06-20"}, format="json"
        )

        assert response.status_code == 200
        period.refresh_from_db()
        assert period.end_date == datetime.date(2026, 6, 20)

    def test_missing_fields_and_duplicated_name(self, admin_client):
        AcademicPeriod.objects.create(
            name="2026-1", start_date=datetime.date(2026, 2, 1), end_date=datetime.date(2026, 6, 15)
        )

        errors = admin_client.post(PERIODS_URL, {"name": "2026-1"}, format="json").json()

        assert errors["name"] == ["Ya existe un periodo académico con este nombre."]
        assert errors["start_date"] == ["La fecha de inicio es obligatoria."]
        assert errors["end_date"] == ["La fecha de fin es obligatoria."]

    def test_delete(self, admin_client):
        period = AcademicPeriod.objects.create(
            name="2026-1", start_date=datetime.date(2026, 2, 1), end_date=datetime.date(2026, 6, 15)
        )

        assert admin_client.delete(period_url(period.pk)).status_code == 204
        assert not AcademicPeriod.objects.exists()


class TestHolidays:
    def test_register_holiday(self, admin_client):
        response = admin_client.post(
            HOLIDAYS_URL,
            {"date": "2026-10-12", "name": "Día de la Diversidad Étnica y Cultural"},
            format="json",
        )

        assert response.status_code == 201
        assert Holiday.objects.get(date=MONDAY).name == "Día de la Diversidad Étnica y Cultural"

    def test_list_in_date_order_with_filters(self, api_client):
        Holiday.objects.create(date=datetime.date(2026, 12, 25), name="Navidad")
        Holiday.objects.create(date=datetime.date(2026, 1, 1), name="Año Nuevo")
        Holiday.objects.create(date=datetime.date(2027, 1, 1), name="Año Nuevo")
        Holiday.objects.create(date=MONDAY, name="Diversidad")

        def dates(**params):
            return [h["date"] for h in api_client.get(HOLIDAYS_URL, params).json()["results"]]

        assert dates(year=2026) == ["2026-01-01", "2026-10-12", "2026-12-25"]
        assert dates(**{"from": "2026-06-01", "to": "2026-12-31"}) == ["2026-10-12", "2026-12-25"]

    @pytest.mark.parametrize(
        ("params", "field"),
        [
            ({"year": "abc"}, "year"),
            ({"from": "12/10/2026"}, "from"),
            ({"from": "2026-12-01", "to": "2026-01-01"}, "to"),
        ],
    )
    def test_invalid_filters_are_rejected(self, api_client, params, field):
        response = api_client.get(HOLIDAYS_URL, params)

        assert response.status_code == 400
        assert field in response.json()

    def test_one_holiday_per_date(self, admin_client):
        Holiday.objects.create(date=MONDAY, name="Diversidad")

        response = admin_client.post(
            HOLIDAYS_URL, {"date": "2026-10-12", "name": "Otro"}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["date"] == ["Ya hay un festivo registrado en esta fecha."]

    def test_invalid_data_is_reported_in_spanish(self, admin_client):
        response = admin_client.post(
            HOLIDAYS_URL, {"date": "12/10/2026", "name": ""}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["date"] == ["La fecha no es válida. Usa el formato AAAA-MM-DD."]
        assert response.json()["name"] == ["El nombre del festivo no puede estar vacío."]

    def test_edit_and_delete(self, admin_client):
        holiday = Holiday.objects.create(date=MONDAY, name="Diversidad")

        response = admin_client.patch(holiday_url(holiday.pk), {"name": "Día de la Raza"})
        assert response.status_code == 200
        holiday.refresh_from_db()
        assert holiday.name == "Día de la Raza"

        assert admin_client.delete(holiday_url(holiday.pk)).status_code == 204
        assert not Holiday.objects.exists()

    def test_new_holiday_blocks_scheduling_that_day(self, admin_client, api_client):
        """CA3: once registered, the day stops being offered by every module."""
        assert api_client.get(CHECK_URL, {"date": "2026-10-12"}).json()["is_business_day"]

        admin_client.post(HOLIDAYS_URL, {"date": "2026-10-12", "name": "Diversidad"})

        assert not api_client.get(CHECK_URL, {"date": "2026-10-12"}).json()["is_business_day"]


class TestAttentionSchedule:
    def test_create_and_list_by_day(self, admin_client, api_client):
        make_schedule(0, (7, 0), (12, 0))

        response = admin_client.post(
            SCHEDULES_URL,
            {"day_of_week": 0, "opening_time": "14:00", "closing_time": "18:00"},
            format="json",
        )

        assert response.status_code == 201
        assert response.json()["day_of_week_display"] == "Lunes"
        ranges = api_client.get(SCHEDULES_URL).json()
        assert [(r["opening_time"], r["closing_time"]) for r in ranges] == [
            ("07:00:00", "12:00:00"),
            ("14:00:00", "18:00:00"),
        ]

    def test_filters(self, api_client):
        make_schedule(0, (7, 0), (12, 0))
        make_schedule(5, (8, 0), (12, 0))
        make_schedule(5, (13, 0), (15, 0), is_active=False)

        assert len(api_client.get(SCHEDULES_URL, {"day_of_week": 5}).json()) == 2
        assert len(api_client.get(SCHEDULES_URL, {"is_active": "true"}).json()) == 2
        assert api_client.get(SCHEDULES_URL, {"day_of_week": 9}).status_code == 400

    def test_closing_must_be_after_opening(self, admin_client):
        response = admin_client.post(
            SCHEDULES_URL,
            {"day_of_week": 0, "opening_time": "12:00", "closing_time": "12:00"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["closing_time"] == [
            "La hora de cierre debe ser posterior a la hora de apertura."
        ]

    def test_active_ranges_of_the_same_day_cannot_overlap(self, admin_client):
        make_schedule(0, (7, 0), (12, 0))

        response = admin_client.post(
            SCHEDULES_URL,
            {"day_of_week": 0, "opening_time": "11:00", "closing_time": "14:00"},
            format="json",
        )

        assert response.status_code == 400
        assert "07:00-12:00" in response.json()["opening_time"][0]

    def test_same_start_is_rejected_even_if_inactive(self, admin_client):
        make_schedule(0, (7, 0), (12, 0), is_active=False)

        response = admin_client.post(
            SCHEDULES_URL,
            {"day_of_week": 0, "opening_time": "07:00", "closing_time": "10:00"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["opening_time"] == [
            "Ya existe un horario para ese día que empieza a esa hora."
        ]

    def test_invalid_day_is_rejected(self, admin_client):
        response = admin_client.post(
            SCHEDULES_URL,
            {"day_of_week": 7, "opening_time": "07:00", "closing_time": "10:00"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["day_of_week"] == [
            "Día no válido. Usa un número de 0 (lunes) a 6 (domingo)."
        ]

    def test_edit_keeps_its_own_range(self, admin_client):
        schedule = make_schedule(0, (7, 0), (12, 0))

        response = admin_client.patch(
            schedule_url(schedule.pk), {"closing_time": "13:00"}, format="json"
        )

        assert response.status_code == 200
        schedule.refresh_from_db()
        assert schedule.closing_time == datetime.time(13)

    def test_deactivate_and_delete(self, admin_client):
        schedule = make_schedule(0, (7, 0), (12, 0))

        assert (
            admin_client.patch(schedule_url(schedule.pk), {"is_active": False}).status_code == 200
        )
        assert admin_client.delete(schedule_url(schedule.pk)).status_code == 204


class TestGeneralParameters:
    def test_create_with_typed_value(self, admin_client):
        response = admin_client.post(
            PARAMETERS_URL,
            {
                "code": "advisory-cancel-min-hours",
                "value": " 3 ",
                "data_type": ParameterDataType.INTEGER,
                "description": "Horas mínimas de anticipación para cancelar una asesoría.",
            },
            format="json",
        )

        assert response.status_code == 201
        body = response.json()
        assert body["value"] == "3"
        assert body["typed_value"] == 3
        assert body["data_type_display"] == "Número entero"

    @pytest.mark.parametrize(
        ("data_type", "value", "expected"),
        [
            (ParameterDataType.STRING, "Hola", "Hola"),
            (ParameterDataType.DECIMAL, "2.5", 2.5),
            (ParameterDataType.BOOLEAN, "sí", True),
            (ParameterDataType.DATE, "2026-10-12", "2026-10-12"),
            (ParameterDataType.TIME, "07:30", "07:30:00"),
        ],
    )
    def test_every_data_type(self, admin_client, data_type, value, expected):
        response = admin_client.post(
            PARAMETERS_URL, {"code": "p", "value": value, "data_type": data_type}, format="json"
        )

        assert response.status_code == 201
        assert response.json()["typed_value"] == expected

    @pytest.mark.parametrize(
        ("data_type", "value", "hint"),
        [
            (ParameterDataType.INTEGER, "tres", "Usa un número entero"),
            (ParameterDataType.DECIMAL, "NaN", "Usa un número con punto decimal"),
            (ParameterDataType.BOOLEAN, "quizás", "Usa true/false"),
            (ParameterDataType.DATE, "12/10/2026", "AAAA-MM-DD"),
            (ParameterDataType.TIME, "7 am", "HH:MM"),
        ],
    )
    def test_value_must_match_the_data_type(self, admin_client, data_type, value, hint):
        response = admin_client.post(
            PARAMETERS_URL, {"code": "p", "value": value, "data_type": data_type}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["value"][0].startswith("El valor no es válido para el tipo")
        assert hint in response.json()["value"][0]
        assert not GeneralParameter.objects.filter(code="p").exists()

    def test_changing_the_type_revalidates_the_saved_value(self, admin_client):
        GeneralParameter.objects.create(code="p", value="abc")

        response = admin_client.patch(
            parameter_url("p"), {"data_type": ParameterDataType.INTEGER}, format="json"
        )

        assert response.status_code == 400
        assert "Número entero" in response.json()["value"][0]

    def test_known_parameters_are_seeded(self, admin_client):
        """The minimum notice that trainings already reads is listed for the administrator."""
        response = admin_client.get(parameter_url(MIN_NOTICE_PARAMETER))

        assert response.status_code == 200
        assert response.json()["typed_value"] == DEFAULT_MIN_NOTICE_DAYS

    def test_edit_value_by_code(self, admin_client):
        response = admin_client.patch(
            parameter_url(MIN_NOTICE_PARAMETER), {"value": "5"}, format="json"
        )

        assert response.status_code == 200
        assert response.json()["typed_value"] == 5

    def test_code_cannot_change(self, admin_client):
        GeneralParameter.objects.create(code="p", value="1")

        response = admin_client.patch(parameter_url("p"), {"code": "q"}, format="json")

        assert response.status_code == 400
        assert response.json()["code"][0].startswith("El código no se puede cambiar")

    def test_duplicated_or_invalid_code(self, admin_client):
        GeneralParameter.objects.create(code="p", value="1")

        duplicated = admin_client.post(PARAMETERS_URL, {"code": "p", "value": "2"}, format="json")
        invalid = admin_client.post(
            PARAMETERS_URL, {"code": "con espacios", "value": "2"}, format="json"
        )

        assert duplicated.json()["code"] == ["Ya existe un parámetro con este código."]
        assert invalid.json()["code"][0].startswith("El código solo puede contener")

    def test_list_and_delete(self, admin_client):
        GeneralParameter.objects.create(code="b", value="1")
        GeneralParameter.objects.create(code="a", value="1")

        codes = [p["code"] for p in admin_client.get(PARAMETERS_URL).json()["results"]]
        # Besides the two above, the ones the migrations seed (repository-url: portal.0005,
        # cancel-min-hours: system_config.0003, privacy-policy-version: system_config.0004,
        # min-notice-days: system_config.0005, advisory-*: advisories.0007, tablet-*:
        # tablets.0003, attendance-qr-hours: core.0007, training-max-participants:
        # system_config.0006, email-*: system_config.0007).
        assert codes == [
            "a",
            "advisory-duration-minutes",
            "advisory-max-group",
            "attendance-qr-hours",
            "b",
            "cancel-min-hours",
            "email-sender-name",
            "email-signature",
            MIN_NOTICE_PARAMETER,
            "privacy-policy-version",
            "repository-url",
            "tablet-loan-hours",
            "tablet-max-days-ahead",
            "tablet-max-loan-hours",
            "tablet-pickup-minutes",
            "training-max-participants",
        ]
        assert admin_client.delete(parameter_url("a")).status_code == 204
        assert admin_client.get(parameter_url("a")).status_code == 404

    def test_edited_parameter_is_used_by_the_modules(self, admin_client):
        """CA1: once saved, the configuration applies to the services."""
        admin_client.patch(parameter_url(MIN_NOTICE_PARAMETER), {"value": "4"}, format="json")

        assert int_parameter(MIN_NOTICE_PARAMETER, DEFAULT_MIN_NOTICE_DAYS) == 4


class TestCalendarCheck:
    def test_business_day(self, api_client):
        body = api_client.get(CHECK_URL, {"date": "2026-10-09"}).json()

        assert body["is_business_day"] is True
        assert body["is_valid"] is True
        assert body["next_business_day"] == "2026-10-09"
        assert body["holiday"] is None
        assert body["message"] is None
        assert body["is_within_attention_hours"] is None

    def test_weekend_suggests_next_business_day(self, api_client):
        body = api_client.get(CHECK_URL, {"date": "2026-10-10"}).json()

        assert body["is_business_day"] is False
        assert body["is_valid"] is False
        assert body["day_of_week"] == 5
        assert body["next_business_day"] == "2026-10-12"
        assert body["message"] == "La Biblioteca no atiende los días sábado."

    def test_holiday(self, api_client):
        Holiday.objects.create(date=MONDAY, name="Diversidad")

        body = api_client.get(CHECK_URL, {"date": "2026-10-12"}).json()

        assert body["is_business_day"] is False
        assert body["holiday"] == {"date": "2026-10-12", "name": "Diversidad"}
        assert body["next_business_day"] == "2026-10-13"
        assert body["message"] == "El 2026-10-12 es festivo (Diversidad)."

    def test_time_outside_attention_hours(self, api_client):
        make_schedule(4, (8, 0), (12, 0))

        inside = api_client.get(CHECK_URL, {"date": "2026-10-09", "time": "09:30"}).json()
        outside = api_client.get(CHECK_URL, {"date": "2026-10-09", "time": "12:00"}).json()

        assert inside["is_within_attention_hours"] is True
        assert inside["is_valid"] is True
        assert outside["is_within_attention_hours"] is False
        assert outside["is_valid"] is False
        assert outside["is_business_day"] is True
        assert outside["message"] == "La hora está fuera del horario de atención de ese día."

    def test_schedule_defines_working_weekdays(self, api_client):
        make_schedule(5, (8, 0), (12, 0))

        assert api_client.get(CHECK_URL, {"date": "2026-10-10"}).json()["is_business_day"]
        assert not api_client.get(CHECK_URL, {"date": "2026-10-09"}).json()["is_business_day"]

    @pytest.mark.parametrize(
        ("params", "field", "message"),
        [
            ({}, "date", "Envía la fecha a verificar en `date`."),
            ({"date": "mañana"}, "date", "La fecha no es válida. Usa el formato AAAA-MM-DD."),
            (
                {"date": "2026-10-09", "time": "tarde"},
                "time",
                "La hora no es válida. Usa el formato HH:MM.",
            ),
        ],
    )
    def test_invalid_query(self, api_client, params, field, message):
        response = api_client.get(CHECK_URL, params)

        assert response.status_code == 400
        assert response.json()[field] == [message]


class TestPermissions:
    @pytest.mark.parametrize("url", [PERIODS_URL, HOLIDAYS_URL, SCHEDULES_URL, CHECK_URL])
    def test_catalogs_are_public_to_read(self, api_client, url):
        params = {"date": "2026-10-09"} if url == CHECK_URL else {}
        assert api_client.get(url, params).status_code == 200

    @pytest.mark.parametrize(
        ("url", "payload"),
        [
            (PERIODS_URL, {"name": "2026-2", "start_date": "2026-08-01", "end_date": "2026-12-05"}),
            (HOLIDAYS_URL, {"date": "2026-10-12", "name": "Diversidad"}),
            (SCHEDULES_URL, {"day_of_week": 0, "opening_time": "07:00", "closing_time": "12:00"}),
            (PARAMETERS_URL, {"code": "p", "value": "1"}),
        ],
    )
    def test_user_without_permission_cannot_write(self, student_client, url, payload):
        response = student_client.post(url, payload, format="json")

        assert response.status_code == 403
        assert response.json()["detail"] == "No tienes permiso para realizar esta acción."

    def test_user_without_permission_cannot_edit_or_delete(self, student_client):
        holiday = Holiday.objects.create(date=MONDAY, name="Diversidad")
        schedule = make_schedule(0, (7, 0), (12, 0))

        assert student_client.patch(holiday_url(holiday.pk), {"name": "x"}).status_code == 403
        assert student_client.delete(holiday_url(holiday.pk)).status_code == 403
        assert student_client.delete(schedule_url(schedule.pk)).status_code == 403
        assert Holiday.objects.filter(name="Diversidad").exists()

    def test_parameters_are_not_public(self, api_client, student_client):
        GeneralParameter.objects.create(code="p", value="1")

        assert api_client.get(PARAMETERS_URL).status_code == 401
        assert student_client.get(PARAMETERS_URL).status_code == 403
        assert student_client.get(parameter_url("p")).status_code == 403

    def test_anonymous_cannot_write(self, api_client):
        response = api_client.post(HOLIDAYS_URL, {"date": "2026-10-12", "name": "x"})
        assert response.status_code == 401

    def test_administrator_role_has_the_permission(self, admin):
        assert admin.has_perm("system_config.manage_parameters")
