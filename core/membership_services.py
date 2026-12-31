"""Add, change and remove project members. Admins and project managers only.
Lookup first (404), then role (403), then the rules (400, 409)."""
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404

from core.audit import record
from core.models import Project, ProjectMember, User
from core.permission_table import ACTIONS
from core.scoping import get_scoped_or_404, project_role
from core.services.errors import Conflict, InvalidInput


def _can_manage(user, project):
    if user.role == User.Role.ADMIN:
        return True
    return project_role(user, project) == "MANAGER" and "MANAGER" in ACTIONS["manage_members"]


def add_member(user, *, project_pk, member, role):
    project = get_scoped_or_404(Project, user, pk=project_pk)
    if not _can_manage(user, project):
        raise PermissionDenied
    if role not in ProjectMember.Role.values:
        raise InvalidInput("Choose Manager, Auditor or Viewer.")
    if member.organization_id != user.organization_id or not member.is_active:
        raise InvalidInput("The member must be an active user in this organization.")
    try:
        with transaction.atomic():
            membership = ProjectMember(project=project, user=member, role=role,
                                       organization=user.organization)
            membership.save()
            record("project_member.added", actor=user, organization=user.organization,
                   target=membership, role=role)
    except IntegrityError as error:
        raise Conflict("This user is already a member of this project.") from error
    return membership


def remove_member(user, *, project_pk, membership_pk):
    project = get_scoped_or_404(Project, user, pk=project_pk)
    if not _can_manage(user, project):
        raise PermissionDenied
    membership = get_object_or_404(
        ProjectMember.objects.filter(organization=user.organization, project=project),
        pk=membership_pk)
    with transaction.atomic():
        membership.deleted_at = __import__("django.utils.timezone", fromlist=["now"]).now()
        membership.save()
        record("project_member.removed", actor=user, organization=user.organization, target=membership)
