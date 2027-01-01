from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.models import Control, Evidence, Project, User
from core.tests.helpers import make_control, make_org, make_project, make_project_type, make_user


class ProjectTypeTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.other = make_org("blue-heron")
        self.pt = make_project_type(self.org, scale=["Low", "High"], rounds=["Round 1"])

    def test_empty_rating_scale_is_rejected(self):
        self.pt.rating_scale = []
        with self.assertRaises(ValidationError):
            self.pt.full_clean()

    def test_duplicate_round_names_are_rejected(self):
        self.pt.testing_rounds = ["Round 1", "round 1"]
        with self.assertRaises(ValidationError):
            self.pt.full_clean()

    def test_editing_the_rating_scale_changes_what_is_accepted(self):
        self.assertFalse(self.pt.allows_rating("Medium"))
        self.pt.rating_scale = ["Low", "Medium", "High"]
        self.pt.save()
        self.pt.refresh_from_db()
        self.assertTrue(self.pt.allows_rating("Medium"))

    def test_project_cannot_use_another_organizations_type(self):
        with self.assertRaises(ValueError):
            Project.objects.create(organization=self.other, name="X",
                                   project_type=self.pt, fiscal_year=2026)

    def test_control_must_belong_to_its_projects_organization(self):
        project = make_project(self.org)
        with self.assertRaises(ValueError):
            Control.objects.create(organization=self.other, project=project, code="X-1", title="t")

    def test_same_control_code_is_allowed_in_different_projects(self):
        p1 = make_project(self.org, "FY2026 Audit")
        p2 = make_project(self.org, "FY2027 Audit")
        Control.objects.create(organization=self.org, project=p1, code="P2P-01", title="a")
        Control.objects.create(organization=self.org, project=p2, code="P2P-01", title="b")
        self.assertEqual(Control.objects.for_org(self.org).filter(code="P2P-01").count(), 2)

    def test_same_control_code_twice_in_one_project_is_rejected(self):
        project = make_project(self.org)
        Control.objects.create(organization=self.org, project=project, code="P2P-01", title="a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Control.objects.create(organization=self.org, project=project, code="P2P-01", title="b")

    def test_same_file_twice_on_one_control_is_rejected_by_the_database(self):
        owner = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        control = make_control(self.org, "P2P-02")
        kwargs = dict(organization=self.org, control=control, uploaded_by=owner,
                      original_filename="a.csv", sha256="a" * 64, size_bytes=10)
        Evidence.objects.create(**kwargs)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Evidence.objects.create(**kwargs)
