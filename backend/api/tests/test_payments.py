import hashlib
import hmac
import json
import threading
from datetime import date, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import get_resolver
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from api.models import Booking, Payment, PaymentEvent, Screen, Seat, Show, Theatre


def sign_payload(body_bytes, secret=None):
    key = (secret or settings.PAYMENT_WEBHOOK_SECRET).encode("utf-8")
    return hmac.new(key, body_bytes, hashlib.sha256).hexdigest()


class PaymentFlowTests(APITestCase):
    def setUp(self):
        self.theatre = Theatre.objects.create(name="Grand Palace", city="Mumbai")
        self.screen = Screen.objects.create(
            theatre=self.theatre, name="Screen 1", rows=2, seats_per_row=2
        )
        self.screen.generate_seats()
        self.seats = list(Seat.objects.filter(screen=self.screen).order_by("id"))
        self.show = Show.objects.create(
            screen=self.screen,
            title="Hamlet",
            genre="Drama",
            date=date(2026, 6, 22),
            time=time(18, 30),
            price=Decimal("25.00"),
        )

        self.user_a = User.objects.create_user(username="alice", password="password123")
        self.user_b = User.objects.create_user(username="bob", password="password123")
        self.token_a = Token.objects.create(user=self.user_a)
        self.token_b = Token.objects.create(user=self.user_b)

        self.client_a = self._auth_client(self.token_a)
        self.client_b = self._auth_client(self.token_b)

    def _auth_client(self, token):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        return client

    def _create_booking(self, client, seat_ids):
        res = client.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": seat_ids},
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        return res.data

    def _post_webhook(self, payload, signature=None, omit_signature=False):
        raw = json.dumps(payload).encode("utf-8")
        headers = {}
        if not omit_signature:
            headers["HTTP_X_SIGNATURE"] = (
                signature if signature is not None else sign_payload(raw)
            )
        return self.client.post(
            "/api/payments/webhook/",
            data=raw,
            content_type="application/json",
            **headers,
        )

    def test_initiate_payment_validation_ownership_server_amount_and_idempotency(self):
        booking_data = self._create_booking(
            self.client_a, [self.seats[0].id, self.seats[1].id]
        )
        booking_id = booking_data["id"]
        self.assertIsNone(booking_data["payment_status"])

        # Unauthenticated rejected
        unauth = self.client.post(
            "/api/payments/initiate/", {"booking_id": booking_id}, format="json"
        )
        self.assertEqual(unauth.status_code, 401)

        # Non-owner rejected
        other = self.client_b.post(
            "/api/payments/initiate/", {"booking_id": booking_id}, format="json"
        )
        self.assertEqual(other.status_code, 403)

        # Missing booking -> 404
        missing = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": 999999}, format="json"
        )
        self.assertEqual(missing.status_code, 404)

        # Client-supplied amount is ignored; server uses booking.total_price (50.00)
        res1 = self.client_a.post(
            "/api/payments/initiate/",
            {"booking_id": booking_id, "amount": "1.00"},
            format="json",
        )
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(Decimal(res1.data["amount"]), Decimal("50.00"))
        self.assertEqual(res1.data["status"], Payment.Status.INITIATED)
        self.assertTrue(res1.data["provider_reference"].startswith("pay_"))
        self.assertIsNotNone(res1.data["expires_at"])

        # Idempotent second call returns the same Payment
        res2 = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_id}, format="json"
        )
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.data["payment_id"], res1.data["payment_id"])
        self.assertEqual(res2.data["provider_reference"], res1.data["provider_reference"])
        self.assertEqual(Payment.objects.filter(booking_id=booking_id).count(), 1)

    def test_initiate_payment_rejects_expired_and_non_pending_bookings(self):
        b1 = self._create_booking(self.client_a, [self.seats[0].id])
        Booking.objects.filter(id=b1["id"]).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        expired_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": b1["id"]}, format="json"
        )
        self.assertEqual(expired_res.status_code, 409)

        b2 = self._create_booking(self.client_a, [self.seats[1].id])
        self.client_a.post(f"/api/bookings/{b2['id']}/cancel/")
        cancelled_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": b2["id"]}, format="json"
        )
        self.assertEqual(cancelled_res.status_code, 409)

    def test_success_event_confirms_booking_and_payment(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        provider_ref = init_res.data["provider_reference"]

        wh_res = self._post_webhook(
            {
                "event_id": "evt_success_1",
                "provider_reference": provider_ref,
                "type": "payment.succeeded",
            }
        )
        self.assertEqual(wh_res.status_code, 200)
        self.assertEqual(wh_res.data["payment_status"], Payment.Status.SUCCEEDED)
        self.assertEqual(wh_res.data["booking_status"], Booking.Status.CONFIRMED)
        self.assertFalse(wh_res.data["duplicate"])

        detail = self.client_a.get(f"/api/bookings/{booking_data['id']}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["status"], Booking.Status.CONFIRMED)
        self.assertEqual(detail.data["payment_status"], Payment.Status.SUCCEEDED)

    def test_failure_event_leaves_booking_pending_and_allows_reinitiate(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init1 = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )

        fail_res = self._post_webhook(
            {
                "event_id": "evt_fail_1",
                "provider_reference": init1.data["provider_reference"],
                "type": "payment.failed",
            }
        )
        self.assertEqual(fail_res.status_code, 200)
        self.assertEqual(fail_res.data["payment_status"], Payment.Status.FAILED)
        self.assertEqual(fail_res.data["booking_status"], Booking.Status.PENDING)

        # User can initiate a fresh payment for the still-PENDING booking
        init2 = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        self.assertEqual(init2.status_code, 200)
        self.assertNotEqual(init2.data["payment_id"], init1.data["payment_id"])
        self.assertEqual(Payment.objects.filter(booking_id=booking_data["id"]).count(), 2)

        detail = self.client_a.get(f"/api/bookings/{booking_data['id']}/")
        self.assertEqual(detail.data["payment_status"], Payment.Status.INITIATED)

    def test_duplicate_webhook_same_event_id_is_noop(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        payload = {
            "event_id": "evt_dup_1",
            "provider_reference": init_res.data["provider_reference"],
            "type": "payment.succeeded",
        }

        res1 = self._post_webhook(payload)
        res2 = self._post_webhook(payload)

        self.assertEqual(res1.status_code, 200)
        self.assertFalse(res1.data["duplicate"])
        self.assertEqual(res2.status_code, 200)
        self.assertTrue(res2.data["duplicate"])
        self.assertEqual(res2.data["payment_status"], Payment.Status.SUCCEEDED)
        self.assertEqual(res2.data["booking_status"], Booking.Status.CONFIRMED)
        self.assertEqual(PaymentEvent.objects.filter(event_id="evt_dup_1").count(), 1)

        # Different event_id after payment already final also performs no state change
        res3 = self._post_webhook(
            {
                "event_id": "evt_dup_different_id",
                "provider_reference": init_res.data["provider_reference"],
                "type": "payment.failed",
            }
        )
        self.assertEqual(res3.status_code, 200)
        self.assertEqual(res3.data["payment_status"], Payment.Status.SUCCEEDED)
        self.assertEqual(res3.data["booking_status"], Booking.Status.CONFIRMED)

    def test_success_event_after_expiry_refunds_payment_and_frees_seat(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )

        Booking.objects.filter(id=booking_data["id"]).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        wh_res = self._post_webhook(
            {
                "event_id": "evt_late_after_expiry",
                "provider_reference": init_res.data["provider_reference"],
                "type": "payment.succeeded",
            }
        )
        self.assertEqual(wh_res.status_code, 200)
        self.assertEqual(wh_res.data["payment_status"], Payment.Status.REFUNDED)
        self.assertNotEqual(wh_res.data["booking_status"], Booking.Status.CONFIRMED)

        # Another user can book the seat
        res_b = self.client_b.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seats[0].id]},
            format="json",
        )
        self.assertEqual(res_b.status_code, 201)

    def test_success_event_after_cancellation_refunds_payment(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        cancel_res = self.client_a.post(f"/api/bookings/{booking_data['id']}/cancel/")
        self.assertEqual(cancel_res.status_code, 200)

        wh_res = self._post_webhook(
            {
                "event_id": "evt_late_after_cancel",
                "provider_reference": init_res.data["provider_reference"],
                "type": "payment.succeeded",
            }
        )
        self.assertEqual(wh_res.status_code, 200)
        self.assertEqual(wh_res.data["payment_status"], Payment.Status.REFUNDED)
        self.assertEqual(wh_res.data["booking_status"], Booking.Status.CANCELLED)

    def test_invalid_or_missing_signature_returns_401_and_changes_nothing(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        payload = {
            "event_id": "evt_bad_sig",
            "provider_reference": init_res.data["provider_reference"],
            "type": "payment.succeeded",
        }

        res_missing = self._post_webhook(payload, omit_signature=True)
        res_invalid = self._post_webhook(payload, signature="deadbeef")

        self.assertEqual(res_missing.status_code, 401)
        self.assertEqual(res_invalid.status_code, 401)
        self.assertEqual(PaymentEvent.objects.count(), 0)
        self.assertEqual(
            Payment.objects.get(id=init_res.data["payment_id"]).status,
            Payment.Status.INITIATED,
        )
        self.assertEqual(
            Booking.objects.get(id=booking_data["id"]).status,
            Booking.Status.PENDING,
        )

    def test_webhook_malformed_body_with_valid_signature_returns_400(self):
        raw = b"{not-valid-json"
        res = self.client.post(
            "/api/payments/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_SIGNATURE=sign_payload(raw),
        )
        self.assertEqual(res.status_code, 400)

        bad_fields = self._post_webhook({"event_id": "e1", "type": "unknown.type"})
        self.assertEqual(bad_fields.status_code, 400)

    def test_webhook_works_without_auth_token_even_with_no_auth_header(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        anon_client = APIClient()
        raw = json.dumps(
            {
                "event_id": "evt_anon_ok",
                "provider_reference": init_res.data["provider_reference"],
                "type": "payment.succeeded",
            }
        ).encode("utf-8")
        res = anon_client.post(
            "/api/payments/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_SIGNATURE=sign_payload(raw),
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["booking_status"], Booking.Status.CONFIRMED)

    @override_settings(PAYMENT_SIMULATOR_ENABLED=False)
    def test_simulate_returns_404_when_disabled(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        res = self.client_a.post(
            "/api/payments/simulate/",
            {"payment_id": init_res.data["payment_id"], "outcome": "success"},
            format="json",
        )
        self.assertEqual(res.status_code, 404)

    @override_settings(PAYMENT_SIMULATOR_ENABLED=True)
    def test_simulate_requires_auth_and_ownership_and_updates_booking(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        payment_id = init_res.data["payment_id"]

        # Unauthenticated -> 401
        unauth = self.client.post(
            "/api/payments/simulate/",
            {"payment_id": payment_id, "outcome": "success"},
            format="json",
        )
        self.assertEqual(unauth.status_code, 401)

        # Non-owner -> 403
        non_owner = self.client_b.post(
            "/api/payments/simulate/",
            {"payment_id": payment_id, "outcome": "success"},
            format="json",
        )
        self.assertEqual(non_owner.status_code, 403)

        # Owner -> 200 with result + updated booking
        ok_res = self.client_a.post(
            "/api/payments/simulate/",
            {"payment_id": payment_id, "outcome": "success"},
            format="json",
        )
        self.assertEqual(ok_res.status_code, 200)
        self.assertEqual(ok_res.data["payment_status"], Payment.Status.SUCCEEDED)
        self.assertEqual(ok_res.data["booking_status"], Booking.Status.CONFIRMED)
        self.assertEqual(ok_res.data["booking"]["status"], Booking.Status.CONFIRMED)
        self.assertEqual(
            ok_res.data["booking"]["payment_status"], Payment.Status.SUCCEEDED
        )

    def test_cancelling_confirmed_booking_refunds_payment(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        init_res = self.client_a.post(
            "/api/payments/initiate/", {"booking_id": booking_data["id"]}, format="json"
        )
        self._post_webhook(
            {
                "event_id": "evt_confirm_then_cancel",
                "provider_reference": init_res.data["provider_reference"],
                "type": "payment.succeeded",
            }
        )

        cancel_res = self.client_a.post(f"/api/bookings/{booking_data['id']}/cancel/")
        self.assertEqual(cancel_res.status_code, 200)
        self.assertEqual(cancel_res.data["status"], Booking.Status.CANCELLED)
        self.assertEqual(cancel_res.data["payment_status"], Payment.Status.REFUNDED)
        self.assertEqual(
            Payment.objects.get(id=init_res.data["payment_id"]).status,
            Payment.Status.REFUNDED,
        )

    def test_confirm_service_not_exposed_via_any_url(self):
        booking_data = self._create_booking(self.client_a, [self.seats[0].id])
        res = self.client_a.post(f"/api/bookings/{booking_data['id']}/confirm/")
        self.assertEqual(res.status_code, 404)

        def collect_patterns(patterns):
            names = []
            for p in patterns:
                if hasattr(p, "url_patterns"):
                    names.extend(collect_patterns(p.url_patterns))
                else:
                    names.append((str(p.pattern), p.name or ""))
            return names

        all_routes = collect_patterns(get_resolver().url_patterns)
        for pattern, name in all_routes:
            self.assertNotIn("confirm", pattern.lower())
            self.assertNotIn("confirm", name.lower())


class PaymentWebhookConcurrencyTest(TransactionTestCase):
    def setUp(self):
        self.theatre = Theatre.objects.create(name="Concurrent Theatre", city="Mumbai")
        self.screen = Screen.objects.create(
            theatre=self.theatre, name="Screen 1", rows=1, seats_per_row=2
        )
        self.seat = Seat.objects.create(screen=self.screen, row="A", number=1)
        self.show = Show.objects.create(
            screen=self.screen,
            title="Concurrent Show",
            genre="Drama",
            date=date(2026, 12, 1),
            time=time(19, 0),
            price=Decimal("100.00"),
        )
        self.user = User.objects.create_user(username="payer", password="pass123")
        self.token = Token.objects.create(user=self.user)

        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {self.token.key}")
        booking_res = client.post(
            "/api/bookings/",
            {"show": self.show.id, "seats": [self.seat.id]},
            format="json",
        )
        self.booking_id = booking_res.data["id"]

        init_res = client.post(
            "/api/payments/initiate/",
            {"booking_id": self.booking_id},
            format="json",
        )
        self.payment_id = init_res.data["payment_id"]
        self.provider_reference = init_res.data["provider_reference"]

        self.responses = {}
        self.errors = {}

    def _send_webhook(self, key, event_id, barrier):
        try:
            raw = json.dumps(
                {
                    "event_id": event_id,
                    "provider_reference": self.provider_reference,
                    "type": "payment.succeeded",
                }
            ).encode("utf-8")
            sig = sign_payload(raw)
            barrier.wait(timeout=5)
            client = APIClient()
            res = client.post(
                "/api/payments/webhook/",
                data=raw,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
            )
            self.responses[key] = (res.status_code, res.data)
        except Exception as exc:
            self.errors[key] = exc
        finally:
            connection.close()

    def test_concurrent_duplicate_webhook_same_event_id(self):
        barrier = threading.Barrier(2)
        t1 = threading.Thread(
            target=self._send_webhook, args=("t1", "evt_concurrent_1", barrier)
        )
        t2 = threading.Thread(
            target=self._send_webhook, args=("t2", "evt_concurrent_1", barrier)
        )

        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        self.assertEqual(self.errors, {})
        self.assertEqual(self.responses["t1"][0], 200)
        self.assertEqual(self.responses["t2"][0], 200)

        dup_flags = sorted(
            [self.responses["t1"][1]["duplicate"], self.responses["t2"][1]["duplicate"]]
        )
        self.assertEqual(dup_flags, [False, True])

        self.assertEqual(
            PaymentEvent.objects.filter(event_id="evt_concurrent_1").count(), 1
        )
        self.assertEqual(
            Payment.objects.get(id=self.payment_id).status, Payment.Status.SUCCEEDED
        )
        self.assertEqual(
            Booking.objects.get(id=self.booking_id).status, Booking.Status.CONFIRMED
        )

