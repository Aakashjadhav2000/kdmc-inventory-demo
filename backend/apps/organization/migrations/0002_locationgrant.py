from django.conf import settings
from django.db import migrations, models
from django.db.models import deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("organization", "0001_initial"),
    ]
    operations = [
        migrations.CreateModel(
            name="LocationGrant",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("active", models.BooleanField(default=True)),
                ("employee", models.ForeignKey(on_delete=deletion.PROTECT, related_name="location_grants", to=settings.AUTH_USER_MODEL)),
                ("location", models.ForeignKey(on_delete=deletion.PROTECT, to="organization.location")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("employee", "location"), name="unique_employee_location_grant")]
            },
        ),
    ]
