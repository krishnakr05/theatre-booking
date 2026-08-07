import threading
from django.test import TransactionTestCase
from django.contrib.auth.models import User
from django.db import connection
from rest_framework.authtoken.models import Token
from api.models import Show, Seat, Booking


class BookingConcurrencyTest(TransactionTestCase):
    def setUp(self):
        self.show = Show.objects.create(
            title="Test Show", genre="Drama", date="2026-12-01", time="19:00", price=500
        )
        self.seat = Seat.objects.create(row="A", number=1, status="available", show=self.show)

        self.user_a = User.objects.create_user(username="user_a", password="pass123")
        self.user_b = User.objects.create_user(username="user_b", password="pass123")
        self.token_a = Token.objects.create(user=self.user_a)
        self.token_b = Token.objects.create(user=self.user_b)

        self.results = {}

    def _book_seat(self, key, token):
        from rest_framework.test import APIClient
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = client.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seat.id]},
            format="json",
        )
        self.results[key] = response.status_code
        connection.close()  # each thread needs to release its own DB connection

    def test_two_concurrent_requests_only_one_succeeds(self):
        thread_a = threading.Thread(target=self._book_seat, args=("a", self.token_a))
        thread_b = threading.Thread(target=self._book_seat, args=("b", self.token_b))

        thread_a.start()
        thread_b.start()
        thread_a.join()
        thread_b.join()

        statuses = sorted(self.results.values())
        self.assertEqual(statuses, [201, 409], f"Expected one 201 and one 409, got {self.results}")

        self.seat.refresh_from_db()
        self.assertEqual(self.seat.status, "taken")

        self.assertEqual(Booking.objects.filter(seats=self.seat).count(), 1)