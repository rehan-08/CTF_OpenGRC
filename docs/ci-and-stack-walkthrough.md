# openGRC — Stack, Docker Compose, and CI Walkthrough

This document explains every command and configuration choice in the project's local development setup, its Docker Compose stack, and its GitHub Actions CI pipeline, mapped to the project's requirements (audit-management app, PostgreSQL with pgvector, django-q2 background jobs, Mailpit email, role and organisation isolation, per-application coverage gate, secret scanning, Groq isolation).

## 1. The stack and why each part is used

| Part | Choice | Why it matters here |
|---|---|---|
| Language and framework | Python 3.12, Django 5.2 | The app code (`accounts`, `controls`, `core`, `notifications`, project package `opengrc`) and `manage.py` entrypoint |
| Database | PostgreSQL 16 with pgvector (`pgvector/pgvector:pg16`) | Embeddings for similar past issues; tests must run against the same engine, never SQLite |
| Background jobs | django-q2 with the PostgreSQL ORM as broker | Invite, reminder and evidence-check jobs run in a `qcluster` process; no extra broker container |
| Email | Mailpit (`axllent/mailpit`), SMTP 1025, UI 8025 | The only mail destination; emails are inspected locally, never sent to real servers |
| Serving | gunicorn + WhiteNoise | `web` runs gunicorn; WhiteNoise serves the vendored HTMX/Bootstrap static files without a separate web server |
| Password hashing | Django Argon2 hasher (argon2-cffi) | Role-based accounts with 12-character minimum passwords |
| Packaging | Dockerfile + compose.yaml | One command starts db, web, qcluster, mailpit; a `seed` profile loads demo data on demand |
| CI | GitHub Actions | Pull-request validation: Ruff, pytest, per-app coverage, Gitleaks, Docker build, optional SonarQube and Snyk |

## 2. Local development steps and what each command means

1. **Environment variables** (never committed; `.env` is gitignored, `.env.example` holds placeholders only):
   - `DJANGO_DEBUG=1` — settings.py treats this as the development switch: permits a fallback secret key, insecure cookies off.
   - `DJANGO_SECRET_KEY` — Django's session/CSRF signing key; required whenever `DJANGO_DEBUG` is not 1.
   - `POSTGRES_USER/DB/PASSWORD/HOST/PORT` — read directly by `DATABASES` in `opengrc/settings.py`.
   - `SEED_USER_PASSWORD` — password for every seeded demo login; the seed command refuses to run without it.
   - `EMAIL_HOST`/`EMAIL_PORT` — Django SMTP backend settings; in containers they point at the `mailpit` service.
2. **Virtual environment**: `python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt` — installs the pinned runtime dependencies (Django 5.2, psycopg[binary] 3.2, argon2-cffi, Faker, django-q2, gunicorn, whitenoise).
3. **Schema and demo data**:
   - `python manage.py migrate` — applies all Django migrations (core, accounts, controls, notifications, django_q, sessions) to PostgreSQL.
   - `python manage.py seed_demo --seed 42` — rebuilds demo data deterministically (same seed, same rows; UUIDv5 IDs from natural keys); writes the CTF answer key to `.local/answer_key.json`, which is gitignored.
   - `python manage.py schedule_reminders` — registers the daily django-q2 reminder schedule.
4. **Run**: `python manage.py qcluster` (background worker that sends invite/reminder emails and checks evidence) and `python manage.py runserver` (development server on 127.0.0.1:8000).
5. **Tests**: `python manage.py test accounts controls notifications core -v 2` locally, or pytest in CI (see below). Tests create their own database (`test_opengrc`) on the same PostgreSQL server.

## 3. Docker Compose stack

### Dockerfile, statement by statement

- `FROM python:3.12-slim` — matches the required Python version in a small base image.
- `ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1` — no `.pyc` files inside the image; logs stream immediately to stdout (important for `docker logs` and JSON logging).
- `WORKDIR /app`, `COPY requirements.txt .`, `pip install -r requirements.txt` — dependency layer cached separately from source, so rebuilds after code-only changes are fast.
- `COPY . .` — copies the source; `.dockerignore` excludes `.git`, `.venv`, `.env*`, `private_media/`, `.local/`, CI-only files, so secrets and local artifacts never enter the image.
- `useradd appuser` / `USER appuser` — the container runs as an unprivileged user.
- Pre-created `/app/private_media`, `/app/.local`, `/app/staticfiles` — writable mount points for evidence uploads, the answer key, and collectstatic output.
- `CMD gunicorn opengrc.wsgi:application --bind 0.0.0.0:8000 --workers 3` — production server for the WSGI application.

### Application changes that made the image work

- `requirements.txt` gained `gunicorn==23.0.0` and `whitenoise==6.9.0`.
- `opengrc/settings.py` gained `whitenoise.middleware.WhiteNoiseMiddleware` (serves collected static files; Django's runserver-only static serving does not apply under gunicorn) and `STATIC_ROOT = BASE_DIR / "staticfiles"` (the `collectstatic` destination).

### compose.yaml services

- `db`: image `pgvector/pgvector:pg16`; environment carries the Postgres superuser credentials from `.env`; named volume `pgdata` survives restarts; healthcheck `pg_isready -U <user> -d <db>` (built-in readiness probe) lets other services wait with `condition: service_healthy`; port published on `127.0.0.1:5432` only, so the database is not reachable off-host.
- `web`: builds the Dockerfile; command runs `python manage.py migrate --noinput` (non-interactive schema sync), then `python manage.py collectstatic --noinput` (gathers static files into STATIC_ROOT for WhiteNoise), then `exec gunicorn ... --access-logfile -` (access log to stdout). Environment overrides `POSTGRES_HOST=db` and `EMAIL_HOST=mailpit` point at the compose service names; everything else comes from `.env`. Bind mounts `./private_media` and `./.local` keep uploads and the answer key on the host. A missing `POSTGRES_PASSWORD` fails fast at config interpolation (`${POSTGRES_PASSWORD:?...}`).
- `qcluster`: same image; its command loops `python manage.py migrate --check` (exits nonzero while migrations are unapplied) until the schema exists, then `exec python manage.py qcluster` — the django-q2 worker sending emails and checking evidence. Shares the app environment and media mounts so file checks see the same bytes.
- `mailpit`: `axllent/mailpit`; SMTP port 1025 is the app's `EMAIL_HOST`/`EMAIL_PORT`, web UI 8025 shows the inbox.
- `seed`: one-shot service under profile `seed` — runs migrate, `seed_demo --seed 42`, `schedule_reminders`, then exits. Profiles keep it out of normal `docker compose up` and make re-seeding a deliberate command: `docker compose --profile seed run --rm seed`.

## 4. CI pipeline (`.github/workflows/ci.yml`)

### Workflow-level settings

- Trigger `pull_request` on `main`/`Backend` (the required PR validation) plus `push` on `Backend`, `main`, `master` (immediate validation of direct pushes; PR criteria remain satisfied).
- `permissions: contents: read` — least privilege: runners can read the checkout and nothing else.
- `concurrency` group `ci-${{ github.ref }}` with cancel-in-progress — superseded runs on the same ref are cancelled instead of queueing.
- Every failed step exits nonzero and fails the workflow; deployment is out of scope and no GitHub secret is required.

### lint job

- `ruff check accounts controls core notifications opengrc ci manage.py` — lints only application code and the CI helper, using `pyproject.toml`: rules `E,F,W,I,B,UP` (pycodestyle errors, pyflakes, whitespace, import order, bugbear, modernization), `line-length 100`, `target-version py312`, `E501` ignored (long CSV/seed literals), and generated migrations exempted from import sorting.
- Raw-SQL guards from the architecture doc: `grep -rn "\.raw(" --include="*.py" .` and `grep -rnE "cursor\.execute\(f['\"]"` — if either pattern matches, the step prints an error annotation and exits 1; the codebase is ORM-only by policy.
- `docker compose config --quiet` (with a throwaway `POSTGRES_PASSWORD`) — validates the compose file parses and interpolates without starting anything.

### test job

- Service container `db` using `pgvector/pgvector:pg16` with health options `pg_isready -U opengrc -d opengrc` — the job's steps start only after PostgreSQL is truly ready; SQLite is never used, satisfying the database-stack criterion.
- Temporary, non-production environment values: `DJANGO_SECRET_KEY=ci-only-throwaway-secret-key`, `DATABASE_URL=postgresql://opengrc:ci-postgres@127.0.0.1:5432/opengrc` (mirrors the service container), `SEED_USER_PASSWORD=ci-demo-password`, and `GROQ_API_KEY=""`/`GROQ_MODEL=""` — the Groq key stays empty and unread, so CI can never call the live API and needs no credentials.
- `pip install -r requirements-dev.txt` — app requirements plus `pytest`, `pytest-django`, `coverage`, `ruff`; these are CI/dev-only and excluded from the Docker image.
- `python manage.py migrate --noinput` — proves migrations apply cleanly on a fresh pgvector database.
- `coverage run --source=core,accounts,controls,notifications --omit="*/tests/*" -m pytest accounts controls core notifications -v` — runs the suite under pytest (unittest-style Django TestCase classes are collected natively; `pyproject.toml` sets `DJANGO_SETTINGS_MODULE = opengrc.settings`), while coverage measures only the four Django applications and excludes test modules from the numerator. This single invocation includes the role-permission tests (`core/tests/test_view_rules.py`, `controls/tests/test_permissions.py`) and the organisation-isolation tests — among them `test_other_organization_control_is_not_found_for_every_role`, which signs in a Kestrel user of every role, requests the Blue Heron control and asserts HTTP 404.
- `coverage report -m` and `coverage xml` — human-readable missing-lines report plus the Cobertura-style XML that SonarQube consumes; the XML is uploaded as an artifact named `coverage`.
- `coverage json` then `python ci/check_coverage.py coverage.json` — the per-application gate, detailed below.

### `ci/check_coverage.py` — the per-app 70% gate

- Parses `coverage.json`; groups each measured file into its application by top-level package (`accounts`, `controls`, `core`, `notifications`); skips generated migrations (`/migrations/`) and tests (`/tests/`) so percentages describe application code.
- Sums `num_statements` and `covered_lines` per app, computes line coverage per app, and compares each against `COVERAGE_MIN_LINES` (default 70) — a project-wide average is never consulted.
- Writes the per-app markdown table to `$GITHUB_STEP_SUMMARY` when set (that is the GitHub Actions job summary) and prints it either way; on failure emits a `::error::` annotation naming each app below threshold and exits 1, failing the workflow.

### secrets job (Gitleaks)

- `docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:latest detect --source /repo --config /repo/.gitleaks.toml --redact`
  - `--source /repo` — scans the repository (mounted read-write from the workspace) including its Git history;
  - `--config /repo/.gitleaks.toml` — uses the repository allowlist, which whitelists only the placeholder-only `.env.example` and the two test modules whose `NEW_PASSWORD` demo-fixture constant trips the generic-api-key rule;
  - `--redact` — never prints a matched secret in the log.
- Gitleaks exits 1 on any finding, which fails the job. `.env` itself is gitignored and never tracked; the only tracked env file is `.env.example`.

### docker job

- `docker build -t opengrc:ci .` — a broken Dockerfile or an unpipable requirements pin must fail the pull request, not a later deploy.

### Optional gated jobs: SonarQube and Snyk

GitHub's `secrets` context cannot appear in `if:` conditionals, so each job begins with a shell gate that maps the secret into an environment variable (`SONAR_TOKEN: ${{ secrets.SONAR_TOKEN }}`) and writes `enabled=true|false` to `$GITHUB_OUTPUT`; later steps use `if: steps.<id>.outputs.enabled == 'true'`. Without tokens the jobs complete with a skip note, keeping CI secret-free.

- `sonar` (needs `test`): checks out with `fetch-depth: 0` (full history for new-code detection and blame), downloads the `coverage` artifact, and runs `SonarSource/sonarqube-scan-action@v5` with `-Dsonar.qualitygate.wait=true` so a red SonarCloud/SonarQube quality gate fails the build. `sonar-project.properties` defines project key and organization, source packages, test locations, Python version, and `sonar.python.coverage.reportPaths=coverage.xml`.
- `snyk`: `snyk/actions/python@master` with `--severity-threshold=high --file=requirements.txt` scans the Python dependency tree for known vulnerabilities at high severity or above; the image is then rebuilt and `snyk/actions/docker@master` with `--file=Dockerfile` scans the container layers. A commented `snyk monitor` step exists for continuous UI tracking.

## 5. Acceptance criteria mapping

| Criterion | Where it is satisfied |
|---|---|
| Workflow exists at `.github/workflows/ci.yml` | Yes, with lint/test/secrets/docker plus gated sonar/snyk |
| Runs on pull requests; Python 3.12 | `on: pull_request` (main, Backend); `setup-python` pins 3.12 in every Python job |
| Ruff linting fails on errors | `lint` job; pyproject rule set |
| pytest against PostgreSQL with pgvector; never SQLite | `test` job service container and env |
| Temporary SECRET_KEY/DATABASE_URL; empty Groq key; no secret required | `test` job env block |
| Per-app ≥70% line coverage, enforced independently | `ci/check_coverage.py` with `COVERAGE_MIN_LINES=70` |
| Per-app coverage table in the job summary | `$GITHUB_STEP_SUMMARY` output of the script |
| Role-permission tests pass | `core/tests/test_view_rules.py`, `controls/tests/test_permissions.py` inside the pytest invocation |
| Organisation isolation incl. cross-organisation 404 | `test_other_organization_control_is_not_found_for_every_role` |
| Gitleaks scans and fails on secrets | `secrets` job with repository allowlist config |
| Evidence of successful CI execution | Green pull-request run and push run (links below) |
| Documentation | `docs/ci.md` and this walkthrough |

## 6. Evidence

- Local reproduction against `pgvector/pgvector:pg16`: migrations applied, pytest reported 70 passed in ~66s, per-app line coverage accounts 99.3% (141/142), controls 100%, core 98.0% (296/302), notifications 81.1% (43/53) — all above the 70% gate; ruff passed over all application targets; Gitleaks scanned 8 commits and reported no leaks with the repository allowlist.
- Pull request #2 run (all six jobs green): https://github.com/rehan-08/CTF_OpenGRC/actions/runs/51323297792
- Push-triggered run on Backend: https://github.com/rehan-08/CTF_OpenGRC/actions/runs/51323164727
- Pull request: https://github.com/rehan-08/CTF_OpenGRC/pull/2

## 7. Quick command reference

| Command | Meaning |
|---|---|
| `python manage.py migrate [--noinput]` | Create/alter database schema from Django migrations |
| `python manage.py migrate --check` | Exit nonzero if migrations are unapplied (used as a readiness wait) |
| `python manage.py collectstatic --noinput` | Copy static files into STATIC_ROOT for WhiteNoise |
| `python manage.py seed_demo --seed 42` | Deterministically rebuild demo data |
| `python manage.py schedule_reminders` | Register the daily django-q2 reminder schedule |
| `python manage.py qcluster` | Run the django-q2 background worker |
| `gunicorn opengrc.wsgi:application --bind 0.0.0.0:8000 --workers 3` | Serve the WSGI app |
| `docker compose up -d --build` | Build and start db, web, qcluster, mailpit |
| `docker compose --profile seed run --rm seed` | One-shot demo data load |
| `docker compose config --quiet` | Validate compose file without starting it |
| `pg_isready -U <user> -d <db>` | PostgreSQL readiness probe |
| `ruff check <targets>` | Lint Python targets |
| `coverage run --source=... --omit=... -m pytest ...` | Run tests under coverage measurement |
| `coverage report -m` / `coverage xml` / `coverage json` | Human, Sonar (XML) and script (JSON) coverage outputs |
| `python ci/check_coverage.py coverage.json` | Enforce per-app 70% line coverage and publish the table |
| `gitleaks detect --source /repo --config .gitleaks.toml --redact` | Full-history secret scan with repo allowlist |
| `docker build -t opengrc:ci .` | Build the application image |
