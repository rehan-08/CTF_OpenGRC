"""python manage.py seed_demo --seed 42

Rebuilds the demo data from scratch. Schema comes from migrations. This command
only inserts rows, and the same seed always gives the same data.
Audit records (risks, tests, issues) are not seeded: they would reveal the planted answers.
"""
import json
import os
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core import seeding
from audit.models import Action, ControlTest, Issue, Objective, Risk, Sample
from core.models import Control, Evidence, Invite, Organization, Project, ProjectType, User

TIME_BUDGET_SECONDS = 120
DEMO_RATINGS = ["Low", "Medium", "High", "Critical"]
DEMO_ROUNDS = ["Round 1", "Round 2"]


class Command(BaseCommand):
    help = "Rebuild the openGRC demo data from scratch. The same --seed always gives the same data."

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=seeding.DEFAULT_SEED)
        parser.add_argument(
            "--answer-key",
            default=str(settings.BASE_DIR / ".local" / "answer_key.json"),
            help="Where the answer key is written. Keep it out of the app and out of git.",
        )

    def handle(self, *args, **options):
        password = os.environ.get("SEED_USER_PASSWORD")
        if not password:
            raise CommandError("SEED_USER_PASSWORD is not set. The seed refuses to run without it.")

        started = time.monotonic()
        plan = seeding.build_plan(options["seed"])
        password_hash = make_password(password)

        with transaction.atomic():
            _wipe_demo_data()
            _write_plan(plan, password_hash)

        _write_answer_key(Path(options["answer_key"]), plan)

        elapsed = time.monotonic() - started
        if elapsed > TIME_BUDGET_SECONDS:
            self.stderr.write(f"Warning: seed took {elapsed:.0f}s, over the 2-minute target")
        self.stdout.write(self.style.SUCCESS(
            f"Seeded seed={plan.seed}: {len(plan.organizations)} organizations in {elapsed:.1f}s"
        ))


def _wipe_demo_data():
    """Remove only the demo organizations and their rows, children first."""
    orgs = Organization.objects.filter(slug__in=[seeding.KESTREL_SLUG, seeding.BLUE_HERON_SLUG])
    # Audit rows first: they reference evidence and controls with PROTECT.
    Action.all_objects.filter(organization__in=orgs).delete()
    Issue.all_objects.filter(organization__in=orgs).delete()
    Sample.all_objects.filter(organization__in=orgs).delete()
    ControlTest.all_objects.filter(organization__in=orgs).delete()
    Risk.all_objects.filter(organization__in=orgs).delete()
    Objective.all_objects.filter(organization__in=orgs).delete()
    evidence = Evidence.all_objects.filter(organization__in=orgs)
    for item in evidence:
        if item.file:
            item.file.delete(save=False)
    evidence.delete()
    Invite.all_objects.filter(organization__in=orgs).delete()
    Control.all_objects.filter(organization__in=orgs).delete()
    Project.all_objects.filter(organization__in=orgs).delete()
    ProjectType.all_objects.filter(organization__in=orgs).delete()
    User.objects.filter(organization__in=orgs).delete()
    orgs.delete()


def _write_plan(plan, password_hash):
    for spec in plan.organizations:
        org = Organization.objects.create(id=spec.id, name=spec.name, slug=spec.slug)
        project_type = ProjectType.objects.create(
            id=uuid.uuid5(seeding.NAMESPACE, f"project-type:{spec.slug}"),
            organization=org,
            name="Audit",
            code="audit",
            control_label="Control",
            rating_scale=DEMO_RATINGS,
            testing_rounds=DEMO_ROUNDS,
        )
        project = Project.objects.create(
            id=spec.project_id,
            organization=org,
            name=spec.project_name,
            project_type=project_type,
            fiscal_year=2026,
        )

        users = {}
        for u in spec.users:
            users[u.email] = User.objects.create(
                username=u.email,
                email=u.email,
                first_name=u.first_name,
                last_name=u.last_name,
                role=u.role,
                organization=org,
                password=password_hash,
            )

        controls = {}
        for c in spec.controls:
            controls[c.code] = Control.objects.create(
                id=c.id,
                organization=org,
                project=project,
                code=c.code,
                title=c.title,
                owner=users.get(c.owner_email),
            )

        for e in spec.evidence:
            evidence = Evidence(
                id=e.id,
                organization=org,
                control=controls[e.control_code],
                uploaded_by=users[e.uploader_email],
                original_filename=e.original_filename,
                sha256=e.sha256,
                size_bytes=e.size_bytes,
                status=Evidence.Status.CLEAN,
            )
            evidence.file.save(e.storage_name, ContentFile(e.content), save=False)
            evidence.save()


def _write_answer_key(path: Path, plan):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"seed": plan.seed, "generator": "seed_demo/2", "planted": list(plan.answer_key)}
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    ai_dir = path.parent / "ai_cases"
    ai_dir.mkdir(parents=True, exist_ok=True)
    for case in plan.ai_cases:
        (ai_dir / case.filename).write_bytes(case.content)
