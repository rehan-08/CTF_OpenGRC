from django.contrib.auth.hashers import Argon2PasswordHasher, check_password, make_password
from django.test import SimpleTestCase, TestCase, override_settings

from accounts.passwords import needs_pepper_upgrade, upgrade_password_if_needed
from core.models import User
from core.tests.helpers import make_org

PEPPERS = {"1": b"a" * 40, "2": b"b" * 40}


@override_settings(PASSWORD_PEPPERS=PEPPERS, PASSWORD_PEPPER_CURRENT="1")
class PepperFormatTests(SimpleTestCase):
    def test_new_hash_has_the_peppered_format_and_verifies(self):
        encoded = make_password("correct horse battery")
        self.assertTrue(encoded.startswith("argon2pepper$1$argon2$"))
        self.assertTrue(check_password("correct horse battery", encoded))
        self.assertFalse(check_password("wrong password here", encoded))
        self.assertFalse(needs_pepper_upgrade(encoded))

    def test_same_password_gives_different_hashes(self):
        self.assertNotEqual(make_password("same-password-12"), make_password("same-password-12"))

    def test_a_different_pepper_value_cannot_verify(self):
        encoded = make_password("correct horse battery")
        with override_settings(PASSWORD_PEPPERS={"1": b"c" * 40}):
            self.assertFalse(check_password("correct horse battery", encoded))

    def test_a_retired_pepper_version_cannot_verify(self):
        encoded = make_password("correct horse battery")
        with override_settings(PASSWORD_PEPPERS={"2": PEPPERS["2"]}, PASSWORD_PEPPER_CURRENT="2"):
            self.assertFalse(check_password("correct horse battery", encoded))

    def test_rotation_keeps_old_hashes_valid_and_marks_them_for_upgrade(self):
        encoded = make_password("rotate-me-please")
        with override_settings(PASSWORD_PEPPER_CURRENT="2"):
            self.assertTrue(check_password("rotate-me-please", encoded))
            self.assertTrue(needs_pepper_upgrade(encoded))

    def test_legacy_argon2_hash_still_verifies_and_needs_upgrade(self):
        hasher = Argon2PasswordHasher()
        legacy = hasher.encode("legacy-pass-123", hasher.salt())
        self.assertTrue(check_password("legacy-pass-123", legacy))
        self.assertTrue(needs_pepper_upgrade(legacy))


@override_settings(PASSWORD_PEPPERS=PEPPERS, PASSWORD_PEPPER_CURRENT="1")
class PepperUpgradeTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.user = User.objects.create_user(
            username="lucy@kestrel.example", email="lucy@kestrel.example",
            password="rotate-me-please", organization=self.org,
        )

    def test_sign_in_rehashes_an_old_pepper_version(self):
        with override_settings(PASSWORD_PEPPER_CURRENT="2"):
            self.assertTrue(upgrade_password_if_needed(self.user, "rotate-me-please"))
            self.user.refresh_from_db()
            self.assertTrue(self.user.password.startswith("argon2pepper$2$"))
            self.assertTrue(check_password("rotate-me-please", self.user.password))

    def test_current_hash_is_not_rewritten(self):
        before = self.user.password
        self.assertFalse(upgrade_password_if_needed(self.user, "rotate-me-please"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, before)
