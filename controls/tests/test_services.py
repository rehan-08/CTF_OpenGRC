from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse

from controls import services
from core.models import AuditEvent, User
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_project, make_user, join_project


@override_settings(PASSWORD_HASHERS=FAST_HASHERS, AI_ENABLED=False)
class ControlServiceTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other_owner = make_user(self.kestrel, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.kestrel)
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.other_control = make_control(self.kestrel, "P2P-04", owner=self.other_owner)
        self.blue_control = make_control(self.blue, "BH-1")
        join_project(self.auditor, make_project(self.kestrel))

    def version(self, control):
        control.refresh_from_db()
        return str(control.version)

    # Visibility

    def test_business_user_lists_only_their_own_controls(self):
        self.assertEqual({c.code for c in services.list_controls(self.owner)}, {"P2P-02"})

    def test_auditor_lists_every_control_in_their_organization(self):
        self.assertEqual({c.code for c in services.list_controls(self.auditor)}, {"P2P-02", "P2P-04"})

    def test_business_user_gets_404_on_another_owners_control(self):
        with self.assertRaises(Http404):
            services.get_control(self.owner, self.other_control.pk)

    def test_another_organizations_control_is_404_for_every_role(self):
        for user in (self.admin, self.auditor, self.viewer, self.owner):
            with self.subTest(user=user.email):
                with self.assertRaises(Http404):
                    services.get_control(user, self.blue_control.pk)
        with self.assertRaises(Http404):
            services.get_control(self.blue_admin, self.control.pk)

    # Create

    def test_auditor_creates_a_control_and_it_is_audited(self):
        control = services.create_control(self.auditor, project=self.project, code="ITGC-01",
                                          title="Access reviews", owner=self.owner)
        self.assertEqual(control.organization, self.kestrel)
        self.assertTrue(AuditEvent.objects.filter(action="control.created",
                                                  target_id=str(control.pk)).exists())

    def test_viewer_and_business_user_cannot_create(self):
        for user in (self.viewer, self.owner):
            with self.subTest(user=user.email), self.assertRaises(PermissionDenied):
                services.create_control(user, project=self.project, code="X-1", title="t")

    def test_project_from_another_organization_is_404(self):
        with self.assertRaises(Http404):
            services.create_control(self.auditor, project=make_project(self.blue),
                                    code="X-1", title="t")

    def test_owner_from_another_organization_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.create_control(self.auditor, project=self.project, code="X-1",
                                    title="t", owner=self.blue_admin)

    def test_duplicate_code_in_one_project_is_a_conflict(self):
        with self.assertRaises(Conflict):
            services.create_control(self.auditor, project=self.project, code="P2P-02", title="dup")

    # Update

    def test_stale_version_is_a_conflict_and_nothing_changes(self):
        with self.assertRaises(Conflict):
            services.update_control(self.auditor, self.control.pk,
                                    expected_version="999999", title="Changed")
        self.control.refresh_from_db()
        self.assertEqual(self.control.title, "Control P2P-02")

    def test_missing_version_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.update_control(self.auditor, self.control.pk, expected_version="", title="x")

    def test_current_version_saves_and_is_audited(self):
        services.update_control(self.auditor, self.control.pk,
                                expected_version=self.version(self.control),
                                title="Bank changes, callback verified")
        self.control.refresh_from_db()
        self.assertEqual(self.control.title, "Bank changes, callback verified")
        self.assertTrue(AuditEvent.objects.filter(action="control.updated").exists())

    def test_business_user_cannot_update_even_their_own_control(self):
        with self.assertRaises(PermissionDenied):
            services.update_control(self.owner, self.control.pk,
                                    expected_version=self.version(self.control), title="x")

    def test_viewer_cannot_update(self):
        join_project(self.viewer, self.project, role="VIEWER")
        with self.assertRaises(PermissionDenied):
            services.update_control(self.viewer, self.control.pk,
                                    expected_version=self.version(self.control), title="x")

    def test_project_cannot_be_moved_through_an_update(self):
        with self.assertRaises(InvalidInput):
            services.update_control(self.auditor, self.control.pk,
                                    expected_version=self.version(self.control),
                                    project=make_project(self.kestrel, "Another audit"))


@override_settings(PASSWORD_HASHERS=FAST_HASHERS, AI_ENABLED=False)
class ControlPageTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other_owner = make_user(self.kestrel, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.other_control = make_control(self.kestrel, "P2P-04", owner=self.other_owner)
        join_project(self.auditor, make_project(self.kestrel))

    def test_create_page_is_forbidden_for_a_viewer(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("controls:create")).status_code, 403)

    def test_auditor_creates_a_control_through_the_form(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("controls:create"), {
            "project": make_project(self.kestrel).pk, "code": "ITGC-02",
            "title": "Leaver access", "owner": self.owner.pk, "expected_version": "",
        })
        self.assertEqual(r.status_code, 302)

    def test_edit_with_a_stale_version_shows_the_conflict(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("controls:edit", args=[self.control.pk]), {
            "code": "P2P-02", "title": "Changed", "owner": self.owner.pk,
            "expected_version": "999999",
        })
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "changed by someone else")

    def test_business_owner_gets_403_on_the_edit_page_for_their_own_control(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("controls:edit", args=[self.control.pk])).status_code, 403)

    def test_business_user_gets_404_on_the_edit_page_for_another_owners_control(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("controls:edit", args=[self.other_control.pk])).status_code, 404)

    def test_control_pages_work_with_ai_switched_off(self):
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(reverse("controls:list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("controls:detail", args=[self.control.pk])).status_code, 200)

    def test_django_admin_lives_under_its_own_prefix(self):
        self.assertEqual(reverse("admin:index"), "/django-admin/")
