"""Colombian public holidays (Ley 51 de 1983, «Ley Emiliani»).

Used by the seed_library_data command; the administrator can still add or remove
holidays and institutional events in /api/v1/config/holidays/.
"""

import datetime

D = datetime.date
WEEK = datetime.timedelta(days=7)


def _easter(year: int) -> datetime.date:
    """Western Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * l_) // 433
    month = (h + l_ - 7 * m + 90) // 25
    day = (h + l_ - 7 * m + 33 * month + 19) % 32
    return D(year, month, day)


def _next_monday(day: datetime.date) -> datetime.date:
    return day + datetime.timedelta(days=(7 - day.weekday()) % 7)


def colombian_holidays(year: int) -> list[tuple[datetime.date, str]]:
    easter = _easter(year)
    fixed = [
        (D(year, 1, 1), "Año Nuevo"),
        (easter - datetime.timedelta(days=3), "Jueves Santo"),
        (easter - datetime.timedelta(days=2), "Viernes Santo"),
        (D(year, 5, 1), "Día del Trabajo"),
        (D(year, 7, 20), "Día de la Independencia"),
        (D(year, 8, 7), "Batalla de Boyacá"),
        (D(year, 12, 8), "Inmaculada Concepción"),
        (D(year, 12, 25), "Navidad"),
    ]
    # Moved to the following Monday.
    moved = [
        (D(year, 1, 6), "Reyes Magos"),
        (D(year, 3, 19), "San José"),
        (easter + datetime.timedelta(days=39), "Ascensión del Señor"),
        (easter + datetime.timedelta(days=60), "Corpus Christi"),
        (easter + datetime.timedelta(days=68), "Sagrado Corazón"),
        (D(year, 6, 29), "San Pedro y San Pablo"),
        (D(year, 8, 15), "Asunción de la Virgen"),
        (D(year, 10, 12), "Día de la Raza"),
        (D(year, 11, 1), "Todos los Santos"),
        (D(year, 11, 11), "Independencia de Cartagena"),
    ]
    return sorted(fixed + [(_next_monday(day), name) for day, name in moved])
