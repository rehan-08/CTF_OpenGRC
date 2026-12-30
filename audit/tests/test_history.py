from django.test import TestCase, override_settings

from audit import services
from audit.models import Risk
from core.models import AuditEvent, User
from core.services.errors import Conflict
from core.tests.helpers import FAST_HASHERS, make_org, make_project, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ChangeHistoryTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.project = make_project(self.org)
        self.risk = Risk.objects.create(organization=self.org, project=self.project, code="R-1",
                                        title="Old title", likelihood="High", impact="High")

    def test_update_records_the_old_and_new_value(self):
        services.update_risk(self.auditor, self.risk.pk,
                             expected_version=str(self.risk.version), title="New title")
        event = AuditEvent.objects.get(action="audit.risk.updated")
        self.assertEqual(event.details["changes"]["title"], {"old": "Old title", "new": "New title"})

    def test_related_record_is_recorded_as_an_id_not_as_text(self):
        owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        services.update_risk(self.auditor, self.risk.pk,
                             expected_version=str(self.risk.version), owner=owner)
        event = AuditEvent.objects.get(action="audit.risk.updated")
        self.assertEqual(event.details["changes"]["owner"]["new"], str(owner.pk))
        self.assertNotIn("lucy@", str(event.details))

    def test_stale_update_writes_no_history(self):
        with self.assertRaises(Conflict):
            services.update_risk(self.auditor, self.risk.pk, expected_version="999", title="Changed")
        self.assertFalse(AuditEvent.objects.filter(action="audit.risk.updated").exists())
