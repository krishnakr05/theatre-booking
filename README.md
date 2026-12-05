# Theatre Booking

A full-stack theatre seat-reservation and booking application built with a Django 6 / Django REST Framework backend backed by PostgreSQL and a React 19 / Vite / Tailwind CSS frontend. Users browse shows across theatre screens, select available seats under a time-limited hold, complete a simulated payment flow, and manage their bookings.

## Features

- **Time-limited seat holds**: Reserving seats creates a `PENDING` booking with an expiration timestamp (`RESERVATION_MINUTES`, defaulting to 5 minutes) and locks rows in deterministic ID order to prevent double-booking and deadlocks.
- **Booking lifecycle**: Bookings transition through `PENDING`, `CONFIRMED`, `EXPIRED`, and `CANCELLED`, with invalid state transitions rejected at the service layer.
- **Simulated payment with signed, idempotent webhooks**: Payment initiation computes amounts server-side; payment outcomes flow through HMAC-SHA256–verified payloads and `PaymentEvent` savepoint-based de-duplication.
- **Database-enforced seat uniqueness**: Seat uniqueness per screen and active `(show, seat)` uniqueness per show are enforced with PostgreSQL constraints, including a partial unique index.
- **User-scoped bookings**: Token-authenticated users can list, retrieve, initiate payment for, and cancel only their own bookings.
- **Django Admin**: Registers `Theatre`, `Screen` (with a `generate_seats` admin action), `Seat`, `Show`, `Booking`, `BookingSeat`, `Payment`, and `PaymentEvent`.

---

## Tech Stack

### Backend (`backend/requirements.txt` & `backend/docker-compose.yml`)
- **Django** `6.0.7`
- **Django REST Framework** `3.17.1`
- **django-cors-headers** `4.9.0`
- **psycopg2-binary** `2.9.12`
- **python-dotenv** `1.2.2`
- **PostgreSQL** `16` (via Docker Compose)
- Supporting packages: `asgiref==3.12.1`, `sqlparse==0.5.5`, `tzdata==2026.3`

### Frontend (`frontend/package.json`)
- **React** `19.2.6` & **React DOM** `19.2.6`
- **Vite** `8.0.12`
- **Tailwind CSS** `4.3.0` (`@tailwindcss/vite` `4.3.0`)
- **ESLint** `10.3.0`

---

## Architecture

```text
React SPA (frontend/src)
        │  native fetch + Token auth (src/api.js)
        ▼
DRF Views & Serializers (backend/api/views.py, serializers.py)
        │  validated inputs
        ▼
Services Layer (backend/api/services.py)
        │  transactions, row locks, state transitions
        ▼
PostgreSQL 16 (backend/api/models.py)
```

- `backend/api/models.py`: Defines `Theatre`, `Screen` (with `generate_seats()`), `Seat`, `Show`, `Booking`, `BookingSeat`, `Payment`, `PaymentEvent`, and uniqueness constraints.
- `backend/api/services.py`: Implements atomic reservation creation, lazy expiry, seat availability lookup, booking confirmation/cancellation, payment initiation, and idempotent webhook event processing.
- `backend/api/views.py`: Exposes DRF viewsets and API views for auth, shows, seats, bookings, payment initiation, HMAC-verified webhooks, and the payment simulator.
- `backend/api/serializers.py`: Handles input validation (including strict integer checks and duplicate-seat rejection) and read/write API representations.

---

## Database Design

```mermaid
erDiagram
    User ||--o{ Booking : "places"
    User ||--o{ Payment : "initiates"
    Theatre ||--o{ Screen : "contains"
    Screen ||--o{ Seat : "has"
    Screen ||--o{ Show : "hosts"
    Show ||--o{ Booking : "receives"
    Show ||--o{ BookingSeat : "tracks"
    Seat ||--o{ BookingSeat : "assigned in"
    Booking ||--o{ BookingSeat : "holds"
    Booking ||--o{ Payment : "paid via"
    Payment ||--o{ PaymentEvent : "logs"

    User {
        int id PK
        string username
        boolean is_staff
    }
    Theatre {
        int id PK
        string name
        string city
    }
    Screen {
        int id PK
        int theatre_id FK
        string name
        int rows
        int seats_per_row
    }
    Seat {
        int id PK
        int screen_id FK
        string row
        int number
    }
    Show {
        int id PK
        int screen_id FK
        string title
        string genre
        date date
        time time
        decimal price
    }
    Booking {
        int id PK
        int show_id FK
        int user_id FK
        string status
        datetime expires_at
        decimal total_price
        datetime created_at
        datetime updated_at
    }
    BookingSeat {
        int id PK
        int booking_id FK
        int show_id FK
        int seat_id FK
        boolean is_active
    }
    Payment {
        int id PK
        int booking_id FK
        int user_id FK
        decimal amount
        string status
        string provider_reference UK
        datetime created_at
        datetime updated_at
    }
    PaymentEvent {
        int id PK
        string event_id UK
        int payment_id FK
        string event_type
        datetime processed_at
    }
```

### Key Constraints
- **Unique seat per screen** (`unique_seat_per_screen`): `UniqueConstraint` on `Seat(screen, row, number)` prevents duplicate seat coordinates within a screen.
- **Partial unique active seat per show** (`unique_active_booking_seat_per_show`): `UniqueConstraint` on `BookingSeat(show, seat)` with `condition=Q(is_active=True)` guarantees at most one active reservation/booking per seat per show while allowing cancelled or expired seats to be re-booked with historical `is_active=False` rows preserved.
- **One live payment per booking** (`unique_live_payment_per_booking`): Partial `UniqueConstraint` on `Payment(booking)` with `condition=Q(status__in=["INITIATED", "SUCCEEDED"])` ensures a booking cannot have multiple concurrent initiated or succeeded payments, while still permitting retries after `FAILED` or `CANCELLED`.
- **Unique webhook event ID** (`PaymentEvent.event_id`): `unique=True` prevents the same provider event ID from being processed more than once.

---

## Booking Lifecycle

### Booking States (`Booking.Status`)

```mermaid
stateDiagram-v2
    [*] --> PENDING : create_reservation()
    PENDING --> CONFIRMED : payment.succeeded (unexpired) / confirm_booking()
    PENDING --> EXPIRED : expire_stale_bookings() (expires_at < now)
    PENDING --> CANCELLED : cancel_booking()
    CONFIRMED --> CANCELLED : cancel_booking() (refunds SUCCEEDED payment)
```

### Payment States (`Payment.Status`)

```mermaid
stateDiagram-v2
    [*] --> INITIATED : initiate_payment()
    INITIATED --> SUCCEEDED : payment.succeeded (booking PENDING and unexpired)
    INITIATED --> REFUNDED : payment.succeeded (booking expired or not PENDING)
    INITIATED --> FAILED : payment.failed
    INITIATED --> CANCELLED : payment.cancelled
    SUCCEEDED --> REFUNDED : cancel_booking() on CONFIRMED booking
```

---

## Concurrency Design

- **Deterministic lock ordering**:
  - In `create_reservation`, `Seat` rows for the show's screen are locked with `select_for_update().filter(...).order_by("id")`. Always locking seats in ascending primary-key order prevents circular wait deadlocks when two requests ask for overlapping seats in opposite order (e.g., `[1, 2]` vs `[2, 1]`).
  - Across booking cancellation and payment processing (`initiate_payment`, `cancel_booking`, `process_payment_event`), rows are always locked **`Booking` first, then `Payment`**. When `process_payment_event` confirms a booking, it calls `_confirm_locked_booking(booking)` with the already-locked row rather than re-locking `Booking`.
- **Check-after-lock**: After acquiring `Seat` row locks inside `transaction.atomic()`, `create_reservation` calls `get_unavailable_seat_ids(show)` to verify none of the locked seats belong to a `CONFIRMED` or unexpired `PENDING` booking before inserting `Booking` and `BookingSeat` rows.
- **Partial unique index backstop**: Even if concurrent transactions race, PostgreSQL's `unique_active_booking_seat_per_show` partial unique index rejects a second active `(show, seat)` insert; `create_reservation` catches `IntegrityError` and raises a `409 Conflict`.
- **Lazy expiry inside the same transaction**: Before locking seats, `create_reservation` runs `expire_stale_bookings(show_id=show.id)` inside the transaction. It locks stale `PENDING` bookings (`expires_at < now`) ordered by `id`, sets `status=EXPIRED`, and deactivates their `BookingSeat` rows (`is_active=False`), freeing those seats for immediate re-booking. `BookingViewSet.get_queryset()` also runs `expire_stale_bookings()` on `list` and `retrieve`.
- **Savepoint-based webhook de-duplication**: Inside `process_payment_event`, inserting `PaymentEvent(event_id=...)` is wrapped in a nested `with transaction.atomic():` savepoint after locking `Booking` and `Payment`. A duplicate `event_id` triggers `IntegrityError`, rolls back only the savepoint, and returns `{"payment_status": ..., "booking_status": ..., "duplicate": True}` without modifying state or aborting the outer transaction. If a new `event_id` arrives for a payment whose status is no longer `INITIATED`, it returns the current state unchanged (`duplicate: False`).
- **Paid-after-expiry refund case**: If `payment.succeeded` arrives after the booking's `expires_at` has passed (or after the booking was cancelled / is no longer `PENDING`), `process_payment_event` marks the `Payment` as `REFUNDED` and leaves the `Booking` unconfirmed.

---

## Payment Flow

```mermaid
sequenceDiagram
    actor User
    participant React as React (CheckoutPage)
    participant API as DRF API (views.py)
    participant Svc as Services (services.py)
    participant DB as PostgreSQL

    User->>React: Click "Pay Now"
    React->>API: POST /api/payments/initiate/ {booking_id}
    API->>Svc: initiate_payment(user, booking_id)
    Svc->>DB: Lock Booking, create/reuse INITIATED Payment
    DB-->>API: Payment (provider_reference, server amount)
    API-->>React: 200 {payment_id, provider_reference, amount, status, expires_at}

    User->>React: Click "Pay successfully" (or failure / cancel)
    React->>API: POST /api/payments/simulate/ {payment_id, outcome}
    Note over API: Builds JSON event with fresh uuid event_id,<br/>computes & verifies HMAC-SHA256 signature
    API->>Svc: process_payment_event(event_id, provider_reference, type)
    Svc->>DB: Lock Booking then Payment; insert PaymentEvent (savepoint)
    Svc->>DB: Payment -> SUCCEEDED; Booking -> CONFIRMED
    DB-->>API: Updated booking & payment statuses
    API-->>React: 200 {payment_status, booking_status, duplicate, booking}
    React-->>User: Render BookingConfirmation
```

External payment gateways call `POST /api/payments/webhook/` directly with an `X-Signature` header (`HMAC-SHA256` hex digest of the raw request body using `PAYMENT_WEBHOOK_SECRET`). The `/api/payments/simulate/` endpoint mirrors that gateway event path for local testing and returns `404` unless `PAYMENT_SIMULATOR_ENABLED` is `True` (which defaults to `DEBUG`).

---

## API Reference

Authentication uses DRF `TokenAuthentication` (`Authorization: Token <key>`). Default permission class is `IsAuthenticatedOrReadOnly`.

| Method | URL | Auth / Permissions | Purpose | Key Responses |
|---|---|---|---|---|
| `GET` | `/admin/` | Django session (staff) | Django admin site | `200`, `302` |
| `POST` | `/api/register/` | `AllowAny` | Create user account and token | `201 {token, user_id, username}`, `400` |
| `POST` | `/api/login/` | `AllowAny` | Authenticate credentials and return token | `200 {token, user_id, username}`, `400` |
| `GET` | `/api/shows/` | Public read | List all shows with `screen_name` and `theatre_name` | `200` |
| `GET` | `/api/shows/{id}/` | Public read | Retrieve a single show | `200`, `404` |
| `POST` / `PUT` / `PATCH` / `DELETE` | `/api/shows/` & `/api/shows/{id}/` | Staff (`IsAdminOrReadOnly`) | Create, update, or delete shows | `201` / `200` / `204`, `401`, `403` |
| `GET` | `/api/seats/` | Public read (`ReadOnlyModelViewSet`) | List seats; with `?show_id=<int>` returns `{id, row, number, status, show}` (`available` or `taken`) | `200`, `400` (invalid `show_id`) |
| `GET` | `/api/seats/{id}/` | Public read (`ReadOnlyModelViewSet`) | Retrieve a single seat (supports `?show_id=<int>`) | `200`, `400`, `404` |
| `GET` | `/api/bookings/` | `IsAuthenticated` (owner-scoped) | List the requesting user's bookings (expires stale holds first) | `200`, `401` |
| `GET` | `/api/bookings/{id}/` | `IsAuthenticated` (owner-scoped) | Retrieve one of the requesting user's bookings | `200`, `401`, `404` |
| `POST` | `/api/bookings/` | `IsAuthenticated` | Hold seats for `{show, seats}` (`status: PENDING`, `expires_at`) | `201`, `400`, `401`, `409` |
| `POST` | `/api/bookings/{id}/cancel/` | `IsAuthenticated` (owner only) | Cancel `PENDING` or `CONFIRMED` booking, free seats, refund `SUCCEEDED` payment | `200`, `401`, `403`, `404`, `409` |
| `POST` | `/api/payments/initiate/` | `IsAuthenticated` (owner only) | Idempotently create or reuse an `INITIATED` payment using server `total_price` | `200`, `400`, `401`, `403`, `404`, `409` |
| `POST` | `/api/payments/webhook/` | None (`authentication_classes=[]`, `AllowAny`, `X-Signature` HMAC) | Verify raw-body signature and process `{event_id, provider_reference, type}` | `200` (incl. duplicates), `400`, `401`, `404` |
| `POST` | `/api/payments/simulate/` | `IsAuthenticated` (owner only, requires `PAYMENT_SIMULATOR_ENABLED`) | Simulate `success`, `failure`, or `cancel` for `{payment_id, outcome}` | `200`, `400`, `401`, `403`, `404` |

Note: `PUT`, `PATCH`, and `DELETE` on `/api/bookings/{id}/` are disabled (`405`), and `confirm_booking` is an internal service function not exposed via any URL.

---

## Setup

### Prerequisites
- Python 3.12+
- Node.js & npm
- Docker & Docker Compose (for PostgreSQL 16)

### 1. Start PostgreSQL
```bash
cd backend
docker compose up -d
```

### 2. Backend Setup (`http://127.0.0.1:8000`)
```bash
cd backend
python -m venv venv
```
Activate the virtual environment:
- **Windows (PowerShell)**: `.\venv\Scripts\Activate.ps1`
- **macOS / Linux**: `source venv/bin/activate`

Install dependencies, configure environment variables, migrate, seed, and start the server:
```bash
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed_data
python manage.py createsuperuser
python manage.py runserver
```

### 3. Frontend Setup (`http://localhost:5173`)
```bash
cd frontend
npm install
npm run dev
```
The backend allows CORS requests from `http://localhost:5173` and `http://127.0.0.1:5173`.

### Environment Variables

#### Backend (`backend/.env`, read in `backend/theatre/settings.py`)
| Variable | Default in `settings.py` | Description |
|---|---|---|
| `SECRET_KEY` | `'django-insecure-(hiti(#&6ajj^d&&hh@2b&%3ba6g6#vlp+b6hli-ym^wxf@&ka'` | Django cryptographic secret key |
| `DEBUG` | `False` | Enables debug mode (`'true'`, `'1'`, `'yes'` are truthy) |
| `ALLOWED_HOSTS` | `'localhost,127.0.0.1'` | Comma-separated list of allowed host headers |
| `DB_NAME` | `None` (required) | PostgreSQL database name (`theatre_db` in `docker-compose.yml`) |
| `DB_USER` | `None` (required) | PostgreSQL user (`theatre_user` in `docker-compose.yml`) |
| `DB_PASSWORD` | `None` (required) | PostgreSQL password (`theatre_pass` in `docker-compose.yml`) |
| `DB_HOST` | `None` (required) | PostgreSQL host (`localhost`) |
| `DB_PORT` | `None` (required) | PostgreSQL port (`5432`) |
| `RESERVATION_MINUTES` | `5` | Hold duration in minutes before a `PENDING` booking expires |
| `PAYMENT_WEBHOOK_SECRET` | `'dev-payment-webhook-secret'` | Shared secret for `X-Signature` HMAC-SHA256 verification |
| `PAYMENT_SIMULATOR_ENABLED` | Equals `DEBUG` if unset | Enables `/api/payments/simulate/` (`'true'`, `'1'`, `'yes'` are truthy) |

#### Frontend (`frontend/.env`, read in `frontend/src/api.js`)
| Variable | Default in `src/api.js` | Description |
|---|---|---|
| `VITE_API_URL` | `http://127.0.0.1:8000/api` | Base URL for backend API requests |

---

## Running Tests

Ensure PostgreSQL is running (`docker compose up -d` in `backend/`), then run the full test suite from `backend/`:

```bash
python manage.py test api -v 2
```

| Test Module | Test Count | Coverage |
|---|---|---|
| `api/tests/tests.py` | 12 | Booking creation/conflict/expiry/cancellation, owner-only access, disabled booking update/delete, input validation, `confirm_booking` transitions, seat availability & `show_id` validation, show permissions, register/login, `Screen.generate_seats()` idempotency |
| `api/tests/test_booking_concurrency.py` | 3 | `TransactionTestCase` threaded tests: two users racing for the same seat (`201` + `409`), concurrent different seats (`201` + `201`), overlapping seat lists in opposite order without deadlock |
| `api/tests/test_payments.py` | 15 | Payment initiation (ownership, server amount, idempotency, expiry/cancel rejection), `payment.succeeded`/`payment.failed` flows, duplicate webhook de-duplication, concurrent duplicate webhooks (`TransactionTestCase`), late success after expiry/cancel (`REFUNDED`), HMAC signature checks, simulator toggle & ownership, refund on `CONFIRMED` cancellation, unexposed `confirm_booking` |
| **Total** | **30** | All 30 tests pass against PostgreSQL (`test_theatre_db`) |

---

## Known Limitations & Future Work

- **No webhook timestamp replay window**: Webhook verification validates the HMAC-SHA256 signature and de-duplicates by `event_id`, but does not enforce a timestamp tolerance header.
- **Simulated payment gateway only**: There is no live integration with an external payment provider (Stripe, Razorpay, etc.).
- **Lazy expiry instead of a background worker**: Stale `PENDING` bookings are marked `EXPIRED` when seat reservations or booking lists are queried, rather than by a periodic Celery/cron task.
- **No automated frontend tests**: Frontend verification currently relies on `npm run lint` and `npm run build`.
- **No email notifications**: Booking confirmations, expirations, and cancellations are shown in the UI and API only.

---

## Screenshots

- ![Seat Map](docs/screenshots/seat-map.png)
- ![Checkout](docs/screenshots/checkout.png)
- ![My Bookings](docs/screenshots/my-bookings.png)
- ![Django Admin](docs/screenshots/admin.png)

