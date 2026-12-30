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
