"""The one place that says who may do what (architecture section 8.2).

PROVISIONAL: written from the architecture document, not the spec PDF. Check every
row against the spec's permission table before the ticket moves to review. To
change a rule, change it here; the views and services read this table.
"""
from core.models import User

R = User.Role

# Organization roles that see every project of their organization.
SEE_ALL_PROJECTS = frozenset({R.ADMIN})

# Project roles (ProjectMember.role): what a project member may do.
PROJECT_ROLES = ("MANAGER", "AUDITOR", "VIEWER")

ACTIONS = {
    "view_project":        {"MANAGER", "AUDITOR", "VIEWER"},
    "edit_project":        {"MANAGER"},
    "manage_members":      {"MANAGER"},
    "edit_audit_records":  {"MANAGER", "AUDITOR"},
    "test_and_sign_prep":  {"MANAGER", "AUDITOR"},
    "sign_reviewer":       {"MANAGER"},
    "publish_issue":       {"MANAGER"},
    "close_issue":         {"MANAGER", "AUDITOR"},
    "export_reports":      {"MANAGER", "AUDITOR", "VIEWER"},
}


def project_role_allows(project_role, action):
    return project_role in ACTIONS.get(action, frozenset())
