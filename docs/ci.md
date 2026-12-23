# CI workflow

The pipeline lives in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml). It runs on every pull request targeting `main` or `Backend` and on every push to `Backend`, `main` and `master`, uses Python 3.12, and runs with `permissions: contents: read` only. Validation only: nothing deploys, and no GitHub secret is required to run it. Any failed step fails the workflow.

## Jobs and checks

| Job | What it does |
|---|---|
| `lint` | Ruff over the application packages (`accounts`, `controls`, `core`, `notifications`, `opengrc`, `ci`, `manage.py`), the raw-SQL guards from the architecture doc (`.raw(` and `cursor.execute` with f-strings are rejected), and a `docker compose config` sanity check. |
| `test` | The pytest suite against a `pgvector/pgvector:pg16` service container. SQLite is never substituted. Includes the role-permission tests and the organisation-isolation tests, among them the cross-organisation case where a Blue Heron user requests a Kestrel control and must receive 404 Not Found. |
| `secrets` | Gitleaks scans the full repository history for committed credentials, tokens and API keys and fails on any finding. It runs with the repository's `.gitleaks.toml` allowlist, which whitelists only the placeholder-only `.env.example` and two test modules that embed demo login passwords. |
| `docker` | Builds the Compose image so a broken Dockerfile fails the pull request. |
| `sonar` (optional) | SonarQube/SonarCloud analysis with the test job's coverage report. Runs only once the repository has a `SONAR_TOKEN` (and `SONAR_HOST_URL` for a self-hosted server). Skipped otherwise, so CI needs no secret. |
| `snyk` (optional) | Snyk scans of `requirements.txt` and the built Docker image at high severity or above. Runs only once `SNYK_TOKEN` exists. Skipped otherwise. |

## Test environment

The test job defines every credential it needs as temporary, non-production values:

- `DJANGO_SECRET_KEY=ci-only-throwaway-secret-key`
- `DATABASE_URL=postgresql://opengrc:ci-postgres@127.0.0.1:5432/opengrc`, backed by real PostgreSQL with pgvector
- `SEED_USER_PASSWORD=ci-demo-password`

Groq is isolated: `GROQ_API_KEY` and `GROQ_MODEL` are set to empty strings, the settings never read credentials from anywhere but the environment, and the test suite exercises Groq-dependent code paths only through mocks where they exist. CI therefore never makes a live Groq call and requires no Groq credentials. Email goes to a nonexistent local SMTP host, which the tests mock rather than deliver.

## Per-application coverage gate

A project-wide average can hide an untested application, so coverage is enforced per Django application. The test job runs:

```
coverage run --source=core,accounts,controls,notifications --omit="*/tests/*" \
  -m pytest accounts controls core notifications -v
coverage json
python ci/check_coverage.py coverage.json
```

`ci/check_coverage.py` groups the measured files by application (`accounts`, `controls`, `core`, `notifications`), excludes generated migrations and the tests themselves, and requires each application to reach at least 70% line coverage (`COVERAGE_MIN_LINES`). Any application below the threshold fails the workflow and is named in the error message. The script writes the per-application table into the GitHub Actions job summary (`$GITHUB_STEP_SUMMARY`), so every pull request shows coverage per app, not just an average.

## Secret hygiene

`.env` (and `.env.*` except `.env.example`), `.local/` and `private_media/` are gitignored and must never be committed; `.env.example` carries placeholders only. Gitleaks runs on every pull request to catch anything that slips through, and it scans the full history with a full checkout (`fetch-depth: 0`).

## Local reproduction

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check accounts controls core notifications opengrc ci manage.py
# with PostgreSQL with pgvector reachable on localhost:5432:
coverage run --source=core,accounts,controls,notifications --omit="*/tests/*" \
  -m pytest accounts controls core notifications -v
coverage json && python ci/check_coverage.py coverage.json
```
