"""Add and remove project members (T4).

Lookup first: a project the user cannot see is 404. Then the manage right (403).
Then the rules below (400, 409). Every change is audited.

Rules:
- Only a project manager or an admin adds or removes members.
- A person is a member of a project once, with one role.
- The person must be an active user of the same organization.
- A project keeps at least one manager.
"""
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from core.audit import record
from core.models import ProjectMember
from core.scoping import can_act_on_project, scoped_queryset, visible_projects
from core.services.errors import Conflict, InvalidInput


def _project_for(user, project_pk):
    # A project the user cannot see is 404, the same answer as a project that does not exist.
    return get_object_or_404(visible_projects(user), pk=project_pk)


def _require_manage(user, project):
    if not can_act_on_project(user, project, "manage_members"):
        raise PermissionDenied


def add_member(user, *, project_pk, member, role):
    project = _project_for(user, project_pk)
    _require_manage(user, project)
    if role not in ProjectMember.Role.values:
        raise InvalidInput("Choose Manager, Auditor or Viewer.")
    if member.organization_id != user.organization_id or not member.is_active:
        raise InvalidInput("The person must be an active user in this organization.")
    try:
        with transaction.atomic():
            membership = ProjectMember(organization=user.organization, project=project,
                                       user=member, role=role)
            membership.save()
            record("project_member.added", actor=user, organization=user.organization,
                   target=membership, role=role)
    except IntegrityError as error:
        raise Conflict("This person is already a member of this project.") from error
    return membership


def remove_member(user, *, project_pk, membership_pk):
    project = _project_for(user, project_pk)
    _require_manage(user, project)
    membership = get_object_or_404(
        scoped_queryset(ProjectMember, user).filter(project=project), pk=membership_pk)
    with transaction.atomic():
        if membership.role == ProjectMember.Role.MANAGER:
            managers = scoped_queryset(ProjectMember, user).filter(
                project=project, role=ProjectMember.Role.MANAGER).count()
            if managers <= 1:
                raise Conflict("A project keeps at least one manager. Add another manager first.")
        membership.deleted_at = timezone.now()
        membership.save()
        record("project_member.removed", actor=user, organization=user.organization,
               target=membership)
    return membership
