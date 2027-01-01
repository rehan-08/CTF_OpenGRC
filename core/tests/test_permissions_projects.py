from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings

from core import membership_services
from core.models import Project, ProjectMember, User
from core.permission_table import ACTIONS, project_role_allows
from core.scoping import can_act_on_project, visible_projects
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import FAST_HASHERS, make_org, make_project, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ProjectVisibilityTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.manager = make_user(self.org, "marcus@kestrel.example", User.Role.PROJECT_MANAGER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.ap = make_project(self.org, "FY2026 AP audit")
        self.itgc = make_project(self.org, "FY2026 ITGC review")
        self.blue_project = make_project(self.blue, "Blue audit")
        ProjectMember.objects.create(organization=self.org, project=self.ap,
                                     user=self.auditor, role="AUDITOR")
        ProjectMember.objects.create(organization=self.org, project=self.ap,
                                     user=self.viewer, role="VIEWER")
        ProjectMember.objects.create(organization=self.org, project=self.ap,
                                     user=self.manager, role="MANAGER")

    def test_admin_sees_every_project_of_the_organization(self):
        self.assertEqual(set(visible_projects(self.admin)), {self.ap, self.itgc})

    def test_a_member_sees_only_the_projects_they_belong_to(self):
        self.assertEqual(set(visible_projects(self.auditor)), {self.ap})

    def test_a_non_member_sees_no_project(self):
        other = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        self.assertEqual(visible_projects(other).count(), 0)

    def test_another_organization_sees_none_of_these_projects(self):
        self.assertEqual(visible_projects(self.blue_admin).filter(pk=self.ap.pk).count(), 0)

    def test_a_viewer_can_read_but_not_edit_the_project(self):
        self.assertTrue(can_act_on_project(self.viewer, self.ap, "view_project"))
        self.assertFalse(can_act_on_project(self.viewer, self.ap, "edit_audit_records"))

    def test_only_a_manager_signs_as_reviewer(self):
        self.assertTrue(can_act_on_project(self.manager, self.ap, "sign_reviewer"))
        self.assertFalse(can_act_on_project(self.auditor, self.ap, "sign_reviewer"))

    def test_the_admin_can_act_on_any_project_for_view_and_membership(self):
        self.assertTrue(can_act_on_project(self.admin, self.itgc, "view_project"))
        self.assertTrue(can_act_on_project(self.admin, self.itgc, "manage_members"))

    def test_the_permission_table_is_read_from_one_place(self):
        self.assertFalse(project_role_allows("VIEWER", "publish_issue"))
        self.assertTrue(project_role_allows("MANAGER", "publish_issue"))
        self.assertEqual(ACTIONS["publish_issue"], {"MANAGER"})
        self.assertEqual(ACTIONS["sign_reviewer"], {"MANAGER"})
        self.assertEqual(ACTIONS["view_project"], {"MANAGER", "AUDITOR", "VIEWER"})


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class MembershipServiceTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.newcomer = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        self.blue_user = make_user(self.blue, "bh@blue.example", User.Role.AUDITOR)
        self.project = make_project(self.org)

    def test_admin_adds_a_member_and_it_is_audited(self):
        membership = membership_services.add_member(self.admin, project_pk=self.project.pk,
                                                    member=self.newcomer, role="AUDITOR")
        self.assertEqual(membership.role, "AUDITOR")

    def test_a_member_outside_the_organization_is_refused(self):
        with self.assertRaises(InvalidInput):
            membership_services.add_member(self.admin, project_pk=self.project.pk,
                                           member=self.blue_user, role="AUDITOR")

    def test_a_unknown_role_is_refused(self):
        with self.assertRaises(InvalidInput):
            membership_services.add_member(self.admin, project_pk=self.project.pk,
                                           member=self.newcomer, role="OWNER")

    def test_a_person_is_added_once(self):
        membership_services.add_member(self.admin, project_pk=self.project.pk,
                                       member=self.newcomer, role="AUDITOR")
        with self.assertRaises(Conflict):
            membership_services.add_member(self.admin, project_pk=self.project.pk,
                                           member=self.newcomer, role="VIEWER")

    def test_an_auditor_without_manager_role_cannot_add_members(self):
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.auditor, role="AUDITOR")
        with self.assertRaises(PermissionDenied):
            membership_services.add_member(self.auditor, project_pk=self.project.pk,
                                           member=self.newcomer, role="VIEWER")

    def test_another_organizations_project_is_404(self):
        blue_project = make_project(self.blue)
        with self.assertRaises(Http404):
            membership_services.add_member(self.admin, project_pk=blue_project.pk,
                                           member=self.newcomer, role="VIEWER")
