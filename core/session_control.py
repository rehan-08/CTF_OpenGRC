"""End a user's sessions at once (architecture section 7.4).

Lives outside the services layer on purpose: it reads the session table, which
is not organization data, so the services rule (no manager use) stays clean.
"""
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.utils import timezone


def revoke_user_sessions(user):
    for session in Session.objects.filter(expire_date__gt=timezone.now()):
        if str(session.get_decoded().get(SESSION_KEY, "")) == str(user.pk):
            session.delete()
