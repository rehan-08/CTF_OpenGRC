import csv
import io
import json
import os
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from core import seeding
from core.models import Control, Evidence, Organization, Project, User

IN_MEMORY_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
TEST_PASSWORD = "test-only-password-not-real"


def read_rows(evidence):
    with evidence.file.open("rb") as fh:
        return list(csv.DictReader(io.StringIO(fh.read().decode("utf-8"))))


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class SeedDemoTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.answer_key = Path(tmp.name) / "answer_key.json"

        env = mock.patch.dict(os.environ, {"SEED_USER_PASSWORD": TEST_PASSWORD})
        env.start()
        self.addCleanup(env.stop)

    def seed(self, seed=42):
        call_command("seed_demo", seed=seed, answer_key=str(self.answer_key), stdout=io.StringIO())

    def kestrel(self):
        return Organization.objects.get(slug=seeding.KESTREL_SLUG)

    def blue_heron(self):
        return Organization.objects.get(slug=seeding.BLUE_HERON_SLUG)

    def snapshot(self):
        return (
            list(User.objects.order_by("email").values_list("email", "role", "organization__slug")),
            list(Control.all_objects.order_by("code").values_list("id", "code", "title", "owner__email")),
            list(Evidence.all_objects.order_by("id").values_list("id", "original_filename", "sha256", "size_bytes")),
        )

    # Determinism

    def test_same_seed_gives_identical_plan(self):
        self.assertEqual(seeding.build_plan(42), seeding.build_plan(42))

    def test_different_seed_gives_different_plan(self):
        self.assertNotEqual(seeding.build_plan(42), seeding.build_plan(43))

    def test_rerun_rebuilds_identical_data_without_duplicates(self):
        self.seed()
        first = self.snapshot()
        self.seed()
        self.assertEqual(self.snapshot(), first)
        self.assertEqual(Organization.objects.count(), 2)
        self.assertEqual(Evidence.all_objects.count(), 12)

    def test_rerun_clears_ai_executions_of_demo_organizations(self):
        from ai.models import AIExecution
        from ai.runs import log_execution

        self.seed()
        log_execution(
            organization=self.kestrel(), feature=AIExecution.Feature.ISSUE_WRITER,
            record_type="control", model="m", result=AIExecution.Result.OK,
        )
        self.seed()  # PROTECT on the organization would fail here without the purge
        self.assertEqual(AIExecution.objects.count(), 0)

    # Counts

    def test_kestrel_counts(self):
        self.seed()
        org = self.kestrel()
        self.assertEqual(User.objects.filter(organization=org).count(), 10)
        self.assertEqual(Control.objects.for_org(org).count(), 11)
        self.assertEqual(Evidence.objects.for_org(org).count(), 11)
        self.assertEqual(Project.objects.for_org(org).count(), 1)

    def test_blue_heron_counts(self):
        self.seed()
        org = self.blue_heron()
        self.assertEqual(User.objects.filter(organization=org).count(), 2)
        self.assertEqual(Control.objects.for_org(org).count(), 1)
        self.assertEqual(Evidence.objects.for_org(org).count(), 1)

    # Safety

    def test_refuses_to_run_without_password(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(CommandError):
                self.seed()

    def test_rebuild_finishes_within_two_minutes(self):
        started = time.monotonic()
        self.seed()
        self.assertLess(time.monotonic() - started, 120)

    # Organization isolation

    def test_for_org_refuses_missing_organization(self):
        with self.assertRaises(ValueError):
            Control.objects.for_org(None)

    def test_blue_heron_cannot_reach_kestrel_control(self):
        self.seed()
        kestrel_control = Control.objects.for_org(self.kestrel()).get(code="P2P-02")
        blue_scope = Control.objects.for_org(self.blue_heron())
        self.assertFalse(blue_scope.filter(pk=kestrel_control.pk).exists())
        with self.assertRaises(Control.DoesNotExist):
            blue_scope.get(pk=kestrel_control.pk)

    # Soft delete

    def test_soft_delete_hides_row_and_restore_brings_it_back(self):
        self.seed()
        org = self.kestrel()
        control = Control.objects.for_org(org).get(code="ITGC-01")

        control.soft_delete()
        self.assertFalse(Control.objects.for_org(org).filter(pk=control.pk).exists())
        self.assertTrue(Control.all_objects.filter(pk=control.pk, deleted_at__isnull=False).exists())

        control.restore()
        self.assertTrue(Control.objects.for_org(org).filter(pk=control.pk).exists())

    # Planted problems and answer key

    def test_seven_planted_problems_on_distinct_controls(self):
        self.seed()
        planted = json.loads(self.answer_key.read_text(encoding="utf-8"))["planted"]
        self.assertEqual(len(planted), 7)
        self.assertEqual(len({item["control"] for item in planted}), 7)

    def test_each_planted_row_is_in_its_evidence_file(self):
        self.seed()
        planted = json.loads(self.answer_key.read_text(encoding="utf-8"))["planted"]
        for item in planted:
            evidence = Evidence.objects.for_org(self.kestrel()).get(control__code=item["control"])
            rows = read_rows(evidence)
            self.assertEqual(len(rows), seeding.ROWS_PER_CONTROL)
            row = next(r for r in rows if r["record_id"] == item["record_id"])
            self.assertNotEqual(row["note"], "")

    def test_duplicate_payment_row_repeats_the_row_before_it(self):
        self.seed()
        evidence = Evidence.objects.for_org(self.kestrel()).get(control__code="P2P-05")
        rows = read_rows(evidence)
        before, planted = rows[seeding.PLANT_INDEX - 1], rows[seeding.PLANT_INDEX]
        self.assertEqual(
            (before["subject"], before["amount_usd"], before["date"]),
            (planted["subject"], planted["amount_usd"], planted["date"]),
        )

    def test_answer_key_identifiers_never_stored_in_database(self):
        self.seed()
        identifiers = [item["problem"] for item in seeding.build_plan().answer_key]
        for model in (Organization, User, Project, Control, Evidence):
            for field in model._meta.concrete_fields:
                if field.get_internal_type() not in ("CharField", "TextField"):
                    continue
                for identifier in identifiers:
                    found = model._base_manager.filter(
                        **{f"{field.name}__contains": identifier}
                    ).exists()
                    self.assertFalse(found, f"{identifier} found in {model.__name__}.{field.name}")

    def test_answer_key_file_is_written(self):
        self.seed()
        self.assertTrue(self.answer_key.exists())
        self.assertEqual(json.loads(self.answer_key.read_text(encoding="utf-8"))["seed"], 42)
