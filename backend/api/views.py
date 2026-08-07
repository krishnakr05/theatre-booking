from rest_framework import viewsets
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from .models import Show, Seat, Booking
from .serializers import ShowSerializer, SeatSerializer, BookingSerializer
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.authtoken.models import Token
from django.contrib.auth import authenticate
from django.db import transaction

@api_view(['POST'])
@permission_classes([AllowAny])
def login_view(request):
    username = request.data.get('username')
    password = request.data.get('password')

    if not username or not password:
        return Response({'error': 'Username and password required'}, status=400)

    user = authenticate(username=username, password=password)
    if user is None:
        return Response({'error': 'Invalid credentials'}, status=400)

    token, _ = Token.objects.get_or_create(user=user)
    return Response({'token': token.key, 'user_id': user.id, 'username': user.username})

class ShowViewSet(viewsets.ModelViewSet):
    queryset = Show.objects.all()
    serializer_class =ShowSerializer

class SeatViewSet(viewsets.ModelViewSet):
    queryset = Seat.objects.all()
    serializer_class = SeatSerializer
    
    def get_queryset(self):
        queryset = Seat.objects.all()
        show_id = self.request.query_params.get('show_id')
        if show_id:
            queryset = queryset.filter(show=show_id)
        return queryset

class BookingViewSet(viewsets.ModelViewSet):
    queryset = Booking.objects.all()
    serializer_class = BookingSerializer
    permission_classes = [IsAuthenticated]
    
    def create(self, request):
        show_id = request.data.get('show')
        seat_ids = request.data.get('seats', [])
        with transaction.atomic():
            seats = Seat.objects.select_for_update().filter(id__in=seat_ids, show_id=show_id)

            if seats.count() != len(seat_ids):
                return Response({'error': 'One or more seats not found for this show'}, status=400)

            unavailable = [s.id for s in seats if s.status != 'available']
            if unavailable:
                return Response({'error': f'Seats already taken: {unavailable}'}, status=409)

            show = Show.objects.get(id=show_id)
            booking = Booking.objects.create(show=show, user=request.user)
            booking.seats.set(seats)
            seats.update(status='taken')

        serializer = BookingSerializer(booking)
        return Response(serializer.data, status=201)