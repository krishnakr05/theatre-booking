import { useState, useEffect, useCallback } from "react";
import { setUnauthorizedHandler } from "./api";
import ShowList from "./components/ShowList";
import SeatMap from "./components/SeatMap";
import CheckoutPage from "./components/CheckoutPage";
import MyBookings from "./components/MyBookings";
import BookingConfirmation from "./components/BookingConfirmation";
import Login from "./components/Login";

function App() {
  const [token, setToken] = useState(localStorage.getItem("token"));
  const [currentStep, setCurrentStep] = useState("showList");
  const [selectedShow, setSelectedShow] = useState(null);
  const [activeBooking, setActiveBooking] = useState(null);
  const [seatMapNotice, setSeatMapNotice] = useState("");

  const handleLogout = useCallback(() => {
    localStorage.removeItem("token");
    setToken(null);
    setSelectedShow(null);
    setActiveBooking(null);
    setSeatMapNotice("");
    setCurrentStep("showList");
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleLogout);
    return () => setUnauthorizedHandler(null);
  }, [handleLogout]);

  function handleLogin(newToken) {
    localStorage.setItem("token", newToken);
    setToken(newToken);
  }

  function handleGoToShows() {
    setSelectedShow(null);
    setActiveBooking(null);
    setSeatMapNotice("");
    setCurrentStep("showList");
  }

  function handleGoToMyBookings() {
    setSeatMapNotice("");
    setCurrentStep("myBookings");
  }

  function handleShowSelect(show) {
    setSelectedShow(show);
    setSeatMapNotice("");
    setCurrentStep("seatMap");
  }

  function handleBookingCreated(booking) {
    setActiveBooking(booking);
    setSeatMapNotice("");
    setCurrentStep("checkout");
  }

  function handlePaymentConfirmed(confirmedBooking) {
    setActiveBooking(confirmedBooking);
    setSeatMapNotice("");
    setCurrentStep("confirmation");
  }

  const handleReturnToSeatMap = useCallback((notice = "") => {
    setActiveBooking(null);
    setSeatMapNotice(notice);
    setCurrentStep("seatMap");
  }, []);

  const handleCheckoutExpired = useCallback(() => {
    handleReturnToSeatMap("Reservation expired. Please select your seats again.");
  }, [handleReturnToSeatMap]);

  function handleCheckoutCancelled() {
    handleReturnToSeatMap("Reservation cancelled.");
  }

  if (!token) {
    return <Login onLogin={handleLogin} />;
  }

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-purple-700 text-white py-5 px-6 shadow-md">
        <div className="max-w-5xl mx-auto flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <h1 className="text-3xl font-bold tracking-wide">🎭 TheatreBook</h1>
            <p className="text-purple-200 text-sm mt-0.5">Your seats, your show</p>
          </div>
          <nav className="flex items-center gap-5 text-sm font-medium">
            <button
              type="button"
              onClick={handleGoToShows}
              className={`hover:text-white transition-colors ${
                currentStep === "showList"
                  ? "text-white underline underline-offset-4"
                  : "text-purple-200"
              }`}
            >
              Shows
            </button>
            <span className="text-purple-400">|</span>
            <button
              type="button"
              onClick={handleGoToMyBookings}
              className={`hover:text-white transition-colors ${
                currentStep === "myBookings"
                  ? "text-white underline underline-offset-4"
                  : "text-purple-200"
              }`}
            >
              My Bookings
            </button>
            <span className="text-purple-400">|</span>
            <button
              type="button"
              onClick={handleLogout}
              className="text-purple-200 hover:text-white transition-colors"
            >
              Logout
            </button>
          </nav>
        </div>
      </header>

      {currentStep === "showList" && <ShowList onSelect={handleShowSelect} />}

      {currentStep === "seatMap" && selectedShow && (
        <SeatMap
          show={selectedShow}
          onBack={handleGoToShows}
          onBookingCreated={handleBookingCreated}
          initialNotice={seatMapNotice}
        />
      )}

      {currentStep === "checkout" && activeBooking && selectedShow && (
        <CheckoutPage
          booking={activeBooking}
          show={selectedShow}
          onConfirmed={handlePaymentConfirmed}
          onExpired={handleCheckoutExpired}
          onCancelled={handleCheckoutCancelled}
          onReturnToSeatMap={handleReturnToSeatMap}
        />
      )}

      {currentStep === "myBookings" && (
        <MyBookings onBrowseShows={handleGoToShows} />
      )}

      {currentStep === "confirmation" && activeBooking && selectedShow && (
        <BookingConfirmation
          booking={activeBooking}
          show={selectedShow}
          onReset={handleGoToShows}
        />
      )}
    </div>
  );
}

export default App;
