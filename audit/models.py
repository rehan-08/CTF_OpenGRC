"""Audit chain (KAN-59): Objective, Risk, ControlTest, Sample, Issue, Action.

Flow: Project -> Objective -> Risk -> Control -> ControlTest (one per round)
-> Sample -> Evidence. An Issue comes from a control or a test. An Action
belongs to an Issue.

Every model is scoped to one organization. save() refuses a link to another
organization, a rating outside the project type's scale, and a testing round
the project type does not allow. Uniqueness is also enforced by the database.
"""
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.db.models import Q
from pgvector.django import VectorField

from core.models import Control, CustomFieldsMixin, Evidence, OrgScopedModel, Project, User


def _same_org(instance, label, related):
    if related is not None and related.organization_id != instance.organization_id:
        raise ValueError(f"{label} must belong to the same organization.")


def _check_rating(project, label, value):
    if not project.project_type.allows_rating(value):
        scale = ", ".join(project.project_type.rating_scale)
        raise ValidationError({label: f"Must be one of: {scale}."})


class Result(models.TextChoices):
    NOT_TESTED = "NOT_TESTED", "Not tested"
    PASS = "PASS", "Pass"
    FAIL = "FAIL", "Fail"


class Objective(CustomFieldsMixin, OrgScopedModel):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="objectives")
    code = models.CharField(max_length=20)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_objective_code_per_project",
            ),
        ]

    def save(self, *args, **kwargs):
        _same_org(self, "project", self.project)
        super().save(*args, **kwargs)


class Risk(CustomFieldsMixin, OrgScopedModel):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="risks")
    objective = models.ForeignKey(
        Objective, on_delete=models.PROTECT, null=True, blank=True, related_name="risks"
    )
    code = models.CharField(max_length=20)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    likelihood = models.CharField(max_length=50)  # must be on the project type's rating scale
    impact = models.CharField(max_length=50)      # must be on the project type's rating scale
    owner = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="owned_risks"
    )
    controls = models.ManyToManyField(Control, blank=True, related_name="risks")

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_risk_code_per_project",
            ),
        ]

    def save(self, *args, **kwargs):
        _same_org(self, "project", self.project)
        if self.objective_id is not None:
            _same_org(self, "objective", self.objective)
            if self.objective.project_id != self.project_id:
                raise ValidationError({"objective": "The objective must belong to this project."})
        if self.owner_id is not None:
            _same_org(self, "owner", self.owner)
        _check_rating(self.project, "likelihood", self.likelihood)
        _check_rating(self.project, "impact", self.impact)
        super().save(*args, **kwargs)

    def set_controls(self, controls):
        for control in controls:
            _same_org(self, "control", control)
        self.controls.set(controls)


class ControlTest(CustomFieldsMixin, OrgScopedModel):
    control = models.ForeignKey(Control, on_delete=models.PROTECT, related_name="control_tests")
    round = models.CharField(max_length=50)  # must be in the project type's testing rounds
    tester = models.ForeignKey(User, on_delete=models.PROTECT, related_name="tests_performed")
    performed_on = models.DateField(null=True, blank=True)
    result = models.CharField(max_length=20, choices=Result.choices, default=Result.NOT_TESTED)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["control", "round"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_control_test_per_round",
            ),
        ]

    def __str__(self):
        return f"{self.control.code} {self.round}"

    def save(self, *args, **kwargs):
        _same_org(self, "control", self.control)
        _same_org(self, "tester", self.tester)
        if not self.control.project.project_type.allows_round(self.round):
            rounds = ", ".join(self.control.project.project_type.testing_rounds)
            raise ValidationError({"round": f"Must be one of: {rounds}."})
        super().save(*args, **kwargs)


class Sample(CustomFieldsMixin, OrgScopedModel):
    control_test = models.ForeignKey(ControlTest, on_delete=models.PROTECT, related_name="samples")
    evidence = models.ForeignKey(Evidence, on_delete=models.PROTECT, related_name="samples")
    sample_ref = models.CharField(max_length=50)
    result = models.CharField(max_length=20, choices=Result.choices, default=Result.NOT_TESTED)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["sample_ref"]
        constraints = [
            models.UniqueConstraint(
                fields=["control_test", "evidence"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_sample_evidence_per_test",
            ),
        ]

    def save(self, *args, **kwargs):
        _same_org(self, "control_test", self.control_test)
        _same_org(self, "evidence", self.evidence)
        if self.evidence.control_id != self.control_test.control_id:
            raise ValidationError({"evidence": "Evidence must be filed under the tested control."})
        super().save(*args, **kwargs)


class Issue(CustomFieldsMixin, OrgScopedModel):
    """A finding. Draft until published. Closed only when all its actions are closed (architecture 8.3)."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        OPEN = "OPEN", "Open"
        CLOSED = "CLOSED", "Closed"

    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="issues")
    control = models.ForeignKey(
        Control, on_delete=models.PROTECT, null=True, blank=True, related_name="issues"
    )
    control_test = models.ForeignKey(
        ControlTest, on_delete=models.PROTECT, null=True, blank=True, related_name="issues"
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    # The five text fields every published issue needs (architecture section 9).
    condition = models.TextField(blank=True)
    criteria = models.TextField(blank=True)
    cause = models.TextField(blank=True)
    effect = models.TextField(blank=True)
    recommendation = models.TextField(blank=True)
    date_found = models.DateField(null=True, blank=True)
    severity = models.CharField(max_length=50)  # must be on the project type's rating scale
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    owner = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="owned_issues"
    )
    due_date = models.DateField(null=True, blank=True)
    published_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="published_issues"
    )
    published_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="closed_issues"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    # Embedding of the issue text, for finding similar past issues (pgvector).
    embedding = VectorField(dimensions=768, null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        _same_org(self, "project", self.project)
        if self.control_id is not None:
            _same_org(self, "control", self.control)
            if self.control.project_id != self.project_id:
                raise ValidationError({"control": "The control must belong to this project."})
        if self.control_test_id is not None:
            _same_org(self, "control_test", self.control_test)
            if self.control_test.control.project_id != self.project_id:
                raise ValidationError({"control_test": "The test must belong to this project."})
        if self.owner_id is not None:
            _same_org(self, "owner", self.owner)
        _check_rating(self.project, "severity", self.severity)
        super().save(*args, **kwargs)


class Action(CustomFieldsMixin, OrgScopedModel):
    """A task under an issue. Open, then Submitted by the owner, then Closed.
    A rejected submission goes back to Open with the auditor's reason."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        SUBMITTED = "SUBMITTED", "Submitted"
        CLOSED = "CLOSED", "Closed"

    issue = models.ForeignKey(Issue, on_delete=models.PROTECT, related_name="actions")
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="owned_actions")
    title = models.CharField(max_length=200)
    due_date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    submission_note = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    auditor_comment = models.TextField(blank=True)
    closed_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="closed_actions"
    )
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["due_date"]

    @property
    def is_overdue(self):
        return self.status != self.Status.CLOSED and self.due_date < timezone.localdate()

    def save(self, *args, **kwargs):
        _same_org(self, "issue", self.issue)
        _same_org(self, "owner", self.owner)
        super().save(*args, **kwargs)
