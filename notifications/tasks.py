"""Scheduled reminder jobs run by django-q2 (KAN-61).

The daily job only queues one task per owner. Each owner's email is its own
task, so a failed send is retried for that owner alone. One person's failure
never causes someone else to be emailed again.
"""
from datetime import date, timedelta

from django.utils import timezone
from django_q.tasks import async_task

from core.models import Action, User
from notifications.emails import send_reminder_email

REMINDER_WINDOW_DAYS = 7


def send_action_reminders(today=None):
    """Daily entry point. Queues one send_owner_reminder task per owner.

    Returns the number of owners queued. Views never call this.
    """
    today = today or timezone.localdate()
    horizon = today + timedelta(days=REMINDER_WINDOW_DAYS)
    owner_ids = list(
        Action.objects.filter(
            status=Action.Status.OPEN,
            due_date__lte=horizon,
            owner__is_active=True,
        )
        .values_list("owner_id", flat=True)
        .distinct()
    )
    for owner_id in owner_ids:
        async_task("notifications.tasks.send_owner_reminder", owner_id, today.isoformat())
    return len(owner_ids)


def send_owner_reminder(owner_id, today_iso):
    """Send one owner one email about their open actions. Returns True if sent."""
    today = date.fromisoformat(today_iso)
    horizon = today + timedelta(days=REMINDER_WINDOW_DAYS)

    owner = User.objects.filter(pk=owner_id, is_active=True).first()
    if owner is None:
        return False

    actions = list(
        Action.objects.filter(
            owner=owner,
            status=Action.Status.OPEN,
            due_date__lte=horizon,
        ).order_by("due_date")
    )
    if not actions:
        return False

    overdue = [a for a in actions if a.due_date < today]
    due_soon = [a for a in actions if a.due_date >= today]
    send_reminder_email(
        owner.email,
        owner.get_full_name() or owner.username,
        due_soon,
        overdue,
    )
    return True
