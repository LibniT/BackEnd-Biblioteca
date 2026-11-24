"""Files of the statistics report (HU-26, CA2): Excel (XLSX), CSV and PDF.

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
PDF_TYPE = "application/pdf"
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
    ("Sede", "campus"),
    ("Temática", "topic"),
    ("Tiempo de respuesta (h)", "response_hours"),
    ("Duración del préstamo (h)", "loan_hours"),
    ("Calificación", "rating"),
]
DIMENSION_TITLES = {
    "by_service": "Por servicio",
    "by_month": "Por mes",
    "by_semester": "Por semestre",
    "by_user_type": "Por tipo de usuario",
    "by_program": "Por programa",
    "by_department": "Por dependencia",
    "by_status": "Por estado",
    "by_modality": "Por modalidad",
    "by_campus": "Por sede",
    "by_topic": "Por temática",
    "by_weekday": "Por día de la semana",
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
    yield ["Asistentes registrados", summary["attendees"]]
    yield ["Calificación promedio", summary["average_rating"] or "Sin calificaciones"]
    response = summary["response_hours"]
    for label, hours in zip(response["labels"], response["values"], strict=True):
        yield [f"Horas hasta la primera respuesta · {label}", hours]
    loans = summary["tablet_loans"]
    if loans["returned"]:
        yield ["Tablets: duración promedio (h)", loans["average_hours"]]
        yield [f"Tablets: {loans['standard_hours']} h o menos", loans["up_to_standard"]]
        yield ["Tablets: devueltas antes de 1 h", loans["under_one_hour"]]
    for name in [*DIMENSIONS, "by_topic", "by_month", "by_semester", "by_weekday"]:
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


# --- PDF ---------------------------------------------------------------------------------

PAGE_WIDTH, PAGE_HEIGHT = 595, 842  # A4 in points
MARGIN, LEADING, FONT_SIZE = 50, 15, 10
LINES_PER_PAGE = (PAGE_HEIGHT - 2 * MARGIN) // LEADING


def _pdf_text(value) -> bytes:
    """A PDF string in WinAnsi (Latin-1 covers Spanish), with ( ) and \\ escaped."""
    text = str(value).encode("cp1252", "replace")
    return text.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def pdf_file(summary: dict, period: str) -> bytes:
    """The summary of the indicators as a plain PDF report, one row per line.

    shortcut: text only, written by hand (no PDF library in the project); move to a
    library such as reportlab if the report needs charts or a designed layout.
    """
    lines = ["Estadísticas de uso de servicios · Biblioteca UPC", ""]
    for row in summary_rows(summary, period):
        if not row:
            lines.append("")
        elif row[1] == "Usos":  # the title of a section
            lines.append(row[0].upper())
        else:
            lines.append(f"{row[0]}: {row[1]}")
    pages = [lines[i : i + LINES_PER_PAGE] for i in range(0, len(lines), LINES_PER_PAGE)]

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]  # the page tree is filled below
    font = 3
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    kids = []
    for page in pages:
        stream = [b"BT", f"/F1 {FONT_SIZE} Tf {LEADING} TL".encode()]
        stream.append(f"{MARGIN} {PAGE_HEIGHT - MARGIN} Td".encode())
        stream += [b"(" + _pdf_text(line) + b") Tj T*" for line in page]
        stream.append(b"ET")
        content = b"\n".join(stream)
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        content_id = len(objects)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
            b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
            % (PAGE_WIDTH, PAGE_HEIGHT, font, content_id)
        )
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % kid for kid in kids),
        len(kids),
    )

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    out.writelines(b"%010d 00000 n \n" % offset for offset in offsets)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    )
    return out.getvalue()
