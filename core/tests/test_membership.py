from django.test import TestCase, override_settings
from django.urls import reverse

from core import membership_services as services
from core.models import ProjectMember, User
from core.services.errors import Conflict
from core.tests.helpers import FAST_HASHERS, make_org, make_project, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class MembershipPageTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.newcomer = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.org)
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.viewer, role="VIEWER")
        self.page = reverse("project_members", args=[self.project.pk])

    def test_admin_sees_the_member_list(self):
        self.client.force_login(self.admin)
        r = self.client.get(self.page)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "ben@kestrel.example")

    def test_admin_adds_a_member_through_the_form(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("project_member_add", args=[self.project.pk]),
                             {"user": self.newcomer.pk, "role": "AUDITOR"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(ProjectMember.objects.filter(project=self.project, user=self.newcomer).exists())

    def test_a_viewer_member_sees_the_list_but_no_add_form(self):
        self.client.force_login(self.viewer)
        r = self.client.get(self.page)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'name="role"')

    def test_a_viewer_cannot_add_a_member(self):
        self.client.force_login(self.viewer)
        r = self.client.post(reverse("project_member_add", args=[self.project.pk]),
                             {"user": self.newcomer.pk, "role": "AUDITOR"})
        self.assertEqual(r.status_code, 403)

    def test_a_non_member_gets_404_on_the_members_page(self):
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(self.page).status_code, 404)

    def test_another_organization_gets_404(self):
        self.client.force_login(self.blue_admin)
        self.assertEqual(self.client.get(self.page).status_code, 404)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class MembershipRuleTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.newcomer = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        self.project = make_project(self.org)

    def manager(self, person):
        return ProjectMember.objects.create(organization=self.org, project=self.project,
                                            user=person, role="MANAGER")

    def test_the_last_manager_cannot_be_removed(self):
        only = self.manager(self.newcomer)
        with self.assertRaises(Conflict):
            services.remove_member(self.admin, project_pk=self.project.pk, membership_pk=only.pk)
        only.refresh_from_db()
        self.assertIsNone(only.deleted_at)

    def test_a_manager_can_be_removed_while_another_manager_remains(self):
        first = self.manager(self.newcomer)
        self.manager(self.auditor)
        services.remove_member(self.admin, project_pk=self.project.pk, membership_pk=first.pk)
        first.refresh_from_db()
        self.assertIsNotNone(first.deleted_at)

    def test_a_removal_is_audited(self):
        from core.models import AuditEvent
        membership = ProjectMember.objects.create(organization=self.org, project=self.project,
                                                  user=self.newcomer, role="AUDITOR")
        services.remove_member(self.admin, project_pk=self.project.pk, membership_pk=membership.pk)
        self.assertTrue(AuditEvent.objects.filter(action="project_member.removed").exists())
