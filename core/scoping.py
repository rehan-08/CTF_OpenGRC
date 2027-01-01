"""The one place that decides which rows a user may see (T3, decision D4).

Views call scoped_queryset, get_scoped_or_404 or restore_scoped. They never call
Model.objects or Model.all_objects directly. core/tests/test_code_rules.py
enforces this. Per-project membership and business-user visibility come in T4.
"""
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404

from core.audit import record
from core.models import User


def _is_signed_in(user):
    return bool(user and user.is_authenticated and user.is_active and user.organization_id)


def _base(source, include_deleted):
    if isinstance(source, QuerySet):
        return source
    return source.all_objects.all() if include_deleted else source.objects.all()


def scoped_queryset(source, user, include_deleted=False):
    """Rows of the user's own organization. Anonymous or inactive users get nothing."""
    queryset = _base(source, include_deleted)
    if not _is_signed_in(user):
        return queryset.none()
    return queryset.filter(organization_id=user.organization_id)


def get_scoped_or_404(source, user, include_deleted=False, **lookup):
    """Missing, deleted or another organization's record: 404, never 403."""
    return get_object_or_404(scoped_queryset(source, user, include_deleted), **lookup)


def restore_scoped(instance, user):
    """Restore a soft-deleted record. Admins only, inside their own organization."""
    if not _is_signed_in(user) or instance.organization_id != user.organization_id:
        raise Http404("Not found")
    if user.role != User.Role.ADMIN:
        raise PermissionDenied
    instance.restore()
    record("record.restored", actor=user, organization=user.organization, target=instance)
    return instance


def visible_projects(user):
    """Projects this user may see (architecture 6.2): admins see all of their
    organization's projects; everyone else sees only projects they belong to."""
    from core.models import Project, ProjectMember
    from core.permission_table import SEE_ALL_PROJECTS

    base = scoped_queryset(Project, user)
    if not _is_signed_in(user):
        return base.none()
    if user.role in SEE_ALL_PROJECTS:
        return base
    member_of = scoped_queryset(ProjectMember, user).filter(user=user).values("project_id")
    return base.filter(pk__in=member_of)


def project_role(user, project):
    """This user's project role, or None if they are not a member."""
    from core.models import ProjectMember
    membership = scoped_queryset(ProjectMember, user).filter(user=user, project=project).first()
    return membership.role if membership else None


def can_act_on_project(user, project, action):
    """True if the user may do this action on this project.

    Admins act as manager on every project of their organization (architecture 8.1).
    Everyone else needs a membership whose project role allows the action.
    """
    from core.models import User
    from core.permission_table import project_role_allows
    if not _is_signed_in(user) or project.organization_id != user.organization_id:
        return False
    if user.role == User.Role.ADMIN:
        return True
    role = project_role(user, project)
    return role is not None and project_role_allows(role, action)


def scoped_for_project(queryset, user, project_path):
    """Keep only records whose project the user may see (T4). Business users are not
    project members: their own views and services apply the owner rule."""
    from core.models import User
    if not _is_signed_in(user):
        return queryset.none()
    if user.role == User.Role.BUSINESS_USER or project_path is None:
        return queryset
    return queryset.filter(**{f"{project_path}__in": visible_projects(user)})


def organization_queryset(model, organization_id):
    """Live rows of one organization, for a verified machine caller with no user.

    Used only after a signed request has been verified (integrations). It is still
    the only place that filters by organization outside scoped_queryset (D4).
    """
    return model.objects.filter(organization_id=organization_id)
