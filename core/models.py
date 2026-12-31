"""Shared models (KAN-59, KAN-62, KAN-63, KAN-69). Every business model is scoped to an organization."""
import uuid

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Organization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=100, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        PROJECT_MANAGER = "project_manager", "Project Manager"
        AUDITOR = "auditor", "Auditor"
        VIEWER = "viewer", "Viewer"
        BUSINESS_USER = "business_user", "Business User"

    email = models.EmailField(unique=True)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="users")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.BUSINESS_USER)
    failed_login_count = models.PositiveSmallIntegerField(default=0)
    first_failed_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)

    def is_locked(self, now=None):
        now = now or timezone.now()
        return self.locked_until is not None and self.locked_until > now


class OrgQuerySet(models.QuerySet):
    def for_org(self, organization):
        """Rows of one organization only. Refuses to run without one."""
        if organization is None:
            raise ValueError("for_org() needs an organization; unscoped queries are refused.")
        return self.filter(organization_id=organization.pk)

    def live(self):
        return self.filter(deleted_at__isnull=True)

    def deleted(self):
        return self.filter(deleted_at__isnull=False)


class LiveManager(models.Manager.from_queryset(OrgQuerySet)):
    """Default manager. Hides soft-deleted rows."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class AllRowsManager(models.Manager.from_queryset(OrgQuerySet)):
    """Includes soft-deleted rows. Used for restore and by the seed command."""


class OrgScopedModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    version = models.PositiveIntegerField(default=1)

    objects = LiveManager()
    all_objects = AllRowsManager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            # Bump on every update. Concurrent edits compare this number.
            type(self).all_objects.filter(pk=self.pk).update(version=models.F("version") + 1)
            self.version = type(self).all_objects.values_list("version", flat=True).get(pk=self.pk)
        super().save(*args, **kwargs)

    def soft_delete(self):
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at", "updated_at"])

    def restore(self):
        self.deleted_at = None
        self.save(update_fields=["deleted_at", "updated_at"])


class CustomFieldsMixin(models.Model):
    """Answers to the custom fields defined on the project type (KAN-59)."""

    custom_values = models.JSONField(default=dict, blank=True)

    class Meta:
        abstract = True


class ProjectType(OrgScopedModel):
    """Editable project type (KAN-59). Owned by one organization. Sets the labels,
    rating scale and testing rounds that the project's screens use."""

    name = models.CharField(max_length=100)
    code = models.SlugField(max_length=50)
    control_label = models.CharField(max_length=50, default="Control")
    rating_scale = models.JSONField(
        default=list, help_text='Ratings, for example ["Low", "Medium", "High"]'
    )
    testing_rounds = models.JSONField(
        default=list, help_text='Testing rounds, for example ["Round 1", "Round 2"]'
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_project_type_code",
            ),
        ]

    labels = models.JSONField(
        default=dict, blank=True,
        help_text='Names per record type, for example {"risk": "Hazard"}',
    )
    custom_fields = models.JSONField(
        default=list, blank=True,
        help_text="Custom field definitions (see core/custom_fields.py).",
    )

    DEFAULT_LABELS = {
        "objective": "Objective", "risk": "Risk", "control": "Control",
        "control_test": "Control test", "sample": "Sample",
        "issue": "Issue", "action": "Action",
    }

    def label(self, key):
        if key == "control":
            return (self.labels or {}).get(key) or self.control_label
        return (self.labels or {}).get(key) or self.DEFAULT_LABELS.get(key, key)

    def __str__(self):
        return self.name

    def clean(self):
        errors = {}
        for field in ("rating_scale", "testing_rounds"):
            values = getattr(self, field)
            if not isinstance(values, list) or not values or not all(
                isinstance(v, str) and v.strip() for v in values
            ):
                errors[field] = 'Enter a non-empty list of names, for example ["A", "B"].'
                continue
            cleaned = [v.strip() for v in values]
            if len({v.lower() for v in cleaned}) != len(cleaned):
                errors[field] = "Names must be unique."
                continue
            setattr(self, field, cleaned)
        if errors:
            raise ValidationError(errors)

    def allows_rating(self, value):
        return value in self.rating_scale

    def allows_round(self, value):
        return value in self.testing_rounds


class Project(OrgScopedModel):
    name = models.CharField(max_length=200)
    project_type = models.ForeignKey(ProjectType, on_delete=models.PROTECT, related_name="projects")
    fiscal_year = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.project_type.organization_id != self.organization_id:
            raise ValueError("A project type must belong to the same organization as the project.")
        super().save(*args, **kwargs)


class Control(OrgScopedModel):
    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    code = models.CharField(max_length=20)
    title = models.CharField(max_length=200)
    owner = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="owned_controls"
    )

    class Meta:
        ordering = ["code"]
        constraints = [
            # Codes are unique per project, so next year's audit can reuse P2P-01.
            models.UniqueConstraint(
                fields=["project", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_control_code_per_project",
            ),
        ]

    def __str__(self):
        return f"{self.code} {self.title}"

    def save(self, *args, **kwargs):
        if self.project.organization_id != self.organization_id:
            raise ValueError("A control must belong to the same organization as its project.")
        super().save(*args, **kwargs)


class Evidence(OrgScopedModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending check"
        CLEAN = "CLEAN", "Clean"
        REJECTED = "REJECTED", "Rejected"

    control = models.ForeignKey(Control, on_delete=models.PROTECT, related_name="evidence")
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="evidence_uploads")
    file = models.FileField(upload_to="evidence")
    original_filename = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    size_bytes = models.PositiveBigIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    detected_type = models.CharField(max_length=10, blank=True)
    type_mismatch = models.BooleanField(default=False)
    extracted_text = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # The same file cannot be stored twice on one control (database backstop).
            models.UniqueConstraint(
                fields=["control", "sha256"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_evidence_hash_per_control",
            ),
        ]


class Invite(OrgScopedModel):
    """Admin invite (KAN-62). Only the SHA-256 hash of the link token is stored."""

    email = models.EmailField(max_length=254)
    role = models.CharField(max_length=20, choices=User.Role.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="invites_sent")
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def is_usable(self, now=None):
        now = now or timezone.now()
        return self.accepted_at is None and self.expires_at > now


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionError("Audit events are append-only.")

    def delete(self):
        raise PermissionError("Audit events are append-only.")


class AuditEvent(models.Model):
    """Append-only security record. The application never edits or deletes it.

    No foreign keys on purpose: demo or deleted data must not erase history.
    Keep personal data out of details (see core/audit.py).
    """

    organization_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    action = models.CharField(max_length=60)
    target_type = models.CharField(max_length=40, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    details = models.JSONField(default=dict)

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        ordering = ["-occurred_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Audit events are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit events are append-only.")


class ProjectMember(OrgScopedModel):
    """A user's role on one project (architecture section 8.1). One role per project."""

    class Role(models.TextChoices):
        MANAGER = "MANAGER", "Manager"
        AUDITOR = "AUDITOR", "Auditor"
        VIEWER = "VIEWER", "Viewer"

    project = models.ForeignKey("Project", on_delete=models.PROTECT, related_name="members")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="project_memberships")
    role = models.CharField(max_length=20, choices=Role.choices)

    class Meta:
        ordering = ["project__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user"],
                condition=models.Q(deleted_at__isnull=True),
                name="uniq_live_member_per_project",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.project.organization_id != self.organization_id:
            raise ValueError("The project belongs to another organization.")
        if self.user.organization_id != self.organization_id:
            raise ValueError("The user belongs to another organization.")
        super().save(*args, **kwargs)
