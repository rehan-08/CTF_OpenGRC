from core.models import Control, Organization, Project, User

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


def make_control(org, code, owner=None):
    project, _ = Project.objects.get_or_create(
        organization=org, name="FY2026 Audit", defaults={"fiscal_year": 2026}
    )
    return Control.objects.create(
        organization=org, project=project, code=code, title=f"Control {code}", owner=owner
    )
