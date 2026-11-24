"""The conditions of use of the tablet loan as a page of the portal (slug
`condiciones-tablets`), so the apps read it from GET /portal/contents/condiciones-tablets/.

It starts as a draft: the library writes the real text and publishes it.
"""

from django.db import migrations


def seed(apps, schema_editor):
    Content = apps.get_model("portal", "Content")
    Content.objects.get_or_create(
        slug="condiciones-tablets",
        defaults={
            "title": "Condiciones de uso del préstamo de tablets",
            "content_type": "PAGE",
            "body": "La biblioteca escribe aquí las condiciones de uso del préstamo de tablets.",
            "status": "DRAFT",
        },
    )


class Migration(migrations.Migration):
    dependencies = [("portal", "0007_seed_home_photos_permission")]

    # Reverse does nothing: the library may have written the text already.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
