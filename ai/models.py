"""AI execution log (KAN-73). One row per AI call, scoped to an organization.

A row is written when a call finishes, whatever its result. Only the person's
response to the suggestion (accepted, edited, discarded) changes afterwards,
through ai.runs.record_user_action. Rows are never deleted, except by
seed_demo when it rebuilds the demo organizations.
"""
import uuid

from django.db import models

from core.models import Organization, OrgQuerySet, User


class AIExecutionQuerySet(OrgQuerySet):
    def delete(self):
        raise PermissionError("AI execution rows are a log and are never deleted.")

    def purge_demo_rows(self):
        """Only for seed_demo, which rebuilds the demo organizations from scratch."""
        return super().delete()


class AIExecution(models.Model):
    class Feature(models.TextChoices):
        RISK_CONTROL_DRAFTER = "risk_control_drafter", "Risk and control drafter"
        TEST_STEP_DRAFTER = "test_step_drafter", "Test step drafter"
        EVIDENCE_CHECKER = "evidence_checker", "Evidence checker"
        ISSUE_WRITER = "issue_writer", "Issue writer"
        ACTION_CHECKER = "action_checker", "Action checker"
        REPORT_SUMMARY = "report_summary", "Report summary writer"
        SIMILAR_ISSUES = "similar_issues", "Similar past issues"

    class Result(models.TextChoices):
        OK = "OK", "OK"
        FAILED = "FAILED", "Failed"
        RATE_LIMITED = "RATE_LIMITED", "Rate-limited"
        INVALID_REPLY = "INVALID_REPLY", "Invalid reply"

    class UserAction(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        EDITED = "EDITED", "Edited"
        DISCARDED = "DISCARDED", "Discarded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    feature = models.CharField(max_length=40, choices=Feature.choices)
    # The record the call was about, for example ("control", <uuid>).
    record_type = models.CharField(max_length=40)
    record_id = models.UUIDField(null=True, blank=True)
    model = models.CharField(max_length=100)
    prompt_version = models.CharField(max_length=50, blank=True)
    input_tokens = models.PositiveIntegerField(null=True, blank=True)
    output_tokens = models.PositiveIntegerField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    result = models.CharField(max_length=20, choices=Result.choices)
    error_code = models.CharField(max_length=50, blank=True)
    raw_output = models.TextField(blank=True)
    user_action = models.CharField(
        max_length=20, choices=UserAction.choices, default=UserAction.PENDING
    )
    action_at = models.DateTimeField(null=True, blank=True)
    # Who accepted, edited or discarded the suggestion.
    action_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="ai_actions"
    )
    # Who started the call. Empty only for system jobs with no person behind them.
    user = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="ai_executions"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = AIExecutionQuerySet.as_manager()

    class Meta:
        db_table = "ai_execution"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "created_at"], name="ai_exec_org_created"),
            models.Index(fields=["record_type", "record_id"], name="ai_exec_record"),
            models.Index(fields=["feature", "result"], name="ai_exec_feature_result"),
        ]

    def __str__(self):
        return f"{self.feature} {self.result} {self.created_at:%Y-%m-%d %H:%M}"

    def delete(self, *args, **kwargs):
        raise PermissionError("AI execution rows are a log and are never deleted.")
