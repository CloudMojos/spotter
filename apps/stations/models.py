from django.contrib.gis.db import models
from django.db.models import Q


class FuelDataset(models.Model):
    class Status(models.TextChoices):
        LOADING = "LOADING", "Loading"
        ACTIVE = "ACTIVE", "Active"
        ARCHIVED = "ARCHIVED", "Archived"

    filename = models.CharField(max_length=255)
    checksum = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=8, choices=Status, default=Status.LOADING)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["status"], condition=Q(status="ACTIVE"), name="stations_one_active_dataset"
            ),
        )

    def __str__(self):
        return self.filename


class FuelStation(models.Model):
    class GeocodingStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        VERIFIED = "VERIFIED", "Verified"
        AMBIGUOUS = "AMBIGUOUS", "Ambiguous"
        FAILED = "FAILED", "Failed"

    identity = models.CharField(max_length=64, unique=True, editable=False)
    opis_id = models.PositiveBigIntegerField(db_index=True)
    name = models.CharField(max_length=255)
    name_variants = models.JSONField(default=list, blank=True)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    location = models.PointField(geography=True, srid=4326, spatial_index=True, null=True, blank=True)
    geocoding_status = models.CharField(
        max_length=9, choices=GeocodingStatus, default=GeocodingStatus.PENDING,
    )
    geocoding_source = models.CharField(max_length=40, blank=True)
    geocoding_attribution = models.CharField(max_length=255, blank=True)
    geocoding_confidence = models.FloatField(null=True, blank=True)
    geocoding_confidence_state = models.FloatField(null=True, blank=True)
    geocoding_confidence_city = models.FloatField(null=True, blank=True)
    geocoded_at = models.DateTimeField(null=True, blank=True)
    geocoding_attempts = models.PositiveIntegerField(default=0)
    effective_price = models.DecimalField(max_digits=12, decimal_places=8, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = (
            models.Index(fields=["state", "geocoding_status"], name="stations_state_status_idx"),
            models.Index(fields=["geocoding_status", "id"], name="stations_status_id_idx"),
        )
        constraints = (
            models.CheckConstraint(condition=Q(opis_id__gt=0), name="stations_opis_positive"),
            models.CheckConstraint(
                condition=Q(effective_price__isnull=True) | Q(effective_price__gt=0, effective_price__lt=10000),
                name="stations_effective_price_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(geocoding_status="VERIFIED", location__isnull=False)
                    | Q(geocoding_status__in=["PENDING", "AMBIGUOUS", "FAILED"], location__isnull=True)
                ),
                name="stations_verified_location",
            ),
        )

    def __str__(self):
        return f"{self.name} ({self.opis_id})"


class FuelPrice(models.Model):
    station = models.ForeignKey(FuelStation, on_delete=models.PROTECT)
    dataset = models.ForeignKey(FuelDataset, on_delete=models.PROTECT)
    rack_id = models.PositiveBigIntegerField()
    retail_price = models.DecimalField(max_digits=12, decimal_places=8)
    source_row = models.PositiveIntegerField()
    source_name = models.CharField(max_length=255)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["dataset", "source_row"], name="stations_price_dataset_source_row"
            ),
            models.CheckConstraint(condition=Q(retail_price__gt=0, retail_price__lt=10000), name="stations_retail_price_positive"),
        )


class GeocodingCacheEntry(models.Model):
    query_hash = models.CharField(max_length=64, primary_key=True)
    results = models.JSONField()
    cached_at = models.DateTimeField(auto_now=True)
