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

## 2. Start the database and the local mail inbox

```bash
docker rm -f opengrc-db 2>/dev/null
docker run -d --name opengrc-db -p 5432:5432 \
  -e POSTGRES_USER=opengrc -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" -e POSTGRES_DB=opengrc \
  pgvector/pgvector:pg16
docker rm -f mailpit 2>/dev/null
docker run -d --name mailpit -p 8025:8025 -p 1025:1025 axllent/mailpit
sleep 5
```

Mailpit's inbox is at http://localhost:8025. It is the only mail destination.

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
python manage.py test accounts controls notifications core ai -v 2
```

The tests create their own database and do not need the seed.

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

- Docker Compose file (one command for the whole stack)
- Sign-off rule: nobody signs as reviewer on work they signed as preparer
- Password reset and email verification (optional in the spec)
