import { useState, useEffect } from "react";
import { apiFetch, extractApiError } from "../api";
import ShowCard from "./ShowCard";

function ShowList({ onSelect }) {
  const [shows, setShows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;

    async function loadShows() {
      try {
        const res = await apiFetch("/shows/");
        const data = await res.json().catch(() => null);
        if (cancelled) return;
        if (res.ok && Array.isArray(data)) {
          setShows(data);
          setError("");
        } else {
          setError(extractApiError(data, "Failed to load shows."));
        }
      } catch {
        if (!cancelled) {
          setError("Unable to reach the server. Please try again.");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    loadShows();
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return <p className="text-center mt-10 text-gray-500">Loading shows...</p>;
  }

  if (error) {
    return (
      <div className="max-w-md mx-auto mt-10 px-6 text-center">
        <p className="text-red-600 bg-red-50 border border-red-200 rounded-xl p-4 text-sm">
          {error}
        </p>
      </div>
    );
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-10">
      <p className="text-center text-gray-500 mb-8">Select a show to book your seats</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
        {shows.map((show) => (
          <ShowCard key={show.id} show={show} onSelect={onSelect} />
        ))}
      </div>
    </div>
  );
}

export default ShowList;
