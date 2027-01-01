from unittest.mock import patch

from cryptography.fernet import Fernet, InvalidToken
from django.core import mail
from django.test import TestCase, override_settings

from notifications.invite_mail import queue_invite_email, send_invite_job

LINK = "http://127.0.0.1:8000/invites/abc123xyz/"
TO = "new@kestrel.example"


class InviteMailQueueTests(TestCase):
    def queued(self):
        with patch("notifications.invite_mail.async_task") as task:
            queue_invite_email(TO, LINK, "Kestrel Supply Co.")
        return task.call_args.args

    def test_queue_holds_no_readable_email_or_link(self):
        name, sealed = self.queued()
        self.assertEqual(name, "notifications.invite_mail.send_invite_job")
        self.assertNotIn(TO, sealed)
        self.assertNotIn("abc123xyz", sealed)
        self.assertNotIn("http", sealed)

    def test_worker_sends_one_email_with_the_link(self):
        _, sealed = self.queued()
        self.assertEqual(send_invite_job(sealed), "sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [TO])
        self.assertIn(LINK, mail.outbox[0].body)

    def test_a_different_key_cannot_open_the_payload(self):
        _, sealed = self.queued()
        with override_settings(INVITE_MAIL_KEY=Fernet.generate_key().decode()):
            with self.assertRaises(InvalidToken):
                send_invite_job(sealed)
        self.assertEqual(len(mail.outbox), 0)
