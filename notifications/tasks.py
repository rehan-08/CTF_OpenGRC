"""Scheduled reminder jobs run by django-q2 (KAN-61).

Idempotent: a ReminderLog row per owner per day is claimed before the email is
sent. A second run on the same day finds the claim and sends nothing. If the
send fails, the claim is removed so a retry can send it.
"""
from datetime import date, timedelta

from django.utils import timezone
from django_q.tasks import async_task

from audit.models import Action
from core.models import User
from notifications.emails import send_reminder_email
from notifications.models import ReminderLog

REMINDER_WINDOW_DAYS = 7


def send_action_reminders(today=None):
    """Daily entry point. Queues one task per owner who has not been emailed today.

    Returns the number of owners queued. Views never call this.
    """
    today = today or timezone.localdate()
    horizon = today + timedelta(days=REMINDER_WINDOW_DAYS)
    already_sent = set(
        ReminderLog.objects.filter(sent_on=today).values_list("owner_id", flat=True)
    )
    owner_ids = list(
        Action.objects.filter(
            status=Action.Status.OPEN,
            due_date__lte=horizon,
            owner__is_active=True,
        )
        .values_list("owner_id", flat=True)
        .distinct()
    )
    queued = 0
    for owner_id in owner_ids:
        if owner_id in already_sent:
            continue
        async_task("notifications.tasks.send_owner_reminder", owner_id, today.isoformat())
        queued += 1
    return queued


def send_owner_reminder(owner_id, today_iso):
    """Send one owner one email about their open actions. Returns True if sent."""
    today = date.fromisoformat(today_iso)
    horizon = today + timedelta(days=REMINDER_WINDOW_DAYS)

    owner = User.objects.filter(pk=owner_id, is_active=True).first()
    if owner is None:
        return False

    actions = list(
        Action.objects.filter(owner=owner, status=Action.Status.OPEN, due_date__lte=horizon)
        .order_by("due_date")
    )
    if not actions:
        return False

    claim, created = ReminderLog.objects.get_or_create(owner=owner, sent_on=today)
    if not created:
        return False  # already emailed today

    overdue = [a for a in actions if a.due_date < today]
    due_soon = [a for a in actions if a.due_date >= today]
    try:
        send_reminder_email(
            owner.email,
            owner.get_full_name() or owner.username,
            due_soon,
            overdue,
        )
    except Exception:
        claim.delete()  # release the claim so a retry can send
        raise
    return True
