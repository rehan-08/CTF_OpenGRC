from audit.models import Action, Issue
from core.models import Control, Organization, Project, ProjectType, User

FAST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
PASSWORD = "correct-horse-battery-1"


def make_org(slug):
    return Organization.objects.create(name=slug.title(), slug=slug)


def make_user(org, email, role, active=True):
    return User.objects.create_user(
        username=email,
        email=email,
        password=PASSWORD,
        organization=org,
        role=role,
        is_active=active,
    )


def make_project_type(org, code="audit", scale=None, rounds=None):
    project_type, _ = ProjectType.objects.get_or_create(
        organization=org,
        code=code,
        defaults={
            "name": code.title(),
            "rating_scale": scale or ["Low", "Medium", "High", "Critical"],
            "testing_rounds": rounds or ["Round 1", "Round 2"],
        },
    )
    return project_type


def make_project(org, name="FY2026 Audit"):
    project, _ = Project.objects.get_or_create(
        organization=org,
        name=name,
        defaults={"fiscal_year": 2026, "project_type": make_project_type(org)},
    )
    return project


def make_new_project(org, name):
    """A second, distinct project in the same organization. Use this when a test needs
    two projects; make_project returns the same one for the same name."""
    return Project.objects.create(
        organization=org,
        name=name,
        fiscal_year=2026,
        project_type=make_project_type(org),
    )


def make_control(org, code, owner=None):
    return Control.objects.create(
        organization=org,
        project=make_project(org),
        code=code,
        title=f"Control {code}",
        owner=owner,
    )


def make_issue(org, title="Test issue", severity="High", project=None, control=None):
    project = project or make_project(org)
    return Issue.objects.create(
        organization=org, project=project, control=control, title=title, severity=severity,
    )


def make_action(*, organization, owner, title, due_date, status="OPEN", issue=None):
    issue = issue or make_issue(organization)
    return Action.objects.create(
        organization=organization, issue=issue, owner=owner,
        title=title, due_date=due_date, status=status,
    )


def run_queued(name, *args, **kwargs):
    """Run a django-q task inline. Used by tests that check what the task sends."""
    import importlib

    module_name, func_name = name.rsplit(".", 1)
    return getattr(importlib.import_module(module_name), func_name)(*args, **kwargs)


def join_project(user, project, role="AUDITOR"):
    """Make a user a member of a project. Tests that expect a user to see a project's
    controls or evidence must call this; outsider tests must not."""
    from core.models import ProjectMember
    return ProjectMember.objects.get_or_create(
        organization=user.organization, project=project, user=user,
        defaults={"role": role},
    )[0]
