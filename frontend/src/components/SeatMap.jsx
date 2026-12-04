import { useState, useEffect, useCallback } from "react";
import { apiFetch, extractApiError } from "../api";
import Seat from "./Seat";

function SeatMap({ show, onBack, onBookingCreated, initialNotice = "" }) {
  const [seats, setSeats] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [bookingError, setBookingError] = useState(initialNotice);
  const [submitting, setSubmitting] = useState(false);
  const [showConfirmDialog, setShowConfirmDialog] = useState(false);

  const loadSeats = useCallback(async () => {
    try {
      const res = await apiFetch(`/seats/?show_id=${show.id}`);
      const data = await res.json().catch(() => null);
      if (res.ok && Array.isArray(data)) {
        setSeats(data);
        setError("");
      } else {
        setError(extractApiError(data, "Failed to load seats."));
      }
    } catch {
      setError("Error fetching seats. Please try again.");
    } finally {
      setLoading(false);
    }
  }, [show.id]);

  useEffect(() => {
    let cancelled = false;

    async function init() {
      try {
        const res = await apiFetch(`/seats/?show_id=${show.id}`);
        const data = await res.json().catch(() => null);
        if (cancelled) return;
        if (res.ok && Array.isArray(data)) {
          setSeats(data);
          setError("");
        } else {
          setError(extractApiError(data, "Failed to load seats."));
        }
      } catch {
        if (!cancelled) {
          setError("Error fetching seats. Please try again.");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    init();
    return () => {
      cancelled = true;
    };
  }, [show.id]);

  const selectedSeats = seats.filter((seat) => seat.status === "selected");

  function handleSeatClick(clickedSeat) {
    setBookingError("");
    setSeats((prevSeats) =>
      prevSeats.map((seat) => {
        if (seat.id !== clickedSeat.id) return seat;
        return {
          ...seat,
          status: seat.status === "selected" ? "available" : "selected",
        };
      })
    );
  }

  async function handleConfirmBooking() {
    setShowConfirmDialog(false);
    setBookingError("");
    setSubmitting(true);

    try {
      const response = await apiFetch("/bookings/", {
        method: "POST",
        body: JSON.stringify({
          show: show.id,
          seats: selectedSeats.map((s) => s.id),
        }),
      });

      const data = await response.json().catch(() => null);

      if (response.ok) {
        onBookingCreated(data);
        return;
      }

      if (response.status === 409) {
        setBookingError(
          extractApiError(
            data,
            "Those seats were just taken by another user. Refreshing available seats..."
          )
        );
        await loadSeats();
      } else {
        setBookingError(extractApiError(data, "Booking failed."));
      }
    } catch {
      setBookingError("An error occurred while creating the booking.");
    } finally {
      setSubmitting(false);
    }
  }

  const rows = Array.from(new Set(seats.map((seat) => seat.row))).sort();
  const totalPrice = (selectedSeats.length * Number(show.price)).toFixed(2);

  return (
    <div className="max-w-2xl mx-auto px-6 py-10">
      <button
        onClick={onBack}
        className="text-purple-600 font-semibold mb-6 hover:underline"
      >
        ← Back to Shows
      </button>

      <h2 className="text-2xl font-bold text-gray-800 mb-1">{show.title}</h2>
      <p className="text-gray-500 text-sm mb-6">
        📅 {show.date} &nbsp; 🕐 {show.time}
        {(show.theatre_name || show.screen_name) && (
          <>
            {" "}
            &nbsp; 📍 {[show.theatre_name, show.screen_name].filter(Boolean).join(" · ")}
          </>
        )}
      </p>

      {bookingError && (
        <div className="mb-6 bg-red-50 border border-red-200 text-red-700 rounded-xl px-4 py-3 text-sm">
          {bookingError}
        </div>
      )}

      {loading ? (
        <p className="text-center py-10 text-gray-500">Loading seats...</p>
      ) : error ? (
        <div className="bg-red-50 border border-red-200 rounded-2xl p-6 text-center">
          <p className="text-red-600 text-sm mb-4">{error}</p>
          <button
            onClick={() => {
              setLoading(true);
              setError("");
              loadSeats();
            }}
            className="bg-purple-600 text-white px-4 py-2 rounded-xl text-sm font-semibold hover:bg-purple-700 transition-colors"
          >
            Retry
          </button>
        </div>
      ) : (
        <>
          <div className="flex gap-6 mb-6 text-sm">
            <span className="flex items-center gap-2">
              <span className="w-4 h-4 rounded bg-green-400 inline-block" /> Available
            </span>
            <span className="flex items-center gap-2">
              <span className="w-4 h-4 rounded bg-red-400 opacity-60 inline-block" /> Taken
            </span>
            <span className="flex items-center gap-2">
              <span className="w-4 h-4 rounded bg-yellow-400 inline-block" /> Selected
            </span>
          </div>

          <div className="w-full h-3 bg-purple-300 rounded-full mb-8 text-center">
            <p className="text-xs text-purple-700 mt-4 font-medium tracking-widest">SCREEN</p>
          </div>

          <div className="space-y-3">
            {rows.map((row) => (
              <div key={row} className="flex items-center gap-2">
                <span className="w-5 text-sm font-bold text-gray-400">{row}</span>
                <div className="flex gap-2">
                  {seats
                    .filter((seat) => seat.row === row)
                    .sort((a, b) => a.number - b.number)
                    .map((seat) => (
                      <Seat key={seat.id} seat={seat} onSeatClick={handleSeatClick} />
                    ))}
                </div>
              </div>
            ))}
          </div>

          {selectedSeats.length > 0 && (
            <div className="mt-10 bg-purple-50 border border-purple-200 rounded-2xl p-5">
              <p className="text-gray-700 font-medium">
                Selected: {selectedSeats.map((s) => `${s.row}${s.number}`).join(", ")}
              </p>
              <p className="text-purple-700 font-bold text-lg mt-1">
                Total: ${totalPrice}
              </p>
              <button
                onClick={() => setShowConfirmDialog(true)}
                disabled={submitting}
                className="mt-3 w-full bg-purple-600 text-white py-2 rounded-xl font-semibold hover:bg-purple-700 transition-colors disabled:opacity-60"
              >
                {submitting ? "Holding Seats..." : "Confirm Booking"}
              </button>
            </div>
          )}
        </>
      )}

      {showConfirmDialog && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
          <div className="bg-white rounded-2xl p-6 max-w-sm w-full mx-4 shadow-xl">
            <h3 className="text-lg font-bold text-gray-800 mb-2">Confirm Booking</h3>
            <p className="text-gray-500 text-sm mb-4">
              You are about to hold the following seats:
            </p>

            <div className="flex flex-wrap gap-2 mb-4">
              {selectedSeats.map((s) => (
                <span
                  key={s.id}
                  className="bg-purple-100 text-purple-700 text-sm font-semibold px-3 py-1 rounded-full"
                >
                  {`${s.row}${s.number}`}
                </span>
              ))}
            </div>

            <p className="text-purple-700 font-bold text-lg mb-6">Total: ${totalPrice}</p>

            <div className="flex gap-3">
              <button
                onClick={() => setShowConfirmDialog(false)}
                disabled={submitting}
                className="flex-1 py-2 rounded-xl border border-gray-300 text-gray-600 font-semibold hover:bg-gray-50 transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleConfirmBooking}
                disabled={submitting}
                className="flex-1 py-2 rounded-xl bg-purple-600 text-white font-semibold hover:bg-purple-700 transition-colors disabled:opacity-60"
              >
                {submitting ? "Reserving..." : "Yes, Book Now"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default SeatMap;
