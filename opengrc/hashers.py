"""Peppered Argon2id password hashing (T2, decision D6).

Stored form:  argon2pepper$<pepper version>$<Argon2 hash>

The password is HMAC-SHA256'd with the secret for its version before Argon2id
hashes it. A stolen database alone cannot be attacked offline. A retired pepper
version stops verifying. Old hashes are re-hashed at the next sign-in.
"""
import hashlib
import hmac

from django.conf import settings
from django.contrib.auth.hashers import Argon2PasswordHasher, BasePasswordHasher

PREFIX = "argon2pepper"


def split_encoded(encoded):
    """Return (pepper version, inner Argon2 hash), or (None, None) if malformed."""
    parts = encoded.split("$", 2)
    if len(parts) != 3 or parts[0] != PREFIX:
        return None, None
    return parts[1], parts[2]


class PepperedArgon2Hasher(BasePasswordHasher):
    algorithm = PREFIX
    # Delegate to Django's Argon2 hasher. It checks its own algorithm name,
    # so it must not inherit our prefix.
    _argon = Argon2PasswordHasher()

    @staticmethod
    def _peppered(password, version):
        key = settings.PASSWORD_PEPPERS[version]
        return hmac.new(key, password.encode("utf-8"), hashlib.sha256).hexdigest()

    def salt(self):
        return self._argon.salt()

    def encode(self, password, salt):
        version = settings.PASSWORD_PEPPER_CURRENT
        inner = self._argon.encode(self._peppered(password, version), salt)
        return f"{self.algorithm}${version}${inner}"

    def verify(self, password, encoded):
        version, inner = split_encoded(encoded)
        if inner is None or version not in settings.PASSWORD_PEPPERS:
            return False
        try:
            return self._argon.verify(self._peppered(password, version), inner)
        except (ValueError, AssertionError):
            return False

    def must_update(self, encoded):
        version, inner = split_encoded(encoded)
        if inner is None:
            return True
        return version != settings.PASSWORD_PEPPER_CURRENT or self._argon.must_update(inner)

    def safe_summary(self, encoded):
        version, inner = split_encoded(encoded)
        if inner is None:
            return {"algorithm": self.algorithm}
        summary = self._argon.safe_summary(inner)
        summary["pepper version"] = version
        return summary

    def harden_runtime(self, password, encoded):
        """Spend the time a real check would, so a missing user is not faster."""
        version, inner = split_encoded(encoded)
        if inner is not None:
            self._argon.harden_runtime(password, inner)
