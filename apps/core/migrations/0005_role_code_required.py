from django.db import migrations, models


class Migration(migrations.Migration):
    """Every role has a code after 0004: make it required."""

    dependencies = [
        ("core", "0004_restructure_roles"),
    ]

    operations = [
        migrations.AlterField(
            model_name="role",
            name="code",
            field=models.SlugField(
                "código",
                max_length=50,
                unique=True,
                help_text="Identificador fijo del rol (p. ej. «facilitador»); el nombre puede "
                "cambiar.",
            ),
        ),
    ]
