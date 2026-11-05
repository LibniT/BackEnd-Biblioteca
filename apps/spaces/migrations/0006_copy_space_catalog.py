"""Copy the type and location the portal kept in the `space-catalog` parameter.

Until 0005 the portal saved them as {"<space id>": {"kind": ..., "location": ...}}.
Codes and Spanish names are both accepted; an unknown value, an unknown space or a
field already filled is skipped. The parameter is left as it was.
"""

import json

from django.db import migrations

PARAMETER = "space-catalog"
# Frozen copies of SpaceKind and SpaceLocation: a migration must not import the models.
CHOICES = {
    "kind": {
        "STUDY_ROOM": "Sala de estudio",
        "MEETING_ROOM": "Sala de reuniones",
        "MULTIMEDIA_ROOM": "Sala multimedia",
        "CUBICLE": "Cubículo",
        "LABORATORY": "Laboratorio",
    },
    "location": {
        "LIBRARY_FLOOR_1": "Biblioteca piso 1",
        "LIBRARY_FLOOR_2": "Biblioteca piso 2",
    },
}


def _code(field, value):
    if not isinstance(value, str):
        return None
    wanted = value.strip().casefold()
    for code, label in CHOICES[field].items():
        if wanted in (code.casefold(), label.casefold()):
            return code
    return None


def copy_space_catalog(apps, schema_editor):
    GeneralParameter = apps.get_model("system_config", "GeneralParameter")
    Space = apps.get_model("spaces", "Space")
    parameter = GeneralParameter.objects.filter(code=PARAMETER).first()
    if parameter is None:
        return
    try:
        catalog = json.loads(parameter.value)
    except ValueError:
        return
    if not isinstance(catalog, dict):
        return
    for space_id, entry in catalog.items():
        if not isinstance(entry, dict) or not str(space_id).isdigit():
            continue
        space = Space.objects.filter(pk=int(space_id)).first()
        if space is None:
            continue
        changed = []
        for field in CHOICES:
            code = _code(field, entry.get(field))
            if code and not getattr(space, field):
                setattr(space, field, code)
                changed.append(field)
        if changed:
            space.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [
        ("spaces", "0005_space_kind_location"),
        ("system_config", "0002_seed_permission_and_parameters"),
    ]

    operations = [migrations.RunPython(copy_space_catalog, migrations.RunPython.noop)]
