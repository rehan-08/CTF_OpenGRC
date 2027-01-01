from django.db import models
from django.utils import timezone

from core.models import OrgScopedModel, User


class ApiClient(OrgScopedModel):
    """A third-party system that calls /integrations/ with a signed request.
    The secret is stored encrypted: the server must recompute each signature."""
    name = models.CharField(max_length=120)
    client_id = models.CharField(max_length=40, unique=True)
    secret_enc = models.TextField()
    previous_secret_enc = models.TextField(blank=True)
    previous_expires_at = models.DateTimeField(null=True, blank=True)
    scope = models.CharField(max_length=60, default="controls:read")
    disabled_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="api_clients_made")

    class Meta:
        ordering = ["name"]
