"""Role rules (KAN-63). Every view that needs a role uses role_required."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from core.models import User

R = User.Role
ALL_ROLES = frozenset(R.values)
CAN_MANAGE_USERS = frozenset({R.ADMIN})
CAN_VIEW_ALL_CONTROLS = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR, R.VIEWER})
CAN_MANAGE_CONTROLS = frozenset({R.ADMIN, R.PROJECT_MANAGER})


def role_required(*allowed_roles):
    """Not signed in: redirect to login. Signed in with the wrong role: 403."""
    allowed = frozenset(allowed_roles)

    def decorator(view):
        @login_required
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.user.role not in allowed:
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def require_role(user, allowed_roles):
    """Call after the record has been found in the user's organization.

    Order matters: a record from another organization must answer 404 before the
    role is checked, so the role check never reveals that the record exists.
    """
    if user.role not in frozenset(allowed_roles):
        raise PermissionDenied
