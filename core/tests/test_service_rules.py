"""Static rules for every services module, read from source with ast.

1. Every public write function records an audit event (directly or through a helper).
2. The save helpers always record.
3. Services never touch model managers; they go through core.scoping.
"""
import ast
import pathlib

from django.test import SimpleTestCase

ROOT = pathlib.Path(__file__).resolve().parents[2]
SERVICE_FILES = [
    "audit/services.py",
    "controls/services.py",
    "evidence/services.py",
    "accounts/user_services.py",
    "core/membership_services.py",
    "testing/services.py",
    "planning/services.py",
    "datachecks/services.py",
]
WRITE_PREFIXES = ("create_", "update_", "delete_", "restore_", "store_", "publish_", "close_",
                  "submit_", "reject_", "set_", "link_", "unlink_", "add_", "remove_", "record_")
# Read-only helpers that happen to start with a write prefix.
READ_HELPERS = {"record_name"}
RECORDING_CALLS = {"record", "_write", "_create", "_update", "_soft_delete", "_transition",
                   "restore_scoped", "restore_record"}


def _tree(rel):
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


def _calls(node):
    names = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            if isinstance(sub.func, ast.Name):
                names.add(sub.func.id)
            elif isinstance(sub.func, ast.Attribute):
                names.add(sub.func.attr)
    return names


class ServiceRulesTests(SimpleTestCase):
    def test_every_public_write_records_an_audit_event(self):
        problems = []
        for rel in SERVICE_FILES:
            for node in _tree(rel).body:
                if (isinstance(node, ast.FunctionDef)
                        and node.name.startswith(WRITE_PREFIXES)
                        and node.name not in READ_HELPERS):
                    if not (_calls(node) & RECORDING_CALLS):
                        problems.append(f"{rel}:{node.name}")
        self.assertEqual(problems, [], "these writes do not record an audit event")

    def test_the_save_helpers_always_record(self):
        for rel in SERVICE_FILES:
            for node in _tree(rel).body:
                if isinstance(node, ast.FunctionDef) and node.name in {"_write", "_soft_delete"}:
                    self.assertIn("record", _calls(node), f"{rel}:{node.name} must record")

    def test_services_do_not_touch_model_managers(self):
        problems = []
        for rel in SERVICE_FILES:
            for node in ast.walk(_tree(rel)):
                if isinstance(node, ast.Attribute) and node.attr in {"objects", "all_objects"}:
                    problems.append(f"{rel}:{node.lineno}")
        self.assertEqual(problems, [], "services must use core.scoping, not model managers")
