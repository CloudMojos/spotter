from typing import ClassVar

import django.contrib.gis.db.models.fields
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies: ClassVar = []

    operations: ClassVar = [
        migrations.CreateModel(
            name="FuelDataset",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("filename", models.CharField(max_length=255)),
                ("checksum", models.CharField(max_length=64, unique=True)),
                ("status", models.CharField(
                    choices=[("LOADING", "Loading"), ("ACTIVE", "Active"), ("ARCHIVED", "Archived")],
                    default="LOADING", max_length=8,
                )),
                ("imported_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [models.UniqueConstraint(
                    fields=("status",), condition=models.Q(status="ACTIVE"), name="stations_one_active_dataset",
                )],
            },
        ),
        migrations.CreateModel(
            name="FuelStation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("identity", models.CharField(editable=False, max_length=64, unique=True)),
                ("opis_id", models.PositiveBigIntegerField(db_index=True)),
                ("name", models.CharField(max_length=255)),
                ("name_variants", models.JSONField(blank=True, default=list)),
                ("address", models.CharField(max_length=255)),
                ("city", models.CharField(max_length=100)),
                ("state", models.CharField(max_length=2)),
                ("location", django.contrib.gis.db.models.fields.PointField(blank=True, geography=True, null=True)),
                ("geocoding_status", models.CharField(
                    choices=[("PENDING", "Pending"), ("VERIFIED", "Verified"),
                             ("AMBIGUOUS", "Ambiguous"), ("FAILED", "Failed")],
                    default="PENDING", max_length=9,
                )),
                ("geocoding_source", models.CharField(blank=True, max_length=40)),
                ("geocoding_attribution", models.CharField(blank=True, max_length=255)),
                ("geocoding_confidence", models.FloatField(blank=True, null=True)),
                ("geocoded_at", models.DateTimeField(blank=True, null=True)),
                ("geocoding_attempts", models.PositiveIntegerField(default=0)),
                ("effective_price", models.DecimalField(blank=True, decimal_places=8, max_digits=12, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "indexes": [
                    models.Index(fields=["state", "geocoding_status"], name="stations_state_status_idx"),
                    models.Index(fields=["geocoding_status", "id"], name="stations_status_id_idx"),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(opis_id__gt=0), name="stations_opis_positive",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(effective_price__isnull=True) | models.Q(effective_price__gt=0, effective_price__lt=10000),
                        name="stations_effective_price_positive",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(geocoding_status="VERIFIED", location__isnull=False)
                        | models.Q(geocoding_status__in=["PENDING", "AMBIGUOUS", "FAILED"], location__isnull=True),
                        name="stations_verified_location",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="FuelPrice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rack_id", models.PositiveBigIntegerField()),
                ("retail_price", models.DecimalField(decimal_places=8, max_digits=12)),
                ("source_row", models.PositiveIntegerField()),
                ("source_name", models.CharField(max_length=255)),
                ("dataset", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="stations.fueldataset")),
                ("station", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="stations.fuelstation")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("dataset", "source_row"), name="stations_price_dataset_source_row",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(retail_price__gt=0, retail_price__lt=10000), name="stations_retail_price_positive",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="GeocodingCacheEntry",
            fields=[
                ("query_hash", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("results", models.JSONField()),
                ("cached_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.RunSQL(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'spotter_web') THEN
                    REVOKE INSERT, UPDATE, DELETE ON
                        stations_fueldataset, stations_fuelstation, stations_fuelprice FROM spotter_web;
                    REVOKE ALL ON stations_geocodingcacheentry FROM spotter_web;
                    REVOKE ALL ON SEQUENCE stations_fueldataset_id_seq, stations_fuelstation_id_seq,
                        stations_fuelprice_id_seq FROM spotter_web;
                END IF;
            END $$;
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
