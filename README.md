# openGRC

Audit-management app. Python 3.12, Django 5.2, PostgreSQL with pgvector, HTMX, Bootstrap 5. No JavaScript build step.

Architecture: [docs/architecture.md](docs/architecture.md)

## Run locally

```bash
docker run -d --name opengrc-db -p 5432:5432 \
  -e POSTGRES_USER=opengrc -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" -e POSTGRES_DB=opengrc \
  pgvector/pgvector:pg16
python manage.py migrate
python manage.py seed_demo --seed 42
python manage.py runserver
```

Set `POSTGRES_PASSWORD`, `SEED_USER_PASSWORD` and `DJANGO_DEBUG=1` in your shell first (see the setup notes).

## Demo logins

Password: the value of `SEED_USER_PASSWORD`.

| Email | Organization | Role |
|---|---|---|
| dana.whitlock@kestrel.example | Kestrel Supply Co. | admin |
| priya.venkat@kestrel.example | Kestrel Supply Co. | auditor |
| lucy.brennan@kestrel.example | Kestrel Supply Co. | user |

## Tests

```bash
python manage.py test core
```
