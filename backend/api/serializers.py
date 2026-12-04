from django.contrib.auth.models import User
from rest_framework import serializers

from .models import Booking, Seat, Show


class StrictIntegerField(serializers.IntegerField):
    def to_internal_value(self, data):
        if isinstance(data, bool):
            self.fail("invalid")
        return super().to_internal_value(data)


class ShowSerializer(serializers.ModelSerializer):
    screen_name = serializers.CharField(source="screen.name", read_only=True)
    theatre_name = serializers.CharField(source="screen.theatre.name", read_only=True)

    class Meta:
        model = Show
        fields = [
            "id",
            "screen",
            "screen_name",
            "theatre_name",
            "title",
            "genre",
            "date",
            "time",
            "price",
        ]


class SeatSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    show = serializers.SerializerMethodField()

    class Meta:
        model = Seat
        fields = ["id", "row", "number", "status", "show"]

    def get_status(self, obj):
        unavailable_ids = self.context.get("unavailable_seat_ids", set())
        return "taken" if obj.id in unavailable_ids else "available"

    def get_show(self, obj):
        return self.context.get("show_id")


class BookingCreateSerializer(serializers.Serializer):
    show = StrictIntegerField()
    seats = serializers.ListField(
        child=StrictIntegerField(),
        allow_empty=False,
    )

    def validate_seats(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError("Duplicate seat IDs are not allowed.")
        return value


class BookingSerializer(serializers.ModelSerializer):
    seats = serializers.SerializerMethodField()
    payment_status = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = [
            "id",
            "show",
            "user",
            "status",
            "expires_at",
            "total_price",
            "created_at",
            "updated_at",
            "seats",
            "payment_status",
        ]
        read_only_fields = fields

    def get_seats(self, obj):
        return [
            {
                "id": bs.seat.id,
                "row": bs.seat.row,
                "number": bs.seat.number,
                "show": obj.show_id,
            }
            for bs in obj.booking_seats.select_related("seat").all()
        ]

    def get_payment_status(self, obj):
        payments = list(obj.payments.all())
        if not payments:
            return None
        latest = max(payments, key=lambda p: (p.created_at, p.id))
        return latest.status


class PaymentInitiateSerializer(serializers.Serializer):
    booking_id = StrictIntegerField()


class PaymentWebhookSerializer(serializers.Serializer):
    event_id = serializers.CharField(max_length=100)
    provider_reference = serializers.CharField(max_length=64)
    type = serializers.ChoiceField(
        choices=["payment.succeeded", "payment.failed", "payment.cancelled"]
    )


class PaymentSimulateSerializer(serializers.Serializer):
    payment_id = StrictIntegerField()
    outcome = serializers.ChoiceField(choices=["success", "failure", "cancel"])


class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=1)
    email = serializers.EmailField(required=False, allow_blank=True, default="")

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def create(self, validated_data):
        return User.objects.create_user(
            username=validated_data["username"],
            password=validated_data["password"],
            email=validated_data.get("email", ""),
        )
