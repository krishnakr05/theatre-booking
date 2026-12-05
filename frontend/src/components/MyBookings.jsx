import { useState, useEffect } from "react";
import { apiFetch, extractApiError } from "../api";

const STATUS_BADGE_CLASSES = {
  PENDING: "bg-amber-100 text-amber-800",
  CONFIRMED: "bg-green-100 text-green-700",
  EXPIRED: "bg-gray-200 text-gray-600",
  CANCELLED: "bg-red-100 text-red-700",
};

const PAYMENT_BADGE_CLASSES = {
  INITIATED: "bg-blue-100 text-blue-700",
  SUCCEEDED: "bg-emerald-100 text-emerald-700",
  FAILED: "bg-rose-100 text-rose-700",
  CANCELLED: "bg-slate-200 text-slate-700",
  REFUNDED: "bg-purple-100 text-purple-700",
};

function MyBookings({ onBrowseShows }) {
  const [bookings, setBookings] = useState([]);
  const [showsById, setShowsById] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [cancellingId, setCancellingId] = useState(null);

  useEffect(() => {
    let cancelled = false;

    async function loadData() {
      try {
        const [bookingsRes, showsRes] = await Promise.all([
          apiFetch("/bookings/"),
          apiFetch("/shows/"),
        ]);

        const bookingsData = await bookingsRes.json().catch(() => null);
        const showsData = await showsRes.json().catch(() => null);

        if (cancelled) return;

        if (!bookingsRes.ok || !Array.isArray(bookingsData)) {
          setError(extractApiError(bookingsData, "Failed to load your bookings."));
          return;
        }

        const showMap = {};
        if (showsRes.ok && Array.isArray(showsData)) {
          for (const show of showsData) {
            showMap[show.id] = show;
          }
        }

        setShowsById(showMap);
        setBookings(bookingsData);
        setError("");
      } catch {
        if (!cancelled) {
          setError("Unable to load bookings. Please try again.");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    loadData();
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleCancel(bookingId) {
    setError("");
    setCancellingId(bookingId);
    try {
      const res = await apiFetch(`/bookings/${bookingId}/cancel/`, {
        method: "POST",
      });
      const data = await res.json().catch(() => null);
      if (res.ok && data) {
        setBookings((prev) =>
          prev.map((item) => (item.id === bookingId ? data : item))
        );
      } else {
        setError(extractApiError(data, "Failed to cancel booking."));
      }
    } catch {
      setError("Network error while cancelling booking.");
    } finally {
      setCancellingId(null);
    }
  }

  if (loading) {
    return <p className="text-center mt-10 text-gray-500">Loading your bookings...</p>;
  }

  return (
    <div className="max-w-3xl mx-auto px-6 py-10">
      <h2 className="text-2xl font-bold text-gray-800 mb-6">My Bookings</h2>

      {error && (
        <div className="mb-6 bg-red-50 border border-red-200 text-red-700 rounded-xl px-4 py-3 text-sm">
          {error}
        </div>
      )}

      {bookings.length === 0 ? (
        <div className="bg-white rounded-2xl shadow-sm border border-gray-100 p-8 text-center">
          <p className="text-gray-500 mb-4">You don&apos;t have any bookings yet.</p>
          <button
            type="button"
            onClick={onBrowseShows}
            className="bg-purple-600 text-white px-5 py-2 rounded-xl font-semibold hover:bg-purple-700 transition-colors"
          >
            Browse Shows
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          {bookings.map((booking) => {
            const show = showsById[booking.show];
            const canCancel =
              booking.status === "PENDING" || booking.status === "CONFIRMED";
            const badgeClass =
              STATUS_BADGE_CLASSES[booking.status] || "bg-gray-100 text-gray-700";

            return (
              <div
                key={booking.id}
                className="bg-white rounded-2xl shadow-sm border border-gray-100 p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"
              >
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-bold text-gray-800 text-lg">
                      {show ? show.title : `Show #${booking.show}`}
                    </h3>
                    <span
                      className={`text-xs font-bold px-2.5 py-0.5 rounded-full ${badgeClass}`}
                    >
                      {booking.status}
                    </span>
                    {booking.payment_status && (
                      <span
                        className={`text-xs font-semibold px-2 py-0.5 rounded-full ${
                          PAYMENT_BADGE_CLASSES[booking.payment_status] ||
                          "bg-gray-100 text-gray-700"
                        }`}
                      >
                        Payment: {booking.payment_status}
                      </span>
                    )}
                  </div>

                  {show && (
                    <p className="text-sm text-gray-500">
                      📅 {show.date} &nbsp; 🕐 {show.time}
                      {(show.theatre_name || show.screen_name) && (
                        <>
                          {" "}
                          &nbsp; 📍{" "}
                          {[show.theatre_name, show.screen_name]
                            .filter(Boolean)
                            .join(" · ")}
                        </>
                      )}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <span className="text-xs text-gray-400 uppercase">Seats:</span>
                    {(booking.seats || []).map((seat) => (
                      <span
                        key={seat.id}
                        className="bg-purple-100 text-purple-700 text-xs font-semibold px-2.5 py-0.5 rounded-full"
                      >
                        {`${seat.row}${seat.number}`}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="flex sm:flex-col items-center sm:items-end justify-between gap-3">
                  <p className="text-lg font-bold text-purple-700">
                    ${booking.total_price}
                  </p>
                  {canCancel && (
                    <button
                      type="button"
                      onClick={() => handleCancel(booking.id)}
                      disabled={cancellingId === booking.id}
                      className="px-4 py-1.5 rounded-xl border border-red-300 text-red-600 text-sm font-semibold hover:bg-red-50 transition-colors disabled:opacity-60"
                    >
                      {cancellingId === booking.id ? "Cancelling..." : "Cancel"}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default MyBookings;

