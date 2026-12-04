from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException

from .models import Booking, BookingSeat, Seat, Show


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


def confirm_booking(booking):
    """Transition a non-expired PENDING booking to CONFIRMED."""
    booking_id = booking.id if isinstance(booking, Booking) else booking
    now = timezone.now()
    with transaction.atomic():
        locked_booking = (
            Booking.objects.select_for_update().filter(id=booking_id).first()
        )
        if locked_booking is None:
            raise NotFoundError("Booking not found.")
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


def cancel_booking(booking, user):
    """Cancel a PENDING or CONFIRMED booking owned by user and deactivate its BookingSeats."""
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
        return locked_booking

