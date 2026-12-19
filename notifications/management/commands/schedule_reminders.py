from django.core.management.base import BaseCommand
from django.utils import timezone
from django_q.models import Schedule


class Command(BaseCommand):
    help = "Register the daily action reminder job with django-q2. Safe to run twice."

    def handle(self, *args, **options):
        Schedule.objects.update_or_create(
            name="daily-action-reminders",
            defaults={
                "func": "notifications.tasks.send_action_reminders",
                "schedule_type": Schedule.DAILY,
                "next_run": timezone.now(),
            },
        )
        self.stdout.write(self.style.SUCCESS("Daily reminder schedule registered."))
