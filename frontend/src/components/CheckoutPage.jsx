import { useState, useEffect } from "react";
import { apiFetch, extractApiError } from "../api";

function getSecondsRemaining(expiresAt) {
  if (!expiresAt) return 0;
  const diffMs = new Date(expiresAt).getTime() - Date.now();
  return Math.max(0, Math.ceil(diffMs / 1000));
}

function formatCountdown(totalSeconds) {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function CheckoutPage({
  booking,
  show,
  onConfirmed,
  onExpired,
  onCancelled,
  onReturnToSeatMap,
}) {
  const [secondsLeft, setSecondsLeft] = useState(() =>
    getSecondsRemaining(booking.expires_at)
  );
  const [payment, setPayment] = useState(null);
  const [inFlight, setInFlight] = useState(null); // "initiating" | "simulating" | "cancelling" | null
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");

  const isExpired = secondsLeft <= 0;
  const isBusy = inFlight !== null;

  useEffect(() => {
    if (isExpired) {
      if (isBusy) return;
      const redirectTimer = setTimeout(() => {
        onExpired();
      }, 1500);
      return () => clearTimeout(redirectTimer);
    }

    const interval = setInterval(() => {
      setSecondsLeft(getSecondsRemaining(booking.expires_at));
    }, 1000);

    return () => clearInterval(interval);
  }, [booking.expires_at, isExpired, isBusy, onExpired]);

  async function handleInitiatePayment() {
    if (isExpired || isBusy) return;
    setError("");
    setFeedback("");
    setInFlight("initiating");

    try {
      const res = await apiFetch("/payments/initiate/", {
        method: "POST",
        body: JSON.stringify({ booking_id: booking.id }),
      });
      const data = await res.json().catch(() => null);

      if (res.ok && data) {
        setPayment(data);
        return;
      }

      const msg = extractApiError(data, "Unable to initiate payment.");
      if (res.status === 409 || res.status === 404) {
        onReturnToSeatMap(msg);
        return;
      }
      setError(msg);
    } catch {
      setError("Network error while initiating payment.");
    } finally {
      setInFlight(null);
    }
  }

  async function handleSimulateOutcome(outcome) {
    if (!payment || isExpired || isBusy) return;
    setError("");
    setFeedback("");
    setInFlight("simulating");

    try {
      const res = await apiFetch("/payments/simulate/", {
        method: "POST",
        body: JSON.stringify({
          payment_id: payment.payment_id,
          outcome,
        }),
      });
      const data = await res.json().catch(() => null);

      if (res.status === 409 || res.status === 404) {
        onReturnToSeatMap(
          extractApiError(data, "Reservation is no longer available.")
        );
        return;
      }

      if (!res.ok || !data) {
        setError(extractApiError(data, "Payment simulation failed."));
        return;
      }

      if (outcome === "success") {
        if (data.booking_status === "CONFIRMED" && data.booking) {
          onConfirmed(data.booking);
          return;
        }
        if (data.payment_status === "REFUNDED") {
          onReturnToSeatMap(
            "Your reservation expired before payment completed. The payment was refunded."
          );
          return;
        }
      }

      if (outcome === "failure") {
        setPayment(null);
        setFeedback(
          "Payment failed. Your seats are still held—you can retry payment before the timer runs out."
        );
        return;
      }

      if (outcome === "cancel") {
        setPayment(null);
        setFeedback(
          "Payment was cancelled. Your seats are still held—you can retry payment before the timer runs out."
        );
      }
    } catch {
      setError("Network error while processing payment.");
    } finally {
      setInFlight(null);
    }
  }

  async function handleCancelReservation() {
    if (isBusy) return;
    setError("");
    setFeedback("");
    setInFlight("cancelling");

    try {
      const res = await apiFetch(`/bookings/${booking.id}/cancel/`, {
        method: "POST",
      });
      const data = await res.json().catch(() => null);
      if (res.ok) {
        onCancelled();
        return;
      }

      const msg = extractApiError(data, "Unable to cancel reservation.");
      if (res.status === 409 || res.status === 404) {
        onReturnToSeatMap(msg);
        return;
      }
      setError(msg);
    } catch {
      setError("Network error while cancelling reservation.");
    } finally {
      setInFlight(null);
    }
  }

  return (
    <div className="max-w-md mx-auto px-6 py-10">
      <div className="bg-white rounded-2xl shadow-md p-6 border border-gray-100 space-y-5">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs text-gray-400 uppercase tracking-wide">
              Reservation #{booking.id}
            </p>
            <h2 className="text-2xl font-bold text-gray-800">Checkout</h2>
          </div>
          <span
            className={`px-3 py-1 rounded-full text-sm font-bold ${
              isExpired
                ? "bg-red-100 text-red-700"
                : "bg-amber-100 text-amber-800"
            }`}
          >
            {isExpired ? "00:00" : formatCountdown(secondsLeft)}
          </span>
        </div>

        {isExpired && (
          <div className="bg-red-50 border border-red-200 text-red-700 rounded-xl p-4 text-center space-y-2">
            <p className="font-semibold">Reservation expired</p>
            <p className="text-sm">Returning to the seat map...</p>
            <button
              type="button"
              onClick={onExpired}
              className="text-sm font-semibold text-purple-600 hover:underline"
            >
              Return to Seat Map now
            </button>
          </div>
        )}

        <div>
          <p className="text-xs text-gray-400 uppercase tracking-wide">Show</p>
          <p className="font-bold text-gray-800 text-lg">{show.title}</p>
          <p className="text-sm text-gray-500">
            📅 {show.date} &nbsp; 🕐 {show.time}
          </p>
        </div>

        <div>
          <p className="text-xs text-gray-400 uppercase tracking-wide">
            Held Seats
          </p>
          <div className="flex flex-wrap gap-2 mt-1">
            {(booking.seats || []).map((seat) => (
              <span
                key={seat.id}
                className="bg-purple-100 text-purple-700 text-sm font-semibold px-3 py-1 rounded-full"
              >
                {`${seat.row}${seat.number}`}
              </span>
            ))}
          </div>
        </div>

        <div className="border-t pt-4">
          <p className="text-xs text-gray-400 uppercase tracking-wide">
            Total Amount
          </p>
          <p className="text-2xl font-bold text-purple-700">
            ${booking.total_price}
          </p>
        </div>

        {feedback && (
          <p className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-xl px-3 py-2">
            {feedback}
          </p>
        )}

        {error && (
          <p className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-xl px-3 py-2">
            {error}
          </p>
        )}

        {payment ? (
          <div className="bg-purple-50 border border-purple-200 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <p className="text-sm font-bold text-purple-900">
                Test payment gateway (simulated)
              </p>
              <span className="text-sm font-bold text-purple-700">
                ${payment.amount}
              </span>
            </div>
            <p className="text-xs text-purple-600">
              Ref: {payment.provider_reference}
            </p>
            <div className="space-y-2 pt-1">
              <button
                type="button"
                onClick={() => handleSimulateOutcome("success")}
                disabled={isExpired || isBusy}
                className="w-full bg-green-600 text-white py-2.5 rounded-xl font-semibold hover:bg-green-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {inFlight === "simulating" ? "Processing..." : "Pay successfully"}
              </button>
              <button
                type="button"
                onClick={() => handleSimulateOutcome("failure")}
                disabled={isExpired || isBusy}
                className="w-full bg-amber-500 text-white py-2.5 rounded-xl font-semibold hover:bg-amber-600 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Simulate failure
              </button>
              <button
                type="button"
                onClick={() => handleSimulateOutcome("cancel")}
                disabled={isExpired || isBusy}
                className="w-full py-2.5 rounded-xl border border-gray-300 bg-white text-gray-700 font-semibold hover:bg-gray-50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Cancel payment
              </button>
            </div>
          </div>
        ) : (
          <button
            type="button"
            onClick={handleInitiatePayment}
            disabled={isExpired || isBusy}
            className="w-full bg-purple-600 text-white py-3 rounded-xl font-semibold hover:bg-purple-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {inFlight === "initiating" ? "Starting Payment..." : "Pay Now"}
          </button>
        )}

        <button
          type="button"
          onClick={handleCancelReservation}
          disabled={isBusy}
          className="w-full py-2.5 rounded-xl border border-red-300 text-red-600 font-semibold hover:bg-red-50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {inFlight === "cancelling" ? "Cancelling..." : "Cancel Reservation"}
        </button>
      </div>
    </div>
  );
}

export default CheckoutPage;
