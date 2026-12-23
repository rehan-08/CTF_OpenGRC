#!/usr/bin/env python
"""Validate per-Django-application line coverage and publish a summary table.

Reads the coverage JSON produced by `coverage json` and enforces a minimum
line-coverage percentage independently for each Django application
(accounts, controls, core, notifications). A project-wide average is never
enough: every app must reach the threshold on its own.

Usage:
    python ci/check_coverage.py [coverage.json]

Environment:
    COVERAGE_MIN_LINES   minimum line coverage per app (default 70)
    GITHUB_STEP_SUMMARY  when set, the markdown table is appended there
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APPS = ("accounts", "controls", "core", "notifications")

# Generated migrations are owned by Django, and tests are the measurement
# instrument, not application code.
EXCLUDED_PARTS = ("/migrations/", "/tests/")


def app_for(path: str) -> str | None:
    parts = Path(path).parts
    if len(parts) >= 2 and parts[0] in APPS:
        app = parts[0]
        if any(fragment in path for fragment in EXCLUDED_PARTS):
            return None
        return app
    return None


def main() -> int:
    report_path = sys.argv[1] if len(sys.argv) > 1 else "coverage.json"
    threshold = float(os.environ.get("COVERAGE_MIN_LINES", "70"))

    try:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"::error::cannot read coverage report {report_path}: {exc}")
        return 1

    stats: dict[str, dict[str, int]] = {
        app: {"statements": 0, "covered": 0} for app in APPS
    }
    for path, data in report.get("files", {}).items():
        app = app_for(path)
        if app is None:
            continue
        summary = data.get("summary", {})
        stats[app]["statements"] += summary.get("num_statements", 0)
        stats[app]["covered"] += summary.get("covered_lines", 0)

    rows = []
    for app in APPS:
        statements = stats[app]["statements"]
        covered = stats[app]["covered"]
        percent = (100.0 * covered / statements) if statements else 0.0
        status = "pass" if percent >= threshold else "FAIL"
        rows.append((app, statements, covered, percent, status))

    lines = [
        "## Per-application line coverage",
        "",
        f"Threshold: at least {threshold:g}% of lines covered independently "
        "for every Django application (tests and generated migrations excluded).",
        "",
        "| Application | Statements | Covered lines | Line coverage | Status |",
        "|---|---:|---:|---:|---|",
    ]
    lines += [
        f"| {app} | {statements} | {covered} | {percent:.1f}% | {status} |"
        for app, statements, covered, percent, status in rows
    ]

    table = "\n".join(lines)
    print(table)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(table + "\n")

    failing = [
        (app, percent) for app, _s, _c, percent, status in rows if status == "FAIL"
    ]
    if failing:
        detail = ", ".join(f"{app} {percent:.1f}%" for app, percent in failing)
        print(f"::error::coverage below {threshold:g}% for: {detail}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
