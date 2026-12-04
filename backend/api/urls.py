from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    BookingViewSet,
    PaymentWebhookView,
    SeatViewSet,
    ShowViewSet,
    initiate_payment_view,
    login_view,
    register_view,
    simulate_payment_view,
)

router = DefaultRouter()
router.register(r"shows", ShowViewSet)
router.register(r"seats", SeatViewSet)
router.register(r"bookings", BookingViewSet, basename="booking")

urlpatterns = router.urls + [
    path("login/", login_view, name="login"),
    path("register/", register_view, name="register"),
    path("payments/initiate/", initiate_payment_view, name="payment-initiate"),
    path("payments/webhook/", PaymentWebhookView.as_view(), name="payment-webhook"),
    path("payments/simulate/", simulate_payment_view, name="payment-simulate"),
]
