"""Scheduled jobs run by django-q2 (KAN-61)."""
from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from core.models import Action
from notifications.emails import send_reminder_email

REMINDER_WINDOW_DAYS = 7


def send_action_reminders(today=None):
    """One email per owner: open actions due within 7 days, plus overdue ones.

    This is a system job that spans organizations, so it is the one place that
    reads Action.objects without an organization filter. Views never call it.
    Returns the number of owners emailed.
    """
    today = today or timezone.localdate()
    horizon = today + timedelta(days=REMINDER_WINDOW_DAYS)
    actions = Action.objects.filter(
        status=Action.Status.OPEN,
        due_date__lte=horizon,
        owner__is_active=True,
    ).select_related("owner")

    groups = defaultdict(lambda: {"due_soon": [], "overdue": []})
    for action in actions:
        bucket = "overdue" if action.due_date < today else "due_soon"
        groups[action.owner][bucket].append(action)

    for owner, buckets in groups.items():
        send_reminder_email(
            owner.email,
            owner.get_full_name() or owner.username,
            buckets["due_soon"],
            buckets["overdue"],
        )
    return len(groups)
