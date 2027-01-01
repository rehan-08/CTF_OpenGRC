from django.conf import settings
from django.db import models


class ReminderLog(models.Model):
    """One row per owner per day. Claimed before the email is sent, so a second
    daily run on the same day cannot email the same person again."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reminder_logs"
    )
    sent_on = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "sent_on"], name="uniq_reminder_per_owner_per_day"),
        ]
