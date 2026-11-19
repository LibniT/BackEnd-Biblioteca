from django.db import migrations, models


class Migration(migrations.Migration):
    """Add Role.code, still optional: 0004 fills it and 0005 makes it required."""

    dependencies = [
        ("core", "0002_seed_roles_and_permissions"),
    ]

    operations = [
        migrations.AddField(
            model_name="role",
            name="code",
            field=models.SlugField(
                "código",
                max_length=50,
                unique=True,
                null=True,
                help_text="Identificador fijo del rol (p. ej. «facilitador»); el nombre puede "
                "cambiar.",
            ),
        ),
    ]
