"""Run a data check on uploaded files for one project (architecture section 12.3).

Lookup first (404 for a project the user cannot see). Anyone who can view the project
may run a check. The run is audited with counts only, never the row data.
"""
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from core.audit import record
from core.scoping import can_act_on_project, visible_projects
from datachecks import checks


def run_check_for_project(user, *, project_pk, check_key, uploads, approval_limit=None, as_of=None):
    project = get_object_or_404(visible_projects(user), pk=project_pk)
    if not can_act_on_project(user, project, "view_project"):
        raise PermissionDenied
    if check_key not in checks.REQUIRED:
        raise checks.DataError(f"Unknown check '{check_key}'.")
    files = {}
    for name, columns in checks.REQUIRED[check_key].items():
        if name not in uploads:
            raise checks.DataError(f"Upload the {name} file for this check.")
        files[name] = checks.parse_csv(uploads[name], columns)
    flags = checks.run_check(check_key, files, approval_limit=approval_limit, as_of=as_of)
    record("datacheck.run", actor=user, organization=user.organization, target=project,
           check=check_key, flags=len(flags))
    return flags
