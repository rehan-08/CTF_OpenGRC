"""Control-test planning, sign-offs and review notes (architecture sections 8.3 and 9).

A sign-off is never edited. An edit to the test voids both sign-offs: they are
kept with deleted_at set, so the history still shows them.
"""
from django.db import models
from django.db.models import Q
from django.utils import timezone

from audit.models import ControlTest
from core.models import OrgScopedModel, User

# Default samples by control frequency (architecture section 9).
DEFAULT_SAMPLE_SIZES = {
    "ANNUAL": 1,
    "QUARTERLY": 2,
    "MONTHLY": 2,
    "WEEKLY": 5,
    "DAILY": 25,
    "MANY_TIMES_DAY": 40,
    "AS_NEEDED": 25,
}


class TestPlan(OrgScopedModel):
    class Frequency(models.TextChoices):
        ANNUAL = "ANNUAL", "Annual"
        QUARTERLY = "QUARTERLY", "Quarterly"
        MONTHLY = "MONTHLY", "Monthly"
        WEEKLY = "WEEKLY", "Weekly"
        DAILY = "DAILY", "Daily"
        MANY_TIMES_DAY = "MANY_TIMES_DAY", "Many times a day"
        AS_NEEDED = "AS_NEEDED", "As needed"

    control_test = models.OneToOneField(ControlTest, on_delete=models.PROTECT, related_name="plan")
    frequency = models.CharField(max_length=20, choices=Frequency.choices)
    sample_size = models.PositiveIntegerField()
    reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def default_size(self):
        return DEFAULT_SAMPLE_SIZES[self.frequency]


class SignOff(OrgScopedModel):
    class Role(models.TextChoices):
        PREPARER = "PREPARER", "Preparer"
        REVIEWER = "REVIEWER", "Reviewer"

    control_test = models.ForeignKey(ControlTest, on_delete=models.PROTECT, related_name="signoffs")
    role = models.CharField(max_length=20, choices=Role.choices)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="signoffs")
    signed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["signed_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["control_test", "role"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_signoff_per_role",
            ),
        ]

    @classmethod
    def void_for(cls, control_test):
        """Clear both live sign-offs after an edit. Rows stay, with deleted_at set."""
        cls.all_objects.filter(control_test=control_test, deleted_at__isnull=True).update(
            deleted_at=timezone.now()
        )


class ReviewNote(OrgScopedModel):
    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        CLEARED = "CLEARED", "Cleared"

    control_test = models.ForeignKey(ControlTest, on_delete=models.PROTECT, related_name="review_notes")
    text = models.TextField()
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="review_notes")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    cleared_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="cleared_review_notes"
    )
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]


class SampleAttributeResult(OrgScopedModel):
    """The result of one test attribute on one sample (architecture section 9).
    An exception or a not-applicable result needs a note."""

    class Result(models.TextChoices):
        PASS = "PASS", "Pass"
        FAIL = "FAIL", "Exception"
        NOT_APPLICABLE = "NOT_APPLICABLE", "Not applicable"

    sample = models.ForeignKey("audit.Sample", on_delete=models.PROTECT, related_name="attribute_results")
    attribute = models.ForeignKey("planning.ControlAttribute", on_delete=models.PROTECT, related_name="results")
    result = models.CharField(max_length=20, choices=Result.choices)
    note = models.TextField(blank=True)
    recorded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="attribute_results")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["sample", "attribute"],
                                    condition=Q(deleted_at__isnull=True),
                                    name="uniq_live_sample_attribute"),
        ]


def overall_result(results, expected):
    """A sample fails if any attribute fails; it passes when every attribute passes or is
    not applicable and at least one passes; otherwise it is not tested yet."""
    values = [r.result for r in results]
    if any(v == "FAIL" for v in values):
        return "FAIL"
    if len(values) < expected:
        return "NOT_TESTED"  # an attribute still has no result
    if values and any(v == "PASS" for v in values) and all(v in ("PASS", "NOT_APPLICABLE") for v in values):
        return "PASS"
    return "NOT_TESTED"
