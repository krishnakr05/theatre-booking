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

function CheckoutPage({ booking, show, onExpired, onCancelled }) {
  const [secondsLeft, setSecondsLeft] = useState(() =>
    getSecondsRemaining(booking.expires_at)
  );
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState("");

  const isExpired = secondsLeft <= 0;

  useEffect(() => {
    if (isExpired) {
      const redirectTimer = setTimeout(() => {
        onExpired();
      }, 1500);
      return () => clearTimeout(redirectTimer);
    }

    const interval = setInterval(() => {
      const remaining = getSecondsRemaining(booking.expires_at);
      setSecondsLeft(remaining);
    }, 1000);

    return () => clearInterval(interval);
  }, [booking.expires_at, isExpired, onExpired]);

  async function handleCancel() {
    setError("");
    setCancelling(true);
    try {
      const res = await apiFetch(`/bookings/${booking.id}/cancel/`, {
        method: "POST",
      });
      const data = await res.json().catch(() => null);
      if (res.ok) {
        onCancelled();
      } else {
        setError(extractApiError(data, "Unable to cancel reservation."));
      }
    } catch {
      setError("Network error while cancelling reservation.");
    } finally {
      setCancelling(false);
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

        {isExpired ? (
          <div className="bg-red-50 border border-red-200 text-red-700 rounded-xl p-4 text-center space-y-3">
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
        ) : (
          <>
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

            {error && (
              <p className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-xl px-3 py-2">
                {error}
              </p>
            )}

            <div className="space-y-3 pt-2">
              <div>
                <button
                  type="button"
                  disabled
                  title="Placeholder for the payment step"
                  className="w-full bg-gray-200 text-gray-500 py-3 rounded-xl font-semibold cursor-not-allowed"
                >
                  Pay Now (Payment Placeholder)
                </button>
                <p className="text-xs text-gray-400 text-center mt-1">
                  Placeholder for the payment step
                </p>
              </div>

              <button
                type="button"
                onClick={handleCancel}
                disabled={cancelling}
                className="w-full py-2.5 rounded-xl border border-red-300 text-red-600 font-semibold hover:bg-red-50 transition-colors disabled:opacity-60"
              >
                {cancelling ? "Cancelling..." : "Cancel Reservation"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export default CheckoutPage;

