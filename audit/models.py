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
    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        REMEDIATED = "REMEDIATED", "Remediated"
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
    severity = models.CharField(max_length=50)  # must be on the project type's rating scale
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    owner = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="owned_issues"
    )
    due_date = models.DateField(null=True, blank=True)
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
    """An action belongs to an Issue (mentor review). Drives the reminder emails (KAN-61)."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        DONE = "DONE", "Done"

    issue = models.ForeignKey(Issue, on_delete=models.PROTECT, related_name="actions")
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="owned_actions")
    title = models.CharField(max_length=200)
    due_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)

    class Meta:
        ordering = ["due_date"]

    def save(self, *args, **kwargs):
        _same_org(self, "issue", self.issue)
        _same_org(self, "owner", self.owner)
        super().save(*args, **kwargs)
