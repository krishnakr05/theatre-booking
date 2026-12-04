from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException

from .models import Booking, BookingSeat, Payment, PaymentEvent, Seat, Show


VALID_PAYMENT_EVENT_TYPES = {
    "payment.succeeded",
    "payment.failed",
    "payment.cancelled",
}


class ServiceError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Invalid booking request."


class NotFoundError(ServiceError):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "Resource not found."


class SeatConflictError(ServiceError):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "One or more seats are already unavailable."


class InvalidBookingTransitionError(ServiceError):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Invalid booking state transition."


class PermissionDeniedError(ServiceError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "You do not have permission to perform this action."


def expire_stale_bookings(show_id=None):
    """Mark stale PENDING bookings as EXPIRED and deactivate their BookingSeat rows."""
    now = timezone.now()
    with transaction.atomic():
        stale_qs = (
            Booking.objects.select_for_update()
            .filter(status=Booking.Status.PENDING, expires_at__lt=now)
            .order_by("id")
        )
        if show_id is not None:
            stale_qs = stale_qs.filter(show_id=show_id)

        stale_ids = list(stale_qs.values_list("id", flat=True))
        if not stale_ids:
            return 0

        Booking.objects.filter(id__in=stale_ids).update(
            status=Booking.Status.EXPIRED,
            updated_at=now,
        )
        BookingSeat.objects.filter(booking_id__in=stale_ids, is_active=True).update(
            is_active=False
        )
        return len(stale_ids)


def get_unavailable_seat_ids(show):
    """Return IDs of seats with an active BookingSeat for a CONFIRMED or non-expired PENDING booking."""
    now = timezone.now()
    show_id = show.id if isinstance(show, Show) else show
    return set(
        BookingSeat.objects.filter(show_id=show_id, is_active=True)
        .filter(
            Q(booking__status=Booking.Status.CONFIRMED)
            | Q(booking__status=Booking.Status.PENDING, booking__expires_at__gte=now)
        )
        .values_list("seat_id", flat=True)
    )


def create_reservation(user, show_id, seat_ids):
    """Create a PENDING booking and active BookingSeat rows under row locks."""
    if not seat_ids or not isinstance(seat_ids, (list, tuple, set)):
        raise ServiceError("At least one seat must be selected.")

    unique_seat_ids = sorted(set(seat_ids))
    if not unique_seat_ids:
        raise ServiceError("At least one seat must be selected.")

    try:
        with transaction.atomic():
            try:
                show = Show.objects.select_related("screen").get(id=show_id)
            except Show.DoesNotExist:
                raise ServiceError("Show not found.")

            expire_stale_bookings(show_id=show.id)

            seats = list(
                Seat.objects.select_for_update()
                .filter(id__in=unique_seat_ids, screen=show.screen)
                .order_by("id")
            )
            if len(seats) != len(unique_seat_ids):
                raise ServiceError("One or more seats not found for this show.")

            unavailable_ids = get_unavailable_seat_ids(show)
            conflicting_ids = [seat.id for seat in seats if seat.id in unavailable_ids]
            if conflicting_ids:
                raise SeatConflictError(f"Seats already taken: {conflicting_ids}")

            now = timezone.now()
            reservation_minutes = getattr(settings, "RESERVATION_MINUTES", 5)
            expires_at = now + timedelta(minutes=reservation_minutes)
            total_price = show.price * len(seats)

            booking = Booking.objects.create(
                show=show,
                user=user,
                status=Booking.Status.PENDING,
                expires_at=expires_at,
                total_price=total_price,
            )
            BookingSeat.objects.bulk_create(
                [
                    BookingSeat(booking=booking, show=show, seat=seat, is_active=True)
                    for seat in seats
                ]
            )
            return booking
    except IntegrityError:
        raise SeatConflictError("One or more seats are already unavailable.")


def _confirm_locked_booking(locked_booking):
    """Transition an already-locked non-expired PENDING booking to CONFIRMED."""
    now = timezone.now()
    if (
        locked_booking.status == Booking.Status.PENDING
        and locked_booking.expires_at is not None
        and locked_booking.expires_at < now
    ):
        raise InvalidBookingTransitionError(
            "Booking has expired and cannot be confirmed."
        )
    if locked_booking.status != Booking.Status.PENDING:
        raise InvalidBookingTransitionError(
            f"Cannot confirm booking in '{locked_booking.status}' status."
        )
    locked_booking.status = Booking.Status.CONFIRMED
    locked_booking.save(update_fields=["status", "updated_at"])
    return locked_booking


def confirm_booking(booking):
    """Transition a non-expired PENDING booking to CONFIRMED."""
    booking_id = booking.id if isinstance(booking, Booking) else booking
    with transaction.atomic():
        locked_booking = (
            Booking.objects.select_for_update().filter(id=booking_id).first()
        )
        if locked_booking is None:
            raise NotFoundError("Booking not found.")
        return _confirm_locked_booking(locked_booking)


def cancel_booking(booking, user):
    """Cancel a PENDING or CONFIRMED booking owned by user, deactivate BookingSeats, and refund payment."""
    booking_id = booking.id if isinstance(booking, Booking) else booking
    with transaction.atomic():
        locked_booking = (
            Booking.objects.select_for_update().filter(id=booking_id).first()
        )
        if locked_booking is None:
            raise NotFoundError("Booking not found.")
        if locked_booking.user_id != user.id:
            raise PermissionDeniedError(
                "You do not have permission to cancel this booking."
            )
        if locked_booking.status not in (
            Booking.Status.PENDING,
            Booking.Status.CONFIRMED,
        ):
            raise InvalidBookingTransitionError(
                f"Cannot cancel booking in '{locked_booking.status}' status."
            )
        locked_booking.status = Booking.Status.CANCELLED
        locked_booking.save(update_fields=["status", "updated_at"])
        BookingSeat.objects.filter(booking=locked_booking, is_active=True).update(
            is_active=False
        )
        Payment.objects.select_for_update().filter(
            booking=locked_booking,
            status=Payment.Status.SUCCEEDED,
        ).update(status=Payment.Status.REFUNDED, updated_at=timezone.now())
        return locked_booking


def initiate_payment(user, booking_id):
    """Idempotently initiate a payment for a PENDING, unexpired booking owned by user."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().filter(id=booking_id).first()
        if booking is None:
            raise NotFoundError("Booking not found.")
        if booking.user_id != user.id:
            raise PermissionDeniedError(
                "You do not have permission to initiate payment for this booking."
            )

        now = timezone.now()
        if booking.status != Booking.Status.PENDING:
            raise InvalidBookingTransitionError(
                f"Cannot initiate payment for booking in '{booking.status}' status."
            )
        if booking.expires_at is not None and booking.expires_at < now:
            raise InvalidBookingTransitionError("Booking reservation has expired.")

        existing_payment = (
            Payment.objects.select_for_update()
            .filter(booking=booking, status=Payment.Status.INITIATED)
            .first()
        )
        if existing_payment is not None:
            return existing_payment

        return Payment.objects.create(
            booking=booking,
            user=user,
            amount=booking.total_price,
            status=Payment.Status.INITIATED,
        )


def process_payment_event(event_id, provider_reference, event_type):
    """Idempotently process a payment provider event under Booking -> Payment row locks."""
    if not event_id or not provider_reference or event_type not in VALID_PAYMENT_EVENT_TYPES:
        raise ServiceError("Invalid payment event payload.")

    with transaction.atomic():
        payment_ref = (
            Payment.objects.filter(provider_reference=provider_reference)
            .values("id", "booking_id")
            .first()
        )
        if payment_ref is None:
            raise NotFoundError("Payment not found.")

        booking = Booking.objects.select_for_update().get(id=payment_ref["booking_id"])
        payment = Payment.objects.select_for_update().get(id=payment_ref["id"])

        try:
            with transaction.atomic():
                PaymentEvent.objects.create(
                    event_id=event_id,
                    payment=payment,
                    event_type=event_type,
                )
        except IntegrityError:
            return {
                "payment_status": payment.status,
                "booking_status": booking.status,
                "duplicate": True,
            }

        if payment.status != Payment.Status.INITIATED:
            return {
                "payment_status": payment.status,
                "booking_status": booking.status,
                "duplicate": False,
            }

        now = timezone.now()
        if event_type == "payment.succeeded":
            if (
                booking.status == Booking.Status.PENDING
                and (booking.expires_at is None or booking.expires_at >= now)
            ):
                payment.status = Payment.Status.SUCCEEDED
                payment.save(update_fields=["status", "updated_at"])
                _confirm_locked_booking(booking)
            else:
                payment.status = Payment.Status.REFUNDED
                payment.save(update_fields=["status", "updated_at"])
        elif event_type == "payment.failed":
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=["status", "updated_at"])
        elif event_type == "payment.cancelled":
            payment.status = Payment.Status.CANCELLED
            payment.save(update_fields=["status", "updated_at"])

        return {
            "payment_status": payment.status,
            "booking_status": booking.status,
            "duplicate": False,
        }

