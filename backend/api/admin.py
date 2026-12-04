from django.contrib import admin

from .models import Booking, BookingSeat, Payment, PaymentEvent, Screen, Seat, Show, Theatre


@admin.action(description="Generate seats for selected screens")
def generate_seats_action(modeladmin, request, queryset):
    total_created = 0
    for screen in queryset:
        total_created += screen.generate_seats()
    modeladmin.message_user(
        request,
        f"Generated {total_created} new seat(s) across {queryset.count()} screen(s).",
    )


@admin.register(Theatre)
class TheatreAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "city")
    list_filter = ("city",)
    search_fields = ("name", "city")


@admin.register(Screen)
class ScreenAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "theatre", "rows", "seats_per_row")
    list_filter = ("theatre",)
    search_fields = ("name", "theatre__name")
    actions = [generate_seats_action]


@admin.register(Seat)
class SeatAdmin(admin.ModelAdmin):
    list_display = ("id", "screen", "row", "number")
    list_filter = ("screen", "row")
    search_fields = ("row", "screen__name")


@admin.register(Show)
class ShowAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "genre", "screen", "date", "time", "price")
    list_filter = ("genre", "date", "screen")
    search_fields = ("title", "genre")


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("id", "show", "user", "status", "total_price", "expires_at", "created_at")
    list_filter = ("status", "show", "created_at")
    search_fields = ("user__username", "show__title")


@admin.register(BookingSeat)
class BookingSeatAdmin(admin.ModelAdmin):
    list_display = ("id", "booking", "show", "seat", "is_active")
    list_filter = ("is_active", "show")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "provider_reference",
        "booking",
        "user",
        "amount",
        "status",
        "created_at",
        "updated_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("provider_reference", "user__username", "booking__id")
    readonly_fields = ("provider_reference", "amount", "created_at", "updated_at")


@admin.register(PaymentEvent)
class PaymentEventAdmin(admin.ModelAdmin):
    list_display = ("id", "event_id", "payment", "event_type", "processed_at")
    list_filter = ("event_type", "processed_at")
    search_fields = ("event_id", "payment__provider_reference")
    readonly_fields = ("event_id", "payment", "event_type", "processed_at")
