import hashlib
import hmac
import secrets
import time

from cryptography.fernet import Fernet
from django.conf import settings

MAX_SKEW_SECONDS = 300
ROTATION_OVERLAP_SECONDS = 600


def _fernet():
    return Fernet(settings.API_CLIENT_KEY.encode())


def new_secret():
    return secrets.token_urlsafe(32)


def encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token):
    return _fernet().decrypt(token.encode()).decode()


def sign(secret, method, path, timestamp):
    message = f"{method}\n{path}\n{timestamp}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def timestamp_ok(timestamp, now=None):
    now = int(time.time()) if now is None else now
    try:
        return abs(now - int(timestamp)) <= MAX_SKEW_SECONDS
    except (TypeError, ValueError):
        return False
