import threading
from datetime import date, time

from django.contrib.auth.models import User
from django.db import connection
from django.test import TransactionTestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from api.models import Booking, BookingSeat, Screen, Seat, Show, Theatre


class BookingConcurrencyTest(TransactionTestCase):
    def setUp(self):
        self.theatre = Theatre.objects.create(name="Test Theatre", city="Mumbai")
        self.screen = Screen.objects.create(
            theatre=self.theatre, name="Screen 1", rows=2, seats_per_row=2
        )
        self.seat_1 = Seat.objects.create(screen=self.screen, row="A", number=1)
        self.seat_2 = Seat.objects.create(screen=self.screen, row="A", number=2)
        self.show = Show.objects.create(
            screen=self.screen,
            title="Test Show",
            genre="Drama",
            date=date(2026, 12, 1),
            time=time(19, 0),
            price=500,
        )

        self.user_a = User.objects.create_user(username="user_a", password="pass123")
        self.user_b = User.objects.create_user(username="user_b", password="pass123")
        self.token_a = Token.objects.create(user=self.user_a)
        self.token_b = Token.objects.create(user=self.user_b)

        self.results = {}
        self.errors = {}

    def _book_seats(self, key, token, seat_ids, barrier=None):
        try:
            if barrier is not None:
                barrier.wait(timeout=5)
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
            response = client.post(
                "/api/bookings/",
                {"show": self.show.id, "seats": seat_ids},
                format="json",
            )
            self.results[key] = response.status_code
        except Exception as exc:
            self.errors[key] = exc
        finally:
            connection.close()

    def test_two_concurrent_requests_only_one_succeeds(self):
        barrier = threading.Barrier(2)
        thread_a = threading.Thread(
            target=self._book_seats,
            args=("a", self.token_a, [self.seat_1.id], barrier),
        )
        thread_b = threading.Thread(
            target=self._book_seats,
            args=("b", self.token_b, [self.seat_1.id], barrier),
        )

        thread_a.start()
        thread_b.start()
        thread_a.join(timeout=10)
        thread_b.join(timeout=10)

        self.assertEqual(self.errors, {})
        statuses = sorted(self.results.values())
        self.assertEqual(
            statuses,
            [201, 409],
            f"Expected one 201 and one 409, got {self.results}",
        )

        self.assertEqual(Booking.objects.filter(show=self.show).count(), 1)
        self.assertEqual(
            BookingSeat.objects.filter(
                show=self.show, seat=self.seat_1, is_active=True
            ).count(),
            1,
        )

        client = APIClient()
        seats_res = client.get(f"/api/seats/?show_id={self.show.id}")
        self.assertEqual(seats_res.status_code, 200)
        by_id = {s["id"]: s for s in seats_res.data}
        self.assertEqual(by_id[self.seat_1.id]["status"], "taken")
        self.assertEqual(by_id[self.seat_2.id]["status"], "available")

    def test_different_seats_both_succeed_concurrently(self):
        barrier = threading.Barrier(2)
        thread_a = threading.Thread(
            target=self._book_seats,
            args=("a", self.token_a, [self.seat_1.id], barrier),
        )
        thread_b = threading.Thread(
            target=self._book_seats,
            args=("b", self.token_b, [self.seat_2.id], barrier),
        )

        thread_a.start()
        thread_b.start()
        thread_a.join(timeout=10)
        thread_b.join(timeout=10)

        self.assertEqual(self.errors, {})
        self.assertEqual(sorted(self.results.values()), [201, 201])
        self.assertEqual(Booking.objects.filter(show=self.show).count(), 2)
        self.assertEqual(
            BookingSeat.objects.filter(show=self.show, is_active=True).count(), 2
        )

    def test_overlapping_seat_lists_in_opposite_order_do_not_deadlock(self):
        barrier = threading.Barrier(2)
        thread_a = threading.Thread(
            target=self._book_seats,
            args=("a", self.token_a, [self.seat_1.id, self.seat_2.id], barrier),
        )
        thread_b = threading.Thread(
            target=self._book_seats,
            args=("b", self.token_b, [self.seat_2.id, self.seat_1.id], barrier),
        )

        thread_a.start()
        thread_b.start()
        thread_a.join(timeout=10)
        thread_b.join(timeout=10)

        self.assertFalse(thread_a.is_alive())
        self.assertFalse(thread_b.is_alive())
        self.assertEqual(self.errors, {})
        self.assertEqual(
            sorted(self.results.values()),
            [201, 409],
            f"Expected one 201 and one 409 without deadlock, got {self.results}",
        )
        self.assertEqual(Booking.objects.filter(show=self.show).count(), 1)
