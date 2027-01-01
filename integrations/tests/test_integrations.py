import time

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings

from core.models import User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user
from integrations import crypto, services

PATH = "/integrations/controls/"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class SignedIntegrationTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        make_control(self.org, "P2P-02")
        make_control(self.blue, "BH-AP-01")
        self.client_obj, self.secret = services.create_api_client(self.admin, name="Ledger")

    def signed_get(self, *, secret=None, timestamp=None, client_id=None):
        ts = str(int(time.time()) if timestamp is None else timestamp)
        sig = crypto.sign(secret or self.secret, "GET", PATH, ts)
        return self.client.get(PATH,
                               HTTP_X_CLIENT_ID=client_id or self.client_obj.client_id,
                               HTTP_X_TIMESTAMP=ts, HTTP_X_SIGNATURE=sig)

    def test_a_correctly_signed_request_returns_this_organizations_controls(self):
        r = self.signed_get()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "P2P-02")
        self.assertNotContains(r, "BH-AP-01")

    def test_a_wrong_secret_is_refused(self):
        self.assertEqual(self.signed_get(secret="not-the-secret").status_code, 401)

    def test_an_old_timestamp_is_refused(self):
        self.assertEqual(self.signed_get(timestamp=int(time.time()) - 3600).status_code, 401)

    def test_an_unknown_client_is_refused(self):
        self.assertEqual(self.signed_get(client_id="nobody").status_code, 401)

    def test_a_disabled_client_is_refused(self):
        services.disable_api_client(self.admin, self.client_obj.pk)
        self.assertEqual(self.signed_get().status_code, 401)

    def test_a_rotated_secret_works_and_the_old_one_works_for_the_overlap(self):
        _, new_secret = services.rotate_secret(self.admin, self.client_obj.pk)
        self.assertEqual(self.signed_get(secret=new_secret).status_code, 200)
        self.assertEqual(self.signed_get(secret=self.secret).status_code, 200)

    def test_only_an_admin_creates_clients(self):
        with self.assertRaises(PermissionDenied):
            services.create_api_client(self.auditor, name="Nope")

    def test_the_secret_is_not_stored_in_plain_text(self):
        self.assertNotIn(self.secret, self.client_obj.secret_enc)
