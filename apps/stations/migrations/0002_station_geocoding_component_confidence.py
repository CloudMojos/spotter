from typing import ClassVar

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies: ClassVar = [("stations", "0001_initial")]

    operations: ClassVar = [
        migrations.AddField(
            model_name="fuelstation",
            name="geocoding_confidence_state",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="fuelstation",
            name="geocoding_confidence_city",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="fuelstation",
            name="geocoding_confidence_street",
            field=models.FloatField(blank=True, null=True),
        ),
    ]
