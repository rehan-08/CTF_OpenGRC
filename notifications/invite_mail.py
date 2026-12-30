"""Invite email through the django-q2 worker (KAN-61, KAN-67).

The recipient, the organization name and the invite link are sealed with a
Fernet key before they enter the job queue. The queue never holds a readable
invite link. The worker opens the payload, sends one email and returns nothing
that contains the link.
"""
import json

from cryptography.fernet import Fernet
from django.conf import settings
from django_q.tasks import async_task

from notifications.emails import send_invite_email


def _fernet():
    return Fernet(settings.INVITE_MAIL_KEY.encode())


def queue_invite_email(to_email, link, organization_name):
    payload = json.dumps({"to": to_email, "link": link, "org": organization_name})
    sealed = _fernet().encrypt(payload.encode()).decode()
    async_task("notifications.invite_mail.send_invite_job", sealed)


def send_invite_job(sealed):
    data = json.loads(_fernet().decrypt(sealed.encode()).decode())
    send_invite_email(data["to"], data["link"], data["org"])
    return "sent"
