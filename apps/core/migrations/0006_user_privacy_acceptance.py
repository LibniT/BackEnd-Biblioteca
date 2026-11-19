from django.db import migrations, models


class Migration(migrations.Migration):
    """Record who accepted the personal data policy, when and which version.

    Both columns allow empty values, so adding them does not rewrite existing users.
    """

    dependencies = [
        ("core", "0005_role_code_required"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="privacy_accepted_at",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="aceptó la política de datos"
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="privacy_version",
            field=models.CharField(
                blank=True, max_length=100, verbose_name="versión de la política aceptada"
            ),
        ),
    ]
