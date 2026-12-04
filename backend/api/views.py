from django.contrib.auth import authenticate
from rest_framework import mixins, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated, SAFE_METHODS
from rest_framework.response import Response

from .models import Booking, Seat, Show
from .serializers import (
    BookingCreateSerializer,
    BookingSerializer,
    RegisterSerializer,
    SeatSerializer,
    ShowSerializer,
)
from .services import (
    ServiceError,
    cancel_booking,
    create_reservation,
    expire_stale_bookings,
    get_unavailable_seat_ids,
)


class IsAdminOrReadOnly(BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)


@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request):
    username = request.data.get("username")
    password = request.data.get("password")

    if not username or not password:
        return Response(
            {"error": "Username and password required"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = authenticate(username=username, password=password)
    if user is None:
        return Response(
            {"error": "Invalid credentials"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    token, _ = Token.objects.get_or_create(user=user)
    return Response(
        {"token": token.key, "user_id": user.id, "username": user.username}
    )


@api_view(["POST"])
@permission_classes([AllowAny])
def register_view(request):
    serializer = RegisterSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    token, _ = Token.objects.get_or_create(user=user)
    return Response(
        {"token": token.key, "user_id": user.id, "username": user.username},
        status=status.HTTP_201_CREATED,
    )


class ShowViewSet(viewsets.ModelViewSet):
    queryset = Show.objects.select_related("screen", "screen__theatre").all()
    serializer_class = ShowSerializer
    permission_classes = [IsAdminOrReadOnly]


class SeatViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Seat.objects.all()
    serializer_class = SeatSerializer

    def _parse_show_param(self):
        if "show_id" not in self.request.query_params:
            return None, None, None
        raw_show_id = self.request.query_params.get("show_id", "")
        try:
            show_id = int(raw_show_id)
        except (TypeError, ValueError):
            return None, None, Response(
                {"error": "show_id must be a valid integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        show = Show.objects.filter(id=show_id).first()
        return show_id, show, None

    def _seat_context(self, show_id, show):
        context = self.get_serializer_context()
        unavailable_ids = get_unavailable_seat_ids(show) if show is not None else set()
        context.update(
            {
                "show_id": show_id,
                "unavailable_seat_ids": unavailable_ids,
            }
        )
        return context

    def list(self, request, *args, **kwargs):
        show_id, show, error_response = self._parse_show_param()
        if error_response is not None:
            return error_response

        if show_id is None:
            queryset = Seat.objects.all()
        elif show is None:
            queryset = Seat.objects.none()
        else:
            queryset = Seat.objects.filter(screen=show.screen)

        serializer = self.get_serializer(
            queryset,
            many=True,
            context=self._seat_context(show_id, show),
        )
        return Response(serializer.data)

    def retrieve(self, request, *args, **kwargs):
        show_id, show, error_response = self._parse_show_param()
        if error_response is not None:
            return error_response

        instance = self.get_object()
        serializer = self.get_serializer(
            instance,
            context=self._seat_context(show_id, show),
        )
        return Response(serializer.data)


class BookingViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = BookingSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if self.action in ("list", "retrieve"):
            expire_stale_bookings()
        return (
            Booking.objects.filter(user=self.request.user)
            .prefetch_related("booking_seats__seat")
            .order_by("-created_at")
        )

    def create(self, request, *args, **kwargs):
        input_serializer = BookingCreateSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)

        show_id = input_serializer.validated_data["show"]
        seat_ids = input_serializer.validated_data["seats"]

        try:
            booking = create_reservation(request.user, show_id, seat_ids)
        except ServiceError as exc:
            return Response({"error": str(exc.detail)}, status=exc.status_code)

        output_serializer = BookingSerializer(booking)
        return Response(output_serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        try:
            booking_id = int(pk)
        except (TypeError, ValueError):
            return Response(
                {"error": "Booking not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        booking = Booking.objects.filter(id=booking_id).first()
        if booking is None:
            return Response(
                {"error": "Booking not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            updated_booking = cancel_booking(booking, request.user)
        except ServiceError as exc:
            return Response({"error": str(exc.detail)}, status=exc.status_code)

        return Response(
            BookingSerializer(updated_booking).data,
            status=status.HTTP_200_OK,
        )
