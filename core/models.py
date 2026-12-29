"""Shared models (KAN-59, KAN-62, KAN-63). Every business model is scoped to an organization."""
import uuid

from django.contrib.auth.models import AbstractUser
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
    # Lockout (KAN-62): 5 failures within 15 minutes lock the account for 15 minutes.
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

    objects = LiveManager()
    all_objects = AllRowsManager()

    class Meta:
        abstract = True

    def soft_delete(self):
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at", "updated_at"])

    def restore(self):
        self.deleted_at = None
        self.save(update_fields=["deleted_at", "updated_at"])


class Project(OrgScopedModel):
    class ProjectType(models.TextChoices):
        AUDIT = "audit", "Audit"
        RISK = "risk", "Risk assessment"

    name = models.CharField(max_length=200)
    project_type = models.CharField(max_length=20, choices=ProjectType.choices, default=ProjectType.AUDIT)
    fiscal_year = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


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
            models.UniqueConstraint(
                fields=["organization", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_live_control_code_per_org",
            ),
        ]

    def __str__(self):
        return f"{self.code} {self.title}"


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


class Action(OrgScopedModel):
    """An action assigned to an owner. Drives the reminder emails (KAN-61)."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        DONE = "DONE", "Done"

    control = models.ForeignKey(
        Control, on_delete=models.PROTECT, null=True, blank=True, related_name="actions"
    )
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="owned_actions")
    title = models.CharField(max_length=200)
    due_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)

    class Meta:
        ordering = ["due_date"]
