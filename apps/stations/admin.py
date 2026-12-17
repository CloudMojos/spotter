from django.contrib import admin
from django.utils.html import format_html

from apps.stations.models import FuelDataset, FuelPrice, FuelStation
from integrations.amazon_location import ATTRIBUTION, ATTRIBUTION_URL, SOURCE


class ReadOnlyAdmin(admin.ModelAdmin):
    # Imports and coordinates are maintained by the administrative commands.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FuelStation)
class FuelStationAdmin(ReadOnlyAdmin):
    list_display = (
        "opis_id", "name", "city", "state", "geocoding_status", "has_coordinates",
        "geocoding_confidence_state", "geocoding_confidence_city",
        "effective_price",
    )
    search_fields = ("=opis_id", "name", "city")
    list_filter = ("state", "geocoding_status", "geocoding_source")
    show_full_result_count = False
    exclude = ("identity",)
    readonly_fields = ("coordinate_provider",)

    @admin.display(boolean=True, description="Coordinates")
    def has_coordinates(self, station):
        return station.location is not None

    @admin.display(description="Coordinate provider")
    def coordinate_provider(self, station):
        if station.location and station.geocoding_source == SOURCE:
            return format_html('<a href="{}">{}</a>', ATTRIBUTION_URL, ATTRIBUTION)
        return None


@admin.register(FuelPrice)
class FuelPriceAdmin(ReadOnlyAdmin):
    list_display = ("station", "dataset", "rack_id", "retail_price", "source_row")
    list_select_related = ("station", "dataset")
    search_fields = ("=station__opis_id", "station__name", "station__city", "source_name")
    show_full_result_count = False


@admin.register(FuelDataset)
class FuelDatasetAdmin(ReadOnlyAdmin):
    list_display = ("filename", "status", "imported_at", "checksum")
    list_filter = ("status",)
