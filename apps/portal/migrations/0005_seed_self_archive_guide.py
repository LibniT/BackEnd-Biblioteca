"""Seed the self-archiving guide (HU-11) as a draft page and the repository URL parameter.

Both are [PENDIENTE]: the Library confirms the text and publishes the page from the
admin or /api/v1/portal/manage/contents/, and sets `repository-url` in the general
parameters. While the URL is empty the API reports the repository as not available.

It only creates what is missing, so content the Library already edited is kept.
"""

from django.db import migrations

SLUG = "autoarchivo"
TITLE = "Autoarchivo en el Repositorio Institucional"
BODY = """[PENDIENTE: confirmar con la Biblioteca]

## Procedimiento
[PENDIENTE] Pasos para depositar un trabajo en el Repositorio Institucional.

## Requisitos
[PENDIENTE] Documentos y autorizaciones que se necesitan antes de depositar.

## Formatos
[PENDIENTE] Formatos de archivo aceptados y tamaño máximo.

## Metadatos
[PENDIENTE] Datos que se deben diligenciar: título, autores, resumen, palabras clave,
programa, director y fecha.
"""

PARAMETER_CODE = "repository-url"
PARAMETER_DESCRIPTION = (
    "URL del depósito del Repositorio Institucional para el autoarchivo (HU-11). "
    "[PENDIENTE: la define la Biblioteca]"
)


def seed(apps, schema_editor):
    Content = apps.get_model("portal", "Content")
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")

    Content.objects.get_or_create(
        slug=SLUG,
        defaults={"title": TITLE, "content_type": "PAGE", "status": "DRAFT", "body": BODY},
    )
    GeneralParameter.objects.get_or_create(
        code=PARAMETER_CODE,
        defaults={"value": "", "data_type": "STRING", "description": PARAMETER_DESCRIPTION},
    )


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0004_seed_resource_permission"),
        ("system_config", "0002_seed_permission_and_parameters"),
    ]

    operations = [
        # Reverse does nothing: the Library may have edited or published them.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
