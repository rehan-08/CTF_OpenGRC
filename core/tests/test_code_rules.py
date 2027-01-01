"""Static rules for the whole codebase (T3, CI guard).

1. No raw SQL anywhere in application code.
2. New view modules use core.scoping, never model managers.

LEGACY_TO_MIGRATE lists the view files that still use managers. The list must
shrink to empty before T3 closes. The test also fails if a listed file has
already been migrated, so the list cannot go stale.
"""
import pathlib
import re

from django.test import SimpleTestCase

ROOT = pathlib.Path(__file__).resolve().parents[2]
APPS = ["accounts", "audit", "controls", "core", "evidence", "notifications", "opengrc", "testing"]
RAW_SQL = re.compile(r"\.raw\(|\.extra\(|\bcursor\(|\.execute\(")
MANAGER = re.compile(r"\.(all_objects|objects)\b")
VIEW_FILES = {"views.py", "downloads.py"}
LEGACY_TO_MIGRATE = {
    # accounts/views.py: pre-authentication lookups (login by email, invite by token).
    # The user is not signed in yet, so these cannot be scoped to an organization.
    # They move into accounts/services.py in a later ticket (architecture section 7).
    "accounts/views.py",
}


def _app_files():
    for app in APPS:
        for path in (ROOT / app).rglob("*.py"):
            parts = set(path.relative_to(ROOT).parts)
            if "migrations" in parts or "tests" in parts:
                continue
            yield path


class CodeRulesTests(SimpleTestCase):
    def test_no_raw_sql_in_application_code(self):
        offenders = []
        for path in _app_files():
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if RAW_SQL.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{lineno}")
        self.assertEqual(offenders, [], "raw SQL is not allowed (decision D3)")

    def test_new_views_use_the_scoped_helper(self):
        offenders = []
        for path in _app_files():
            rel = path.relative_to(ROOT).as_posix()
            if path.name not in VIEW_FILES or rel in LEGACY_TO_MIGRATE:
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if MANAGER.search(line):
                    offenders.append(f"{rel}:{lineno}")
        self.assertEqual(offenders, [], "views must use core.scoping, not model managers")

    def test_legacy_list_is_honest(self):
        still_using_managers = set()
        for rel in LEGACY_TO_MIGRATE:
            text = (ROOT / rel).read_text(encoding="utf-8")
            if any(MANAGER.search(line) for line in text.splitlines()):
                still_using_managers.add(rel)
        self.assertEqual(
            still_using_managers, LEGACY_TO_MIGRATE,
            "a file on LEGACY_TO_MIGRATE no longer uses managers: remove it from the list",
        )
