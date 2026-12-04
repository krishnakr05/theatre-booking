from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from api.models import Booking, BookingSeat, Screen, Seat, Show, Theatre
from api.services import InvalidBookingTransitionError, confirm_booking


class TheatreBookingAPITests(APITestCase):
    def setUp(self):
        self.theatre = Theatre.objects.create(name="Grand Palace", city="Mumbai")
        self.screen_1 = Screen.objects.create(
            theatre=self.theatre, name="Screen 1", rows=2, seats_per_row=3
        )
        self.screen_2 = Screen.objects.create(
            theatre=self.theatre, name="Screen 2", rows=1, seats_per_row=2
        )
        self.screen_1.generate_seats()
        self.screen_2.generate_seats()

        self.show = Show.objects.create(
            screen=self.screen_1,
            title="Hamlet",
            genre="Drama",
            date=date(2026, 6, 22),
            time=time(18, 30),
            price=Decimal("20.00"),
        )
        self.other_show = Show.objects.create(
            screen=self.screen_2,
            title="The Lion King",
            genre="Musical",
            date=date(2026, 6, 25),
            time=time(17, 0),
            price=Decimal("30.00"),
        )

        self.seats = list(Seat.objects.filter(screen=self.screen_1).order_by("id"))
        self.other_screen_seat = Seat.objects.filter(screen=self.screen_2).first()

        self.user_a = User.objects.create_user(username="alice", password="password123")
        self.user_b = User.objects.create_user(username="bob", password="password123")
        self.admin = User.objects.create_user(
            username="admin", password="password123", is_staff=True
        )

        self.token_a = Token.objects.create(user=self.user_a)
        self.token_b = Token.objects.create(user=self.user_b)
        self.token_admin = Token.objects.create(user=self.admin)

    def _auth_client(self, token):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        return client

    def test_two_users_same_seat_one_201_one_409(self):
        client_a = self._auth_client(self.token_a)
        client_b = self._auth_client(self.token_b)

        res_a = client_a.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_a.status_code, 201)
        self.assertEqual(res_a.data["status"], Booking.Status.PENDING)
        self.assertIsNotNone(res_a.data["expires_at"])
        self.assertEqual(Decimal(res_a.data["total_price"]), Decimal("20.00"))

        res_b = client_b.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_b.status_code, 409)

    def test_different_seats_both_succeed(self):
        client_a = self._auth_client(self.token_a)
        client_b = self._auth_client(self.token_b)

        res_a = client_a.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        res_b = client_b.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[1].id, self.seats[2].id]},
            format="json",
        )

        self.assertEqual(res_a.status_code, 201)
        self.assertEqual(res_b.status_code, 201)
        self.assertEqual(Decimal(res_b.data["total_price"]), Decimal("40.00"))

    def test_empty_and_invalid_seats_rejected_with_400(self):
        client_a = self._auth_client(self.token_a)
        invalid_payloads = [
            {"show": self.show.id, "seats": []},
            {"show": self.show.id},
            {"seats": [self.seats[0].id]},
            {"show": self.show.id, "seats": [self.seats[0].id, self.seats[0].id]},
            {"show": "abc", "seats": [self.seats[0].id]},
            {"show": True, "seats": [self.seats[0].id]},
            {"show": self.show.id, "seats": ["abc"]},
            {"show": self.show.id, "seats": [True]},
            {"show": self.show.id, "seats": "not-a-list"},
            {"show": 999999, "seats": [self.seats[0].id]},
            {"show": self.show.id, "seats": [self.other_screen_seat.id]},
        ]
        for payload in invalid_payloads:
            res = client_a.post("/api/bookings/", payload, format="json")
            self.assertEqual(
                res.status_code,
                400,
                f"Expected 400 for payload {payload}, got {res.status_code} ({res.data})",
            )

    def test_expired_reservation_frees_seat(self):
        client_a = self._auth_client(self.token_a)
        client_b = self._auth_client(self.token_b)

        res_a = client_a.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_a.status_code, 201)
        booking_id = res_a.data["id"]

        Booking.objects.filter(id=booking_id).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        seats_res = self.client.get(f"/api/seats/?show_id={self.show.id}")
        self.assertEqual(seats_res.status_code, 200)
        seat_0_data = next(s for s in seats_res.data if s["id"] == self.seats[0].id)
        self.assertEqual(seat_0_data["status"], "available")

        res_b = client_b.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_b.status_code, 201)

        booking_a = Booking.objects.get(id=booking_id)
        self.assertEqual(booking_a.status, Booking.Status.EXPIRED)
        self.assertFalse(
            BookingSeat.objects.filter(booking=booking_a, is_active=True).exists()
        )

    def test_cancel_frees_seat(self):
        client_a = self._auth_client(self.token_a)
        client_b = self._auth_client(self.token_b)

        res_a = client_a.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_a.status_code, 201)
        booking_id = res_a.data["id"]

        cancel_res = client_a.post(f"/api/bookings/{booking_id}/cancel/")
        self.assertEqual(cancel_res.status_code, 200)
        self.assertEqual(cancel_res.data["status"], Booking.Status.CANCELLED)
        self.assertFalse(
            BookingSeat.objects.filter(booking_id=booking_id, is_active=True).exists()
        )

        seats_res = self.client.get(f"/api/seats/?show_id={self.show.id}")
        seat_0_data = next(s for s in seats_res.data if s["id"] == self.seats[0].id)
        self.assertEqual(seat_0_data["status"], "available")

        res_b = client_b.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_b.status_code, 201)

    def test_another_user_cannot_cancel_or_view_my_booking(self):
        client_a = self._auth_client(self.token_a)
        client_b = self._auth_client(self.token_b)

        res_a = client_a.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_a.status_code, 201)
        booking_id = res_a.data["id"]

        list_b = client_b.get("/api/bookings/")
        self.assertEqual(list_b.status_code, 200)
        self.assertEqual(list_b.data, [])

        detail_b = client_b.get(f"/api/bookings/{booking_id}/")
        self.assertEqual(detail_b.status_code, 404)

        cancel_b = client_b.post(f"/api/bookings/{booking_id}/cancel/")
        self.assertEqual(cancel_b.status_code, 403)

    def test_booking_update_and_delete_disabled(self):
        client_a = self._auth_client(self.token_a)
        res_a = client_a.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        booking_id = res_a.data["id"]

        self.assertEqual(
            client_a.put(f"/api/bookings/{booking_id}/", {}, format="json").status_code,
            405,
        )
        self.assertEqual(
            client_a.patch(f"/api/bookings/{booking_id}/", {}, format="json").status_code,
            405,
        )
        self.assertEqual(
            client_a.delete(f"/api/bookings/{booking_id}/").status_code,
            405,
        )

    def test_confirm_booking_and_invalid_transitions(self):
        client_a = self._auth_client(self.token_a)
        res_a = client_a.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        booking = Booking.objects.get(id=res_a.data["id"])

        confirmed = confirm_booking(booking)
        self.assertEqual(confirmed.status, Booking.Status.CONFIRMED)

        with self.assertRaises(InvalidBookingTransitionError):
            confirm_booking(confirmed)

        cancel_res = client_a.post(f"/api/bookings/{booking.id}/cancel/")
        self.assertEqual(cancel_res.status_code, 200)

        cancel_again = client_a.post(f"/api/bookings/{booking.id}/cancel/")
        self.assertEqual(cancel_again.status_code, 409)

        with self.assertRaises(InvalidBookingTransitionError):
            confirm_booking(booking)

    def test_seats_endpoint_shape_read_only_and_show_id_validation(self):
        res = self.client.get(f"/api/seats/?show_id={self.show.id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 6)
        self.assertEqual(
            set(res.data[0].keys()),
            {"id", "row", "number", "status", "show"},
        )
        self.assertEqual(res.data[0]["status"], "available")
        self.assertEqual(res.data[0]["show"], self.show.id)

        self.assertEqual(self.client.get("/api/seats/?show_id=abc").status_code, 400)
        self.assertEqual(self.client.get("/api/seats/?show_id=").status_code, 400)

        client_admin = self._auth_client(self.token_admin)
        self.assertEqual(
            client_admin.post(
                "/api/seats/",
                {"screen": self.screen_1.id, "row": "Z", "number": 1},
                format="json",
            ).status_code,
            405,
        )

    def test_shows_permissions_and_serializer_fields(self):
        res = self.client.get("/api/shows/")
        self.assertEqual(res.status_code, 200)
        first = res.data[0]
        self.assertIn("screen_name", first)
        self.assertIn("theatre_name", first)

        payload = {
            "screen": self.screen_1.id,
            "title": "New Show",
            "genre": "Sci-Fi",
            "date": "2026-07-01",
            "time": "21:00:00",
            "price": "22.00",
        }
        self.assertEqual(
            self.client.post("/api/shows/", payload, format="json").status_code, 401
        )
        client_a = self._auth_client(self.token_a)
        self.assertEqual(
            client_a.post("/api/shows/", payload, format="json").status_code, 403
        )
        client_admin = self._auth_client(self.token_admin)
        self.assertEqual(
            client_admin.post("/api/shows/", payload, format="json").status_code, 201
        )

    def test_register_and_login_return_token_user_id_username(self):
        reg_res = self.client.post(
            "/api/register/",
            {"username": "newuser", "password": "secret"},
            format="json",
        )
        self.assertEqual(reg_res.status_code, 201)
        self.assertEqual(set(reg_res.data.keys()), {"token", "user_id", "username"})
        self.assertEqual(reg_res.data["username"], "newuser")

        dup_res = self.client.post(
            "/api/register/",
            {"username": "newuser", "password": "secret"},
            format="json",
        )
        self.assertEqual(dup_res.status_code, 400)

        login_res = self.client.post(
            "/api/login/",
            {"username": "newuser", "password": "secret"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(set(login_res.data.keys()), {"token", "user_id", "username"})

    def test_screen_generate_seats_idempotent(self):
        screen = Screen.objects.create(
            theatre=self.theatre, name="Screen 3", rows=2, seats_per_row=4
        )
        self.assertEqual(screen.generate_seats(), 8)
        self.assertEqual(screen.generate_seats(), 0)
        self.assertEqual(Seat.objects.filter(screen=screen).count(), 8)
