"""Planning (architecture sections 8.1 and 9).

Scoring: score = likelihood x impact, each from 1 to 5.
Rating bands: Low 1-4, Medium 5-9, High 10-14, Critical 15-25.
"""
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from audit.models import Control, Risk
from core.models import OrgScopedModel

MAX_ATTRIBUTES = 8
SCALE = [MinValueValidator(1), MaxValueValidator(5)]


def rating_for(score):
    if score is None:
        return None
    if score <= 4:
        return "Low"
    if score <= 9:
        return "Medium"
    if score <= 14:
        return "High"
    return "Critical"


class RiskScore(OrgScopedModel):
    risk = models.ForeignKey(Risk, on_delete=models.PROTECT, related_name="scores")
    likelihood = models.PositiveSmallIntegerField(validators=SCALE)
    impact = models.PositiveSmallIntegerField(validators=SCALE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["risk"], condition=Q(deleted_at__isnull=True),
                                    name="uniq_live_score_per_risk"),
            models.CheckConstraint(
                condition=Q(likelihood__gte=1, likelihood__lte=5, impact__gte=1, impact__lte=5),
                name="risk_score_in_range"),
        ]

    @property
    def score(self):
        return self.likelihood * self.impact

    @property
    def rating(self):
        return rating_for(self.score)


class Mitigation(OrgScopedModel):
    """A risk and a control that mitigates it. Each pair once (architecture 9)."""
    risk = models.ForeignKey(Risk, on_delete=models.PROTECT, related_name="mitigations")
    control = models.ForeignKey(Control, on_delete=models.PROTECT, related_name="mitigations")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["risk", "control"], condition=Q(deleted_at__isnull=True),
                                    name="uniq_live_mitigation_pair"),
        ]


class ControlAttribute(OrgScopedModel):
    """One test attribute of a control, 1 to 8 per control (architecture 9)."""
    control = models.ForeignKey(Control, on_delete=models.PROTECT, related_name="attributes")
    position = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_ATTRIBUTES)])
    text = models.CharField(max_length=200)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["control", "position"],
                                    condition=Q(deleted_at__isnull=True),
                                    name="uniq_live_attribute_position"),
        ]
