from datetime import date, time

from django.core.management.base import BaseCommand

from api.models import Booking, BookingSeat, Screen, Seat, Show, Theatre


class Command(BaseCommand):
    help = "Seed the database with initial data"

    def handle(self, *args, **kwargs):
        BookingSeat.objects.all().delete()
        Booking.objects.all().delete()
        Show.objects.all().delete()
        Seat.objects.all().delete()
        Screen.objects.all().delete()
        Theatre.objects.all().delete()

        theatre = Theatre.objects.create(name="Grand Palace Theatre", city="Mumbai")
        screen_1 = Screen.objects.create(
            theatre=theatre, name="Screen 1", rows=6, seats_per_row=8
        )
        screen_2 = Screen.objects.create(
            theatre=theatre, name="Screen 2", rows=6, seats_per_row=8
        )

        screen_1.generate_seats()
        screen_2.generate_seats()

        Show.objects.create(
            screen=screen_1,
            title="The Phantom of the Opera",
            genre="Musical",
            date=date(2026, 6, 20),
            time=time(19, 0),
            price=25,
        )
        Show.objects.create(
            screen=screen_1,
            title="Hamlet",
            genre="Drama",
            date=date(2026, 6, 22),
            time=time(18, 30),
            price=20,
        )
        Show.objects.create(
            screen=screen_2,
            title="The Lion King",
            genre="Musical",
            date=date(2026, 6, 25),
            time=time(17, 0),
            price=30,
        )
        Show.objects.create(
            screen=screen_2,
            title="A Midsummer Night's Dream",
            genre="Comedy",
            date=date(2026, 6, 27),
            time=time(20, 0),
            price=18,
        )

        self.stdout.write(self.style.SUCCESS("Database seeded successfully!"))
