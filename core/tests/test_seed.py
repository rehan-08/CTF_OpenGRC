import json
import os
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from core.models import Control, Organization


class SeedCommandTests(TestCase):
    def run_seed(self, tmp):
        with patch.dict(os.environ, {"SEED_USER_PASSWORD": "demo-password-123456"}):
            call_command("seed_demo", "--seed", "42", "--force",
                         "--answer-key", f"{tmp}/key.json", "--data-dir", f"{tmp}/data",
                         stdout=StringIO())

    def test_builds_both_organizations_and_the_control_counts(self):
        with TemporaryDirectory() as tmp:
            self.run_seed(tmp)
            self.assertEqual(Organization.objects.count(), 2)
            self.assertEqual(Control.objects.filter(organization__slug="kestrel-supply").count(), 14)
            self.assertEqual(Control.objects.filter(organization__slug="blue-heron-clinics").count(), 1)

    def test_the_answer_key_has_the_planted_counts(self):
        with TemporaryDirectory() as tmp:
            self.run_seed(tmp)
            key = json.loads(Path(tmp, "key.json").read_text(encoding="utf-8"))
            self.assertEqual(key["counts"], {"duplicate_payments": 6, "unknown_vendor": 3, "same_person": 9,
                                             "paid_before_approved": 7, "split_purchases": 4,
                                             "leavers_with_access": 5})

    def test_the_same_seed_gives_the_same_answer_key_and_files(self):
        with TemporaryDirectory() as first, TemporaryDirectory() as second:
            self.run_seed(first)
            self.run_seed(second)
            self.assertEqual(Path(first, "key.json").read_text(), Path(second, "key.json").read_text())
            self.assertEqual(Path(first, "data", "payments.csv").read_text(),
                             Path(second, "data", "payments.csv").read_text())


class SeedBudgetTests(TestCase):
    def test_a_rebuild_finishes_within_two_minutes(self):
        import time
        with TemporaryDirectory() as tmp:
            started = time.monotonic()
            with patch.dict(os.environ, {"SEED_USER_PASSWORD": "demo-password-123456"}):
                call_command("seed_demo", "--seed", "42", "--force",
                             "--answer-key", f"{tmp}/key.json", "--data-dir", f"{tmp}/data",
                             stdout=StringIO())
            self.assertLess(time.monotonic() - started, 120)
