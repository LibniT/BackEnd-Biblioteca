"""Files of the statistics report (HU-26, CA2): Excel (XLSX) and CSV.

The detail has no e-mail, identity document or phone (Ley 1581 de 2012). Text
that a spreadsheet would run as a formula is prefixed with an apostrophe.
"""

import csv
import datetime
import io

from django.db.models import QuerySet
from django.utils import timezone
from openpyxl import Workbook

from .models import StatisticalRecord
from .selectors import DIMENSIONS

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_TYPE = "text/csv; charset=utf-8"
# A cell starting with one of these runs as a formula in Excel or LibreOffice.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

DETAIL_COLUMNS = [
    ("Solicitud", "service_request_id"),
    ("Servicio", "get_request_type_display"),
    ("Estado final", "get_final_status_display"),
    ("Tipo de usuario", "get_user_type_display"),
    ("Programa", "program"),
    ("Dependencia", "department"),
    ("Semestre", "semester"),
    ("Modalidad", "get_modality_display"),
    ("Finalidad", "purpose"),
    ("Inicio del servicio", "start_datetime"),
    ("Fin del servicio", "end_datetime"),
]
DIMENSION_TITLES = {
    "by_service": "Por servicio",
    "by_month": "Por mes",
    "by_user_type": "Por tipo de usuario",
    "by_program": "Por programa",
    "by_department": "Por dependencia",
    "by_status": "Por estado",
    "by_modality": "Por modalidad",
}


def safe_text(value):
    """Neutralize formula injection: '=HYPERLINK(...)' is written as text."""
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    return value


def _cell(record: StatisticalRecord, attribute: str):
    value = getattr(record, attribute)
    if callable(value):
        value = value()
    if isinstance(value, datetime.datetime):
        # Spreadsheets have no time zones: write the local (Bogotá) time.
        value = timezone.localtime(value).replace(tzinfo=None)
    return safe_text(value if value is not None else "")


def detail_rows(records: QuerySet[StatisticalRecord]):
    yield [title for title, _ in DETAIL_COLUMNS]
    for record in records.order_by("start_datetime", "pk").iterator():
        yield [_cell(record, attribute) for _, attribute in DETAIL_COLUMNS]


def summary_rows(summary: dict, period: str):
    yield ["Periodo", period]
    yield ["Total de usos", summary["total"]]
    for name in [*DIMENSIONS, "by_month"]:
        yield []
        yield [DIMENSION_TITLES[name], "Usos"]
        series = summary[name]
        for label, value in zip(series["labels"], series["values"], strict=True):
            yield [safe_text(label), value]


def xlsx_file(summary: dict, records: QuerySet[StatisticalRecord], period: str) -> bytes:
    workbook = Workbook(write_only=True)
    for title, rows in (
        ("Resumen", summary_rows(summary, period)),
        ("Detalle", detail_rows(records)),
    ):
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class _Echo:
    def write(self, value):
        return value


def csv_lines(records: QuerySet[StatisticalRecord]):
    """CSV of the detail, line by line. The BOM makes Excel read accents and ñ right."""
    writer = csv.writer(_Echo())
    yield "﻿"
    for row in detail_rows(records):
        yield writer.writerow(row)
