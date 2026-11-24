"""2.1.0 · Sede, facultad, cargo y foto del perfil, y «Tus datos» en las solicitudes.

The form comes prefilled from the profile; what the person leaves empty takes the profile's
value, and what they correct is kept only in that request.
"""

import datetime
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient

from apps.advisories.models import AdvisoryAppointment, AdvisoryTopic
from apps.core.models import Campus, Modality, User, UserType
from apps.spaces.models import Space, SpaceReservation, SpaceSchedule
from apps.system_config.business_days import next_business_day
from apps.system_config.models import GeneralParameter
from apps.trainings.models import TrainingLine, TrainingRequest

from .test_register_api import PASSWORD

pytestmark = pytest.mark.django_db

PROFILE_URL = reverse("core:my-profile")
TERMS = "Debes aceptar los términos y el tratamiento de datos."


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.TEACHER)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def image_file(fmt="PNG", name="yo.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "teal").save(buffer, format=fmt)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=f"image/{fmt.lower()}")


def far_business_day():
    return next_business_day(datetime.date.today() + datetime.timedelta(days=10))


@pytest.fixture(autouse=True)
def media_in_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def teacher():
    return make_user(
        "docente@unicesar.edu.co",
        "2001",
        phone="3001234567",
        campus=Campus.VALLEDUPAR,
        faculty="Ingenierías y Tecnologías",
        program="Ingeniería de Sistemas",
    )


class TestProfile:
    def test_campus_faculty_and_position(self, teacher):
        response = client_for(teacher).patch(
            PROFILE_URL,
            {"campus": "AGUACHICA", "faculty": "Ciencias Básicas", "position": "Docente"},
            format="json",
        )

        assert response.status_code == 200, response.json()
        body = response.json()
        assert (body["campus"], body["campus_display"]) == ("AGUACHICA", "Aguachica")
        assert (body["faculty"], body["position"]) == ("Ciencias Básicas", "Docente")

    def test_an_unknown_campus_is_rejected(self, teacher):
        response = client_for(teacher).patch(PROFILE_URL, {"campus": "BOGOTA"}, format="json")
        assert response.status_code == 400
        assert response.json() == {"campus": ["La sede debe ser VALLEDUPAR o AGUACHICA."]}

    def test_photo_upload_replace_and_remove(self, teacher, tmp_path):
        client = client_for(teacher)

        first = client.patch(PROFILE_URL, {"photo": image_file()}, format="multipart")
        assert first.status_code == 200, first.json()
        assert first.json()["photo"].startswith("http://testserver/media/avatars/")
        old_name = User.objects.get(pk=teacher.pk).photo.name

        second = client.patch(
            PROFILE_URL, {"photo": image_file("WEBP", "yo.webp")}, format="multipart"
        )
        assert second.status_code == 200, second.json()
        assert not (tmp_path / old_name).exists()  # the replaced file does not stay behind

        removed = client.patch(PROFILE_URL, {"photo": None}, format="json")
        assert removed.status_code == 200
        assert removed.json()["photo"] is None

    def test_a_photo_that_is_not_an_image_is_rejected(self, teacher):
        fake = SimpleUploadedFile("yo.png", b"not an image", content_type="image/png")
        response = client_for(teacher).patch(PROFILE_URL, {"photo": fake}, format="multipart")
        assert response.status_code == 400
        assert "photo" in response.json()


def test_register_keeps_campus_and_faculty(api_client):
    response = api_client.post(
        reverse("core:register"),
        {
            "email": "ana@unicesar.edu.co",
            "password": PASSWORD,
            "institutional_id": "1065000009",
            "first_name": "Ana",
            "last_name": "Pérez",
            "user_type": UserType.STUDENT,
            "program": "Microbiología",
            "semester": "3",
            "campus": "AGUACHICA",
            "faculty": "Ciencias Básicas",
            "accept_privacy": True,
        },
        format="json",
    )

    assert response.status_code == 201, response.json()
    user = User.objects.get(email="ana@unicesar.edu.co")
    assert (user.campus, user.faculty) == (Campus.AGUACHICA, "Ciencias Básicas")


class TestTraining:
    URL = reverse("trainings:request-list")

    @pytest.fixture
    def payload(self):
        return {
            "training_line": TrainingLine.objects.create(name="Bases de datos").pk,
            "modality": Modality.IN_PERSON,
            "desired_date": far_business_day().isoformat(),
            "desired_time": "10:00",
            "objective": "Buscar en Scopus",
            "group_or_subject": "Bases de datos, 7.º semestre, grupo 02",
            "estimated_participants": 25,
            "accept_terms": True,
        }

    def test_notes_and_the_profile_fill_the_form(self, teacher, payload):
        payload |= {"notes": "Traer portátil", "contact_phone": "310 765 4321"}

        response = client_for(teacher).post(self.URL, payload, format="json")

        assert response.status_code == 201, response.json()
        training = TrainingRequest.objects.get()
        assert training.notes == "Traer portátil"
        assert training.contact_phone == "3107654321"  # corrected in the form
        assert (training.campus, training.program) == (Campus.VALLEDUPAR, "Ingeniería de Sistemas")
        assert response.json()["campus"] == Campus.VALLEDUPAR

    def test_terms_are_required(self, teacher, payload):
        response = client_for(teacher).post(
            self.URL, payload | {"accept_terms": False}, format="json"
        )
        assert response.status_code == 400
        assert response.json() == {"accept_terms": [TERMS]}

    def test_at_most_the_parameter_participants(self, teacher, payload):
        too_many = client_for(teacher).post(
            self.URL, payload | {"estimated_participants": 26}, format="json"
        )
        assert too_many.status_code == 400
        assert "divide el grupo" in too_many.json()["estimated_participants"][0]

        GeneralParameter.objects.filter(code="training-max-participants").update(value="30")
        allowed = client_for(teacher).post(
            self.URL, payload | {"estimated_participants": 30}, format="json"
        )
        assert allowed.status_code == 201, allowed.json()


class TestReservation:
    URL = reverse("spaces:reservation-create")

    @pytest.fixture
    def payload(self):
        space = Space.objects.create(name="Sala 1", capacity=8)
        for day in range(7):
            SpaceSchedule.objects.create(
                space=space, day_of_week=day, start_time="08:00", end_time="20:00"
            )
        return {
            "space": space.pk,
            "date": far_business_day().isoformat(),
            "start_time": "10:00",
            "end_time": "11:00",
            "purpose": "Sustentación",
            "estimated_attendees": 4,
            "accept_terms": True,
        }

    def test_support_resources_and_requester_data(self, teacher, payload):
        payload["support_resources"] = ["HDMI", "LAPTOP", "HDMI"]

        response = client_for(teacher).post(self.URL, payload, format="json")

        assert response.status_code == 201, response.json()
        assert response.json()["support_resources"] == ["HDMI", "LAPTOP"]
        reservation = SpaceReservation.objects.get()
        assert (reservation.campus, reservation.faculty) == (
            Campus.VALLEDUPAR,
            "Ingenierías y Tecnologías",
        )

    def test_an_unknown_resource_is_rejected(self, teacher, payload):
        response = client_for(teacher).post(
            self.URL, payload | {"support_resources": ["PROJECTOR"]}, format="json"
        )
        assert response.status_code == 400
        assert "support_resources" in response.json()

    def test_terms_are_required(self, teacher, payload):
        payload.pop("accept_terms")
        response = client_for(teacher).post(self.URL, payload, format="json")
        assert response.status_code == 400
        assert "accept_terms" in response.json()
        assert not SpaceReservation.objects.exists()


def test_advisory_keeps_campus_and_notes(teacher):
    topic = AdvisoryTopic.objects.create(name="Normas APA")
    day = far_business_day()
    while day.weekday() != 0:  # advisories are offered on the default opening hours
        day += datetime.timedelta(days=1)

    response = client_for(teacher).post(
        reverse("advisories:appointment-list"),
        {
            "topic": topic.pk,
            "modality": Modality.VIRTUAL,
            "need_description": "Citar en APA 7",
            "desired_date": day.isoformat(),
            "desired_time": "10:00",
            "group_size": 1,
            "notes": "Tengo el borrador listo",
            "campus": "AGUACHICA",
            "accept_terms": True,
        },
        format="json",
    )

    assert response.status_code == 201, response.json()
    appointment = AdvisoryAppointment.objects.get()
    assert (appointment.campus, appointment.notes) == (Campus.AGUACHICA, "Tengo el borrador listo")
    assert appointment.contact_phone == "3001234567"  # from the profile


def test_a_storage_failure_does_not_break_the_photo_change(teacher, monkeypatch, caplog):
    client = client_for(teacher)
    client.patch(PROFILE_URL, {"photo": image_file()}, format="multipart")

    def fail(self, name):
        raise OSError("bucket down")

    monkeypatch.setattr("django.core.files.storage.FileSystemStorage.delete", fail)
    response = client.patch(PROFILE_URL, {"photo": None}, format="json")

    assert response.status_code == 200
    assert response.json()["photo"] is None
    assert "Could not delete the replaced file" in caplog.text
