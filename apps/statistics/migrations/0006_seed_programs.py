"""Seed the program catalog of the Power BI export (Dim_Programa, P01-P35) and its aliases.

Copied from the data team's export example (sheet Programas of the contract, schema 1.0.0).
Every program name is an alias of itself; the extra aliases come from the notes of the
catalog. Only creates what is missing, so it is safe to run on a database that has them.
"""

import unicodedata

from django.db import migrations

# (code, name, level, faculty, report category, note, include in ranking)
PROGRAMS = [
    (
        "P01",
        "Administración de Empresas",
        "Pregrado",
        "Ciencias Administrativas, Contables y Económicas",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P02",
        "Administración de Empresas Turísticas y Hoteleras",
        "Pregrado",
        "Ciencias Administrativas, Contables y Económicas",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P03",
        "Comercio Internacional",
        "Pregrado",
        "Ciencias Administrativas, Contables y Económicas",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P04",
        "Contaduría Pública",
        "Pregrado",
        "Ciencias Administrativas, Contables y Económicas",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P05",
        "Economía",
        "Pregrado",
        "Ciencias Administrativas, Contables y Económicas",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P06",
        "Licenciatura en Artes",
        "Pregrado",
        "Bellas Artes",
        "Programa de pregrado",
        'Incluye "Licenciatura en Arte Folclor y Cultura" (probable misma licenciatura, según el '
        'equipo) y "Licenciatura en Arte".',
        True,
    ),
    ("P07", "Música", "Pregrado", "Bellas Artes", "Programa de pregrado", "", True),
    ("P08", "Microbiología", "Pregrado", "Ciencias Básicas", "Programa de pregrado", "", True),
    (
        "P09",
        "Derecho",
        "Pregrado",
        "Derecho, Ciencias Políticas y Sociales",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P10",
        "Psicología",
        "Pregrado",
        "Derecho, Ciencias Políticas y Sociales",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P11",
        "Sociología",
        "Pregrado",
        "Derecho, Ciencias Políticas y Sociales",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P12",
        "Licenciatura en Ciencias Naturales y Educación Ambiental",
        "Pregrado",
        "Educación",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P13",
        "Licenciatura en Educación Física, Recreación y Deportes",
        "Pregrado",
        "Educación",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P14",
        "Licenciatura en Español e Inglés",
        "Pregrado",
        "Educación",
        "Programa de pregrado",
        'Incluye "Licenciatura en Lengua Castellana e Inglés" (misma licenciatura, según el '
        "equipo).",
        True,
    ),
    (
        "P15",
        "Licenciatura en Literatura y Lengua Castellana",
        "Pregrado",
        "Educación",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P16",
        "Licenciatura en Matemáticas",
        "Pregrado",
        "Educación",
        "Programa de pregrado",
        'Incluye "Licenciatura en Matemáticas y Física" (probable misma licenciatura, según el '
        "equipo).",
        True,
    ),
    (
        "P17",
        "Ingeniería Agroindustrial",
        "Pregrado",
        "Ingenierías y Tecnologías",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P18",
        "Ingeniería Agropecuaria",
        "Pregrado",
        "Ingenierías y Tecnologías",
        "Programa de pregrado",
        "Solo figura en la sede Aguachica; facultad asignada por el nombre. Validar.",
        True,
    ),
    (
        "P19",
        "Ingeniería Ambiental y Sanitaria",
        "Pregrado",
        "Ingenierías y Tecnologías",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P20",
        "Ingeniería de Sistemas",
        "Pregrado",
        "Ingenierías y Tecnologías",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P21",
        "Ingeniería Electrónica",
        "Pregrado",
        "Ingenierías y Tecnologías",
        "Programa de pregrado",
        "",
        True,
    ),
    ("P22", "Enfermería", "Pregrado", "Ciencias de la Salud", "Programa de pregrado", "", True),
    ("P23", "Fisioterapia", "Pregrado", "Ciencias de la Salud", "Programa de pregrado", "", True),
    (
        "P24",
        "Instrumentación Quirúrgica",
        "Pregrado",
        "Ciencias de la Salud",
        "Programa de pregrado",
        "",
        True,
    ),
    (
        "P25",
        "Tecnología Agropecuaria",
        "Educación continua",
        "Educación continua profesional",
        "Programa de educación continua",
        "Pertenece a educación continua profesional, no a una facultad de pregrado.",
        True,
    ),
    (
        "P26",
        "Técnico Profesional en Producción Acuícola Continental",
        "Educación continua",
        "Educación continua profesional",
        "Programa de educación continua",
        "Pertenece a educación continua profesional, no a una facultad de pregrado.",
        True,
    ),
    (
        "P27",
        "Maestría en Pedagogía Ambiental para el Desarrollo Sostenible",
        "Posgrado",
        "Educación",
        "Programa de posgrado",
        "",
        True,
    ),
    (
        "P28",
        "Maestría (sin especificar)",
        "Posgrado",
        "Sin facultad asignada",
        "Programa de posgrado",
        'Incluye "MAESTRIA" y "maestrante".',
        False,
    ),
    (
        "P29",
        "Licenciaturas (sin especificar)",
        "Pregrado",
        "Sin facultad asignada",
        "Programa de pregrado",
        "Valor genérico del reporte.",
        False,
    ),
    (
        "P30",
        "Dpto. Escuela Básica de Perfeccionamiento",
        "Preuniversitario",
        "Sin facultad asignada",
        "Dependencia o docente",
        "Dependencia de nivel preuniversitario, no programa.",
        False,
    ),
    (
        "P31",
        "Dpto. de Turismo",
        "Dependencia",
        "Ciencias Administrativas, Contables y Económicas",
        "Dependencia o docente",
        "Dependencia, no programa.",
        False,
    ),
    (
        "P32",
        "Dpto. Matemática y Estadística",
        "Dependencia",
        "Educación",
        "Dependencia o docente",
        "Dependencia, no programa.",
        False,
    ),
    (
        "P33",
        "Facultad de Ingeniería y Tecnología (sin programa)",
        "Dependencia",
        "Ingenierías y Tecnologías",
        "Dependencia o docente",
        "Registro a nivel de facultad, sin programa.",
        False,
    ),
    (
        "P34",
        "Docente (sin programa)",
        "Docente",
        "Sin facultad asignada",
        "Dependencia o docente",
        'El reporte trae "Docente" en lugar de un programa.',
        False,
    ),
    (
        "P35",
        "Sin programa registrado",
        "Sin clasificar",
        "Sin facultad asignada",
        "Sin programa registrado",
        'Corresponde al valor "N/A" del reporte: usuarios cuyo programa se perdió en la migración '
        "a Koha. Puede incluir docentes y otros programas.",
        False,
    ),
]

# Other ways the reports write a program (notes of the catalog).
EXTRA_ALIASES = {
    "Licenciatura en Arte Folclor y Cultura": "P06",
    "Licenciatura en Arte": "P06",
    "Licenciatura en Lengua Castellana e Inglés": "P14",
    "Licenciatura en Matemáticas y Física": "P16",
    "Maestría": "P28",
    "Maestrante": "P28",
    "Docente": "P34",
    "No informado": "P35",
    "N/A": "P35",
}


def normalize(text):
    # Frozen copy of statistics.models.normalize_program: migrations must not import app code.
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(text.replace(".", "").upper().split())


def seed(apps, schema_editor):
    Program = apps.get_model("statistics", "Program")
    ProgramAlias = apps.get_model("statistics", "ProgramAlias")
    by_code = {}
    for code, name, level, faculty, category, note, ranking in PROGRAMS:
        by_code[code], _ = Program.objects.get_or_create(
            code=code,
            defaults={
                "name": name,
                "level": level,
                "faculty": faculty,
                "report_category": category,
                "note": note,
                "include_in_ranking": ranking,
            },
        )
    aliases = {name: code for code, name, *_ in PROGRAMS} | EXTRA_ALIASES
    for alias, code in aliases.items():
        ProgramAlias.objects.get_or_create(
            alias=normalize(alias), defaults={"program": by_code[code]}
        )


class Migration(migrations.Migration):
    dependencies = [("statistics", "0005_powerbi_catalog_and_audit")]

    operations = [
        # Reverse does nothing: the dashboard depends on these codes.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
