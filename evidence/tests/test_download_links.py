from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Evidence, ProjectMember, User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_project, make_user
from evidence import services as evidence_services

CSV = b"vendor,amount\nAcme,100\n"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class DownloadLinkTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.project = make_project(self.org)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.auditor2 = make_user(self.org, "tom@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.outsider = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        for person, role in ((self.auditor, "AUDITOR"), (self.auditor2, "AUDITOR"),
                             (self.viewer, "VIEWER")):
            ProjectMember.objects.create(organization=self.org, project=self.project,
                                         user=person, role=role)
        self.control = make_control(self.org, "P2P-02")
        evidence_services.store_evidence(self.auditor, control_pk=self.control.pk,
                                         name="payments.csv", data=CSV)
        self.evidence = Evidence.objects.get(control=self.control)
        self.url_endpoint = reverse("evidence_download_url", args=[self.evidence.pk])

    def link_for(self, user):
        self.client.force_login(user)
        r = self.client.get(self.url_endpoint)
        self.assertEqual(r.status_code, 200)
        return r.json()["url"]

    def test_a_member_gets_a_link_and_the_link_downloads(self):
        url = self.link_for(self.auditor)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_an_expired_link_is_refused(self):
        url = self.link_for(self.auditor)
        with patch("evidence.downloads.LINK_MAX_AGE", -1):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_a_link_made_for_another_user_is_refused(self):
        url = self.link_for(self.auditor)
        self.client.force_login(self.auditor2)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_a_viewer_member_gets_403_for_a_link(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.url_endpoint).status_code, 403)

    def test_a_non_member_gets_404_for_a_link(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.url_endpoint).status_code, 404)

    def test_a_member_cannot_see_evidence_of_a_control_in_another_project(self):
        other = make_project(self.org, "FY2027 Audit")
        control2 = make_control(self.org, "P2P-09")
        control2.project = other
        control2.save()
        evidence_services.store_evidence(self.auditor2, control_pk=control2.pk,
                                         name="other.csv", data=b"x,y\n1,2\n")
        other_evidence = Evidence.objects.get(control=control2)
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("evidence_download_url", args=[other_evidence.pk]))
        self.assertEqual(r.status_code, 404)
