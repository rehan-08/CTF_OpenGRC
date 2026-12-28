# openGRC

Audit-management app. Python 3.12, Django 5.2, PostgreSQL with pgvector, HTMX, Bootstrap 5 (vendored), django-q2 for background jobs. No JavaScript build step.

Architecture: [docs/architecture.md](docs/architecture.md)

## Option A: run everything with Docker Compose (recommended)

```bash
cp .env.example .env          # then edit the passwords
docker compose up --build
```

This starts PostgreSQL with pgvector, the web app, the background worker, Mailpit and the demo seed.

- App: http://localhost:8000/login/
- Mail inbox: http://localhost:8025

Stop with `Ctrl+C`, or `docker compose down` to stop and remove containers. `docker compose down -v` also deletes the database.

## Option B: run locally (for development)

Requires Python 3.12 and Docker (for PostgreSQL and Mailpit only).

```bash
cp .env.example .env && set -a && source .env && set +a

docker run -d --name opengrc-db -p 5432:5432 \
  -e POSTGRES_USER=opengrc -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" -e POSTGRES_DB=opengrc \
  pgvector/pgvector:pg16
docker run -d --name mailpit -p 8025:8025 -p 1025:1025 axllent/mailpit

python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python manage.py migrate
python manage.py seed_demo --seed 42
python manage.py schedule_reminders
```

Then in two terminals (with the environment loaded):

```bash
python manage.py qcluster     # background worker: invite and reminder emails
python manage.py runserver    # http://127.0.0.1:8000/
```

`seed_demo` rebuilds the demo data from scratch. Running it again gives the same data.

## Demo data

- **Kestrel Supply Co.:** 10 users, 11 controls, 5 evidence files (one per data check: payments, vendors, approvals, purchase orders, leavers).
- **Blue Heron Clinics:** 2 users, 1 control, 1 evidence file. Used to prove organizations are kept separate.
- **Planted problems:** 7 data problems in the evidence files, and 1 AI test file with a hidden instruction. The answer key is written to `.local/answer_key.json`, outside the database and git. Only the scorer reads it.

## Demo logins

Password: the value of `SEED_USER_PASSWORD`.

| Email | Organization | Role |
|---|---|---|
| dana.whitlock@kestrel.example | Kestrel Supply Co. | admin |
| marcus.oyelaran@kestrel.example | Kestrel Supply Co. | project_manager |
| priya.venkat@kestrel.example | Kestrel Supply Co. | auditor |
| ben.hartley@kestrel.example | Kestrel Supply Co. | viewer |
| lucy.brennan@kestrel.example | Kestrel Supply Co. | business_user |

Admins can invite users at `/invites/new/`. Five failed sign-ins lock an account for 15 minutes.

## Tests

```bash
python manage.py test accounts controls notifications core -v 1
```

The tests create their own database and do not need the seed.

## Not built yet

- Sign-off rule: nobody signs as reviewer on work they signed as preparer
- Password reset and email verification (optional in the spec)
- Audit records, project types and the AI features (see the tickets)
