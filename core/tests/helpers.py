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


def make_control(org, code, owner=None):
    return Control.objects.create(
        organization=org,
        project=make_project(org),
        code=code,
        title=f"Control {code}",
        owner=owner,
    )
