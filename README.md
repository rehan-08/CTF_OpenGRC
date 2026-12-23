# openGRC

Audit-management app. Python 3.12, Django 5.2, PostgreSQL with pgvector, HTMX, Bootstrap 5 (vendored, no build step), django-q2 for background jobs.

Architecture: [docs/architecture.md](docs/architecture.md)

## Requirements

- Python 3.12
- Docker (PostgreSQL with pgvector, and Mailpit)

## 1. Environment variables

Run once in each terminal:

```bash
export DJANGO_DEBUG=1
export POSTGRES_USER=opengrc POSTGRES_DB=opengrc POSTGRES_HOST=localhost POSTGRES_PORT=5432
export POSTGRES_PASSWORD=local-dev-only-change-me
export SEED_USER_PASSWORD='demo-password-change-me-123'
```

`SEED_USER_PASSWORD` is the password for every demo login. The seed refuses to run without it. Never commit real passwords.

## 2. Start the database, mail inbox, app and worker (Docker Compose)

```bash
cp .env.example .env   # then set POSTGRES_PASSWORD and SEED_USER_PASSWORD
docker compose up -d --build
docker compose --profile seed run --rm seed   # demo data, safe to rerun
```

The stack (see `compose.yaml`): `web` (gunicorn on http://127.0.0.1:8000/), `db` (pgvector/pgvector:pg16), `qcluster` (django-q2 worker), `mailpit` (inbox at http://localhost:8025, SMTP on 1025). Migrations and `collectstatic` run before `web` starts; `seed` loads the demo data and the reminder schedule on demand.

Mailpit's inbox is at http://localhost:8025. It is the only mail destination.

To run only the containers for local Python development (steps 3-5 below), keep the environment from step 1 but set `POSTGRES_HOST=localhost` and `EMAIL_HOST=localhost`.

<details>
<summary>Plain docker commands (equivalent, no Compose)</summary>

```bash
docker rm -f opengrc-db 2>/dev/null
docker run -d --name opengrc-db -p 5432:5432 \
  -e POSTGRES_USER=opengrc -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" -e POSTGRES_DB=opengrc \
  pgvector/pgvector:pg16
docker rm -f mailpit 2>/dev/null
docker run -d --name mailpit -p 8025:8025 -p 1025:1025 axllent/mailpit
sleep 5
```

</details>

## 3. Virtual environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 4. Tables, demo data, reminder schedule

```bash
python manage.py migrate
python manage.py seed_demo --seed 42
python manage.py schedule_reminders
```

`seed_demo` rebuilds the demo data from scratch, so it is safe to run again.

## 5. Run the background worker and the app

Two terminals, each with the environment from step 1 and the venv active:

```bash
python manage.py qcluster     # sends invite and reminder emails
python manage.py runserver    # http://127.0.0.1:8000/
```

## 6. Tests

```bash
python manage.py test accounts controls notifications core -v 2
```

The tests create their own database and do not need the seed.

CI (`.github/workflows/ci.yml`) runs on every pull request targeting `main` or `master`: ruff, the raw-SQL guards, the pytest suite against pgvector PostgreSQL, a per-application 70% line-coverage gate whose table lands in the job summary, a Gitleaks secret scan, and a build of the Docker image. It needs no GitHub secret and never calls the Groq API. Details: [docs/ci.md](docs/ci.md).

- **SonarQube / SonarCloud**: set `SONAR_TOKEN` (plus `SONAR_HOST_URL` only for self-hosted SonarQube). The scan reads `sonar-project.properties`, consumes the `coverage.xml` artifact from the test job, and fails the build on a red quality gate. The project key defaults to SonarCloud's `rehan-08_CTF_OpenGRC`; change it there if your server uses another key.
- **Snyk**: set `SNYK_TOKEN`. It scans `requirements.txt` and the built Docker image at high severity or above. Uncomment the `snyk monitor` step to keep the project tracked in the Snyk UI.

## Demo logins

Password: the value of `SEED_USER_PASSWORD`.

| Email | Organization | Role |
|---|---|---|
| dana.whitlock@kestrel.example | Kestrel Supply Co. | admin |
| marcus.oyelaran@kestrel.example | Kestrel Supply Co. | project_manager |
| priya.venkat@kestrel.example | Kestrel Supply Co. | auditor |
| ben.hartley@kestrel.example | Kestrel Supply Co. | viewer |
| lucy.brennan@kestrel.example | Kestrel Supply Co. | business_user |

Sign in at http://127.0.0.1:8000/login/. Admins can invite users at `/invites/new/`.

## Not built yet

- Sign-off rule: nobody signs as reviewer on work they signed as preparer
- Password reset and email verification (optional in the spec)
