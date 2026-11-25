"""#252 y #310 · Datos de la constancia del préstamo: tablet, firma, estado del formato y código."""

import pytest
from django.urls import reverse

from apps.core.models import Campus, RequestStatus
from apps.tablets.models import TabletLoan
from apps.tablets.services import receipt_code
from apps.tablets.tests.conftest import LOAN_DAY, client_for, make_loan, make_tablet

pytestmark = pytest.mark.django_db

SIGNATURE = {
    "path": "M10 20 L12 22 L15.5 30",
    "width": 320,
    "height": 160,
    "signed_at": "2026-11-24 08:05",
}


def deliver(staff, loan, **body):
    return client_for(staff).post(
        reverse("tablets:manage-loan-deliver", args=[loan.pk]),
        {"tablet": "T-01", "device_condition": "GOOD", **body},
        format="json",
    )


def give_back(staff, loan):
    return client_for(staff).post(
        reverse("tablets:manage-loan-return", args=[loan.pk]),
        {"device_condition": "GOOD"},
        format="json",
    )


@pytest.fixture
def tablet():
    return make_tablet("T-01", brand="Samsung", asset_value=1470000)


class TestInventory:
    def test_brand_value_and_type(self, staff):
        response = client_for(staff).post(
            reverse("tablets:manage-tablet-list"),
            {
                "internal_code": "T-20",
                "serial": "SN-20",
                "model": "Tab A8",
                "brand": "Samsung",
                "asset_value": 1470000,
            },
            format="json",
        )

        assert response.status_code == 201, response.json()
        assert response.json()["device_type"] == "Tablet"
        assert (response.json()["brand"], response.json()["asset_value"]) == ("Samsung", 1470000)


class TestDelivery:
    def test_signature_and_format_condition_are_kept(self, staff, student, tablet):
        staff.position = "Auxiliar de biblioteca"
        staff.save()
        loan = make_loan(None, student)

        response = deliver(staff, loan, format_condition="OPTIMAL", signature=SIGNATURE)

        assert response.status_code == 200, response.json()
        delivery = response.json()["delivery"]
        assert delivery["format_condition"] == "OPTIMAL"
        assert delivery["signature"] == {**SIGNATURE, "width": 320.0, "height": 160.0}
        assert delivery["responsible_position"] == "Auxiliar de biblioteca"
        assert response.json()["tablet_brand"] == "Samsung"
        assert response.json()["tablet_asset_value"] == 1470000

    def test_paper_signature_is_null(self, staff, student, tablet):
        loan = make_loan(None, student)
        response = deliver(staff, loan, signature=None)
        assert response.status_code == 200, response.json()
        assert response.json()["delivery"]["signature"] is None

    @pytest.mark.parametrize(
        "signature",
        [
            {**SIGNATURE, "path": "M10 20 C 1 2 3 4"},  # curves are not allowed
            {**SIGNATURE, "path": "<script>"},
            {**SIGNATURE, "path": "M1 1" + " L2 2" * 15000},  # over 60 000 characters
            {**SIGNATURE, "width": 0},
            {key: value for key, value in SIGNATURE.items() if key != "signed_at"},
        ],
    )
    def test_an_invalid_signature_is_rejected(self, staff, student, tablet, signature):
        loan = make_loan(None, student)

        response = deliver(staff, loan, signature=signature)

        assert response.status_code == 400
        assert response.json() == {"signature": ["La firma no es válida: vuelve a firmar."]}
        assert TabletLoan.objects.get(pk=loan.pk).service_request.status == RequestStatus.APPROVED

    def test_other_needs_observations(self, staff, student, tablet):
        loan = make_loan(None, student)

        assert deliver(staff, loan, format_condition="OTHER").status_code == 400
        response = deliver(staff, loan, format_condition="OTHER", observations="Pantalla rayada")
        assert response.status_code == 200, response.json()


class TestReceiptCode:
    def test_set_when_the_tablet_comes_back(self, staff, student, tablet):
        loan = make_loan(None, student)
        assert deliver(staff, loan, signature=SIGNATURE).json()["receipt_code"] == ""

        code = give_back(staff, loan).json()["receipt_code"]

        assert len(code) == 64 and int(code, 16) >= 0
        assert TabletLoan.objects.get(pk=loan.pk).receipt_code == code


class TestRequesterData:
    def test_the_profile_fills_the_form(self, student):
        student.campus, student.phone = Campus.AGUACHICA, "3001234567"
        student.save()
        make_tablet("T-01")

        response = client_for(student).post(
            reverse("tablets:loan-list"),
            {
                "date": LOAN_DAY.isoformat(),
                "start_time": "08:00",
                "accept_terms": True,
                "faculty": "Ciencias Básicas",
            },
            format="json",
        )

        assert response.status_code == 201, response.json()
        body = response.json()
        assert (body["campus"], body["contact_phone"], body["faculty"]) == (
            Campus.AGUACHICA,
            "3001234567",
            "Ciencias Básicas",
        )


class TestStaffSignature:
    PROFILE_URL = reverse("core:my-profile")

    def test_saved_on_the_profile_and_removed_with_null(self, staff):
        client = client_for(staff)

        saved = client.patch(self.PROFILE_URL, {"signature": SIGNATURE}, format="json")
        assert saved.status_code == 200, saved.json()
        assert saved.json()["signature"] == {**SIGNATURE, "width": 320.0, "height": 160.0}
        assert client.get(self.PROFILE_URL).json()["signature"]["path"] == SIGNATURE["path"]

        removed = client.patch(self.PROFILE_URL, {"signature": None}, format="json")
        assert removed.json()["signature"] is None

    def test_an_invalid_one_is_rejected(self, staff):
        response = client_for(staff).patch(
            self.PROFILE_URL, {"signature": {**SIGNATURE, "path": "<script>"}}, format="json"
        )
        assert response.status_code == 400
        assert response.json() == {"signature": ["La firma no es válida: vuelve a firmar."]}

    def test_the_receipt_keeps_it_as_it_was_that_day(self, staff, student, tablet):
        client_for(staff).patch(self.PROFILE_URL, {"signature": SIGNATURE}, format="json")
        loan = make_loan(None, student)
        deliver(staff, loan, signature=SIGNATURE)

        body = give_back(staff, loan).json()
        client_for(staff).patch(self.PROFILE_URL, {"signature": None}, format="json")
        later = client_for(staff).get(reverse("tablets:manage-loan-detail", args=[loan.pk])).json()

        stored = {**SIGNATURE, "width": 320.0, "height": 160.0}
        assert later["delivery"]["responsible_signature"] == stored
        assert later["return_record"]["responsible_signature"] == stored
        assert later["receipt_code"] == body["receipt_code"]
        # The code covers the staff signatures: without them it would be another one.
        saved = TabletLoan.objects.select_related("delivery", "return_record").get(pk=loan.pk)
        saved.delivery.responsible_signature = saved.return_record.responsible_signature = None
        assert receipt_code(saved, saved.return_record) != body["receipt_code"]

    def test_without_a_profile_signature_it_is_null(self, staff, student, tablet):
        loan = make_loan(None, student)
        body = deliver(staff, loan).json()
        assert body["delivery"]["responsible_signature"] is None
