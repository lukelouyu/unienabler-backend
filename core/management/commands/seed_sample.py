"""Adds 3 made-up sample tasks, for trying the app on your computer.

    python manage.py seed_sample

It refuses to run online, so the real database is never filled with sample data.
"""
import os
from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError

from core.models import Activity


class Command(BaseCommand):
    help = "Add 3 sample tasks (your computer only)."

    def handle(self, *args, **options):
        if "RENDER" in os.environ:
            raise CommandError("seed_sample is for your computer only, not the online database.")
        today = date.today()
        samples = [
            dict(name="Review tutorial slides", date=today, start_time="09:00", end_time="10:00", demand="MEDIUM", importance=4, urgency=4, commitment=3),
            dict(name="Project group check-in", date=today + timedelta(days=1), start_time="14:00", end_time="15:00", demand="LOW"),
            dict(name="Prepare demo materials", date=today + timedelta(days=3), start_time="09:00", end_time="10:30", demand="HIGH", importance=5, urgency=5, commitment=4),
        ]
        for s in samples:
            Activity.objects.create(**s)
        self.stdout.write(self.style.SUCCESS(f"Added {len(samples)} sample tasks."))
