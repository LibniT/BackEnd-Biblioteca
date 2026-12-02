"""Seed the program aliases of the contract (sheet Alias_Programas, schema 1.1.0).

Adds the ways the historic reports wrote each program. A blank program needs no alias:
anything without a match is P35. Only creates what is missing, so it is safe to run
again; an alias that already exists keeps its program.
"""

import unicodedata

from django.db import migrations

# (name as written, program code)
ALIASES = [   ('ADMINISTRACION DE EMPRESAS', 'P01'),
    ('ADMINISTRACIÓN DE EMPRESAS', 'P01'),
    ('ADMINISTRACION DE EMPRESAS TURISTICAS Y HOTELERAS', 'P02'),
    ('COMERCIO INTERNACIONAL', 'P03'),
    ('CONTADURIA PUBLICA', 'P04'),
    ('CONTADURÍA PUBLICA', 'P04'),
    ('DERECHO', 'P09'),
    ('ECONOMIA', 'P05'),
    ('ECONÓMIA', 'P05'),
    ('ENFERMERIA', 'P22'),
    ('FISIOTERAPIA', 'P23'),
    ('INGENIERIA AGROINDUSTRIAL', 'P17'),
    ('INGENIERÍA AGROINDUSTRIAL', 'P17'),
    ('INGENIERIA AGROPECUARIA', 'P18'),
    ('INGENIERIA AMBIENTAL Y SANITARIA', 'P19'),
    ('INGENIERÍA AMBIENTAL Y SANITARIA', 'P19'),
    ('INGENIERIA ELECTRONICA', 'P21'),
    ('INGENIERIA DE SISTEMAS', 'P20'),
    ('INGENIERÍA DE SISTEMAS', 'P20'),
    ('INSTRUMENTACION QUIRURGICA', 'P24'),
    ('LICENCIATURA EN ARTE FOLCLOR Y CULTURA', 'P06'),
    ('LICENCIATURA EN ARTES', 'P06'),
    ('LICENCIATURA EN CIENCIAS NATURALES Y EDUCACION AMBIENTAL', 'P12'),
    ('LICENCIATURA EN EDUCACION FISICA, RECREACION Y DEPORTES', 'P13'),
    ('LICENCIATURA EN ESPAÑOL E INGLES', 'P14'),
    ('LICENCIATURA EN LENGUA CASTELLANA E INGLES', 'P14'),
    ('LICENCIATURA EN LITERATURA Y LENGUA CASTELLANA', 'P15'),
    ('LICENCIATURA EN MATEMATICAS', 'P16'),
    ('LICENCIATURA EN MATEMATICAS Y FISICA', 'P16'),
    ('MICROBIOLOGIA', 'P08'),
    ('MUSICA', 'P07'),
    ('PSICOLOGIA', 'P10'),
    ('SOCIOLOGIA', 'P11'),
    ('TECNOLOGIA AGROPECUARIA', 'P25'),
    ('TECNICO PROFESIONAL EN PRODUCCION ACUICOLA CONTINENTAL', 'P26'),
    ('Docente', 'P34'),
    ('DPTO DE ESCUELA BASICA DE PERFECCIONAMIENTO', 'P30'),
    ('MATEMATICA Y ESTADISTICA', 'P32'),
    ('DPTO DE TURISMO', 'P31'),
    ('EONOMÍA', 'P05'),
    ('ING. Y TECNOLOGIA', 'P33'),
    ('LICENCIATURA EN ARTE', 'P06'),
    ('LIC. LITERATURA Y LENGU .C', 'P15'),
    ('Licenciaturas', 'P29'),
    ('maestrante', 'P28'),
    ('MAESTRIA', 'P28'),
    ('MAESTRIA EN PEDAGOGIA AMBIENTAL PARA EL DESARROLLO SOSTENIBLE', 'P27'),
    ('No informado', 'P35')]


def normalize(text):
    # Frozen copy of statistics.models.normalize_program: migrations must not import app code.
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(text.replace(".", "").upper().split())


def seed(apps, schema_editor):
    Program = apps.get_model("statistics", "Program")
    ProgramAlias = apps.get_model("statistics", "ProgramAlias")
    programs = {program.code: program for program in Program.objects.all()}
    for alias, code in ALIASES:
        ProgramAlias.objects.get_or_create(
            alias=normalize(alias), defaults={"program": programs[code]}
        )


class Migration(migrations.Migration):
    dependencies = [("statistics", "0007_academic_event")]

    operations = [
        # Reverse does nothing: removing aliases would change the history of the dashboard.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
