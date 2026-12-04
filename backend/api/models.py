import uuid
from decimal import Decimal
from django.contrib.auth.models import User
from django.db import models
from django.db.models import Q


class Theatre(models.Model):
    name = models.CharField(max_length=200)
    city = models.CharField(max_length=100)

    def __str__(self):
        return f"{self.name} ({self.city})"


class Screen(models.Model):
    theatre = models.ForeignKey(Theatre, on_delete=models.CASCADE, related_name="screens")
    name = models.CharField(max_length=100)
    rows = models.PositiveIntegerField(default=6)
    seats_per_row = models.PositiveIntegerField(default=8)

    def generate_seats(self):
        """Idempotently generate seats A.. by rows x seats_per_row."""
        if self.rows > 26:
            raise ValueError("rows cannot exceed 26")
        created_count = 0
        for row_idx in range(self.rows):
            row_label = chr(ord("A") + row_idx)
            for number in range(1, self.seats_per_row + 1):
                _, created = Seat.objects.get_or_create(
                    screen=self,
                    row=row_label,
                    number=number,
                )
                if created:
                    created_count += 1
        return created_count

    def __str__(self):
        return f"{self.theatre.name} - {self.name}"


class Seat(models.Model):
    screen = models.ForeignKey(Screen, on_delete=models.CASCADE, related_name="seats")
    row = models.CharField(max_length=1)
    number = models.IntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["screen", "row", "number"],
                name="unique_seat_per_screen",
            )
        ]
        ordering = ["row", "number"]

    def __str__(self):
        return f"{self.row}{self.number} - {self.screen}"


class Show(models.Model):
    screen = models.ForeignKey(Screen, on_delete=models.CASCADE, related_name="shows")
    title = models.CharField(max_length=200)
    genre = models.CharField(max_length=100)
    date = models.DateField()
    time = models.TimeField()
    price = models.DecimalField(max_digits=6, decimal_places=2)

    def __str__(self):
        return self.title


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONFIRMED = "CONFIRMED", "Confirmed"
        EXPIRED = "EXPIRED", "Expired"
        CANCELLED = "CANCELLED", "Cancelled"

    show = models.ForeignKey(Show, on_delete=models.CASCADE, related_name="bookings")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="bookings")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    total_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Booking #{self.id} for {self.show.title} ({self.status})"


class BookingSeat(models.Model):
    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="booking_seats",
    )
    show = models.ForeignKey(
        Show,
        on_delete=models.CASCADE,
        related_name="booking_seats",
    )
    seat = models.ForeignKey(
        Seat,
        on_delete=models.CASCADE,
        related_name="booking_seats",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["show", "seat"],
                condition=Q(is_active=True),
                name="unique_active_booking_seat_per_show",
            )
        ]

    def __str__(self):
        state = "active" if self.is_active else "inactive"
        return f"{self.show.title} - {self.seat.row}{self.seat.number} ({state})"


def generate_provider_reference():
    return f"pay_{uuid.uuid4().hex}"


class Payment(models.Model):
    class Status(models.TextChoices):
        INITIATED = "INITIATED", "Initiated"
        SUCCEEDED = "SUCCEEDED", "Succeeded"
        FAILED = "FAILED", "Failed"
        CANCELLED = "CANCELLED", "Cancelled"
        REFUNDED = "REFUNDED", "Refunded"

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INITIATED,
    )
    provider_reference = models.CharField(
        max_length=64,
        unique=True,
        default=generate_provider_reference,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["booking"],
                condition=Q(status__in=["INITIATED", "SUCCEEDED"]),
                name="unique_live_payment_per_booking",
            )
        ]

    def __str__(self):
        return f"{self.provider_reference} ({self.status})"


class PaymentEvent(models.Model):
    event_id = models.CharField(max_length=100, unique=True)
    payment = models.ForeignKey(
        Payment,
        on_delete=models.CASCADE,
        related_name="events",
    )
    event_type = models.CharField(max_length=50)
    processed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.event_id} ({self.event_type})"
