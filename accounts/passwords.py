"""Re-hash to the current pepper version after a successful sign-in (T2)."""
from django.conf import settings

from opengrc.hashers import split_encoded


def needs_pepper_upgrade(encoded):
    """True for old Argon2 and PBKDF2 hashes, and for any pepper version but the current one."""
    version, inner = split_encoded(encoded)
    return inner is None or version != settings.PASSWORD_PEPPER_CURRENT


def upgrade_password_if_needed(user, raw_password):
    """Call only after the password was verified. Returns True if the hash was replaced."""
    if not needs_pepper_upgrade(user.password):
        return False
    user.set_password(raw_password)
    user.save(update_fields=["password"])
    return True
