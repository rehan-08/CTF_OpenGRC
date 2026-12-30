from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase

from core.models import AuditEvent, Control, User
from core.scoping import get_scoped_or_404, restore_scoped, scoped_queryset
from core.tests.helpers import make_control, make_org, make_user


class ScopedQuerysetTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.k = make_control(self.kestrel, "P2P-02")
        self.b = make_control(self.blue, "BH-1")

    def test_only_the_users_own_organization_is_visible(self):
        self.assertEqual(list(scoped_queryset(Control, self.admin)), [self.k])

    def test_anonymous_user_sees_nothing(self):
        self.assertFalse(scoped_queryset(Control, AnonymousUser()).exists())

    def test_inactive_user_sees_nothing(self):
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        self.assertFalse(scoped_queryset(Control, self.admin).exists())

    def test_deleted_rows_are_hidden_unless_asked_for(self):
        self.k.soft_delete()
        self.assertFalse(scoped_queryset(Control, self.admin).exists())
        self.assertEqual(list(scoped_queryset(Control, self.admin, include_deleted=True)), [self.k])

    def test_an_existing_queryset_is_scoped_too(self):
        qs = Control.objects.filter(code="P2P-02")
        self.assertEqual(list(scoped_queryset(qs, self.admin)), [self.k])

    def test_another_organizations_record_is_404(self):
        with self.assertRaises(Http404):
            get_scoped_or_404(Control, self.admin, pk=self.b.pk)


class RestoreTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.control = make_control(self.kestrel, "P2P-02")
        self.control.soft_delete()

    def deleted(self, user):
        return get_scoped_or_404(Control, user, include_deleted=True, pk=self.control.pk)

    def test_admin_restores_inside_their_organization_and_it_is_audited(self):
        restored = restore_scoped(self.deleted(self.admin), self.admin)
        self.assertIsNone(restored.deleted_at)
        self.assertTrue(AuditEvent.objects.filter(action="record.restored").exists())

    def test_non_admin_in_the_same_organization_is_forbidden(self):
        with self.assertRaises(PermissionDenied):
            restore_scoped(self.deleted(self.auditor), self.auditor)

    def test_admin_of_another_organization_gets_404(self):
        with self.assertRaises(Http404):
            restore_scoped(self.control, self.blue_admin)
