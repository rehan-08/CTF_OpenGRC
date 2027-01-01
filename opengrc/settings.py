"""openGRC settings. Secrets and credentials come from the environment only."""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set unless DJANGO_DEBUG=1.")
    SECRET_KEY = "local-development-only-key"

ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_q",
    "core",
    "accounts",
    "controls",
    "notifications",
    "evidence",
    "audit",
]

MIDDLEWARE = [
    "opengrc.logging_utils.RequestIDMiddleware",
    "opengrc.middleware.RequestSizeLimitMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "opengrc.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "opengrc.urls"
WSGI_APPLICATION = "opengrc.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "opengrc"),
        "USER": os.environ.get("POSTGRES_USER", "opengrc"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}
if not DATABASES["default"]["PASSWORD"]:
    raise ImproperlyConfigured("POSTGRES_PASSWORD must be set.")

AUTH_USER_MODEL = "core.User"

def _parse_peppers(raw):
    peppers = {}
    for item in (part.strip() for part in raw.split(",")):
        if not item:
            continue
        version, _, secret = item.partition(":")
        if not version.isdigit() or len(secret) < 32 or secret.startswith("replace"):
            raise ImproperlyConfigured(
                "PASSWORD_PEPPERS must look like 1:<at least 32 random characters>."
            )
        peppers[version] = secret.encode("utf-8")
    return peppers


PASSWORD_PEPPERS = _parse_peppers(os.environ.get("PASSWORD_PEPPERS", ""))
PASSWORD_PEPPER_CURRENT = os.environ.get("PASSWORD_PEPPER_CURRENT", "")
if not PASSWORD_PEPPERS:
    raise ImproperlyConfigured("PASSWORD_PEPPERS must be set (see .env.example).")
if PASSWORD_PEPPER_CURRENT not in PASSWORD_PEPPERS:
    raise ImproperlyConfigured(
        "PASSWORD_PEPPER_CURRENT must name one of the PASSWORD_PEPPERS versions."
    )

# New passwords use the peppered hasher. Old Argon2 and PBKDF2 hashes still verify
# and are re-hashed at the next successful sign-in (accounts/passwords.py).
PASSWORD_HASHERS = [
    "opengrc.hashers.PepperedArgon2Hasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

# Upload limits (KAN-69): a 10 MB file plus room for form fields.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + 256 * 1024

# Sessions (KAN-62). No JWT: the session is renewed on every request and
# expires after 8 hours without activity.
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
if not DEBUG:
    # HTTPS is enforced by the proxy (DevOps item).
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "controls:list"

# Email goes only to the local test inbox (Mailpit). Never a real server.
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "1025"))
EMAIL_USE_TLS = False
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "openGRC <no-reply@opengrc.example>")

# Background jobs (KAN-67): django-q2 with the PostgreSQL ORM as broker.
# Fernet key: invite links are sealed with it while they wait in the job queue.
INVITE_MAIL_KEY = os.environ.get("INVITE_MAIL_KEY", "")
if not INVITE_MAIL_KEY and not DEBUG:
    raise ImproperlyConfigured("INVITE_MAIL_KEY must be set (a Fernet key).")

Q_CLUSTER = {
    "name": "opengrc",
    "workers": 2,
    "timeout": 60,
    "retry": 120,
    "orm": "default",
    "save_limit": 200,
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"  # collectstatic target for WhiteNoise
MEDIA_ROOT = BASE_DIR / "private_media"  # not served by any URL route

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# AI features are optional. The core app must run a full audit with this off.
AI_ENABLED = os.environ.get("AI_ENABLED", "0") == "1"


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "opengrc.logging_utils.RequestIdFilter"},
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
    },
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s request_id=%(request_id)s %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "filters": ["request_id"], "formatter": "plain"},
        "mail_admins": {"class": "django.utils.log.AdminEmailHandler", "level": "ERROR",
                        "filters": ["require_debug_false"]},
    },
    "loggers": {
        "django": {"handlers": ["console", "mail_admins"], "level": "INFO", "propagate": False},
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
}


# Test runs: hide the expected security refusals (403/404/409) from the console.
# Real errors (500s) still show.
if "test" in __import__("sys").argv[1:2]:
    LOGGING["loggers"]["django.request"] = {"handlers": ["console"], "level": "ERROR", "propagate": False}
    # TEST_QUIET_REQUEST_LOGS


# Control testing (KAN-66 gaps): plans, sign-offs, review notes.
if "testing" not in INSTALLED_APPS:
    INSTALLED_APPS += ["testing"]


# Planning (risk scores, mitigations, test attributes) and data checks.
for _app in ("planning", "datachecks"):
    if _app not in INSTALLED_APPS:
        INSTALLED_APPS += [_app]


# API clients and signed integration requests.
import os as _os  # noqa: E402
API_CLIENT_KEY = _os.environ["API_CLIENT_KEY"]
if "integrations" not in INSTALLED_APPS:
    INSTALLED_APPS += ["integrations"]
