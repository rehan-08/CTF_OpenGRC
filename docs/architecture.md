# openGRC Architecture

Version 3.0 · Python 3.12 · Django 5.2 · PostgreSQL with pgvector · Audience: team, mentor, reviewers

## 1. Purpose and scope

openGRC is an audit-management app. An internal audit team plans controls, collects evidence from business staff and records results.

The demo uses two organizations:
- **Kestrel Supply Co.** (fictional, about 420 staff) for the FY2026 Procure-to-Pay and Access Controls Audit.
- **Blue Heron Clinics** (fictional) to prove that data stays separated by organization.

In scope now: sign-in and roles, user administration, the control register, evidence upload with checks, email to a local test inbox, seed data, tests and documentation.

Out of scope now: control testing, issues, remediation, reports and the seven AI features. Each AI feature gets its own page in `docs/ai/`.

## 2. Stack

| Part | Choice |
|---|---|
| Language and framework | Python 3.12, Django 5.2 |
| Database | PostgreSQL with pgvector (embeddings for similar past issues) |
| Interface | Django templates, HTMX partials, Bootstrap 5 |
| JavaScript | No build step. HTMX and Bootstrap are served as static files |
| Background jobs | django-q2 with the PostgreSQL ORM broker |
| Files | Django file storage, private directory, never served as static |
| Email | Local test inbox only (Mailpit in Docker Compose) |
| Password hashing | Django's Argon2 hasher (argon2-cffi) |
| Logs | JSON to stdout, request ID on every line |

## 3. Structure

One Django project, `opengrc`, with these apps:

- `core`: organization model, soft delete, the organization-filter helper, the seed command
- `accounts`: sign-in, verification, password reset, roles, user administration
- `controls`: projects and the control register
- `evidence`: upload, checks, download
- `notifications`: email sent as background jobs
- `ai`: the seven AI features (later)

Views return full pages or HTMX partials. Forms validate input. Apps call each other through their public functions, never by reaching into another app's internals.

## 4. Data model

Every business table has an `organization` foreign key. Views get rows only through `Model.objects.for_org(request.user.organization)`, which refuses to run without an organization.

| Model | Key fields |
|---|---|
| Organization | name, slug |
| User (extends AbstractUser) | organization, role (admin, auditor, user), email (unique) |
| Project | organization, name, project_type, fiscal_year |
| Control | organization, project, code, title, owner. Code is unique per organization among live rows |
| Evidence | organization, control, uploaded_by, file, original_filename, sha256, size_bytes, status (PENDING, CLEAN, REJECTED) |

Soft delete: deleting sets `deleted_at`. The default manager hides deleted rows. Admins can restore them. Users and controls are never hard-deleted outside the seed.

## 5. Accounts and roles

- **Sign-in:** email and password with Django's built-in authentication and sessions. No JWT and no SSO. Sessions expire after 12 hours of inactivity and are renewed on each request. Logout is `POST /logout/` only.
- **Lockout:** five failed attempts within 15 minutes lock the account for 15 minutes. A locked account, an unknown email and a wrong password all return the same message.
- **Deactivated users:** cannot sign in. Their rows and history are kept.
- **Invites:** an admin invites a user by email. The link is single use, expires after 7 days, and only its SHA-256 hash is stored. The link is also shown on screen once. The email is sent by the django-q2 worker to the local test inbox (Mailpit).
- **Roles:** admin, project_manager, auditor, viewer, business_user. Every view checks the role on the server. A signed-in user with the wrong role gets 403. A record from another organization gets 404.
- **Reminders:** a daily django-q2 job emails each owner about open actions due within 7 days and about overdue ones. Action assignments send an email through `notifications.services.assign_action`.

| Role | Controls it can see | Invite users |
|---|---|---|
| admin | all in its organization | yes |
| project_manager | all in its organization | no |
| auditor | all in its organization | no |
| viewer | all in its organization | no |
| business_user | only controls it owns | no |

Not built yet: the sign-off rule (nobody signs as reviewer on work they signed as preparer), password reset and email verification (optional in the spec).

## 6. Security controls

- CSRF protection on every form. HTMX requests send the CSRF token in a header.
- Django ORM only. No SQL built from strings. CI rejects `.raw(` and `cursor.execute` with f-strings.
- Django templates escape output. A Content-Security-Policy header blocks inline scripts.
- Uploads: 10 MB limit (KAN-69 v2.3). Allowed types PDF, TXT, EML, CSV, XLSX, PNG and JPG, detected from the file's content and never its name. Text is extracted only from PDF, TXT, EML and CSV, with Python libraries. PNG, JPG and XLSX are stored but never read, and there is no OCR. Extracted text is saved unchanged. Files are stored under random names with no extension.
- Downloads go through a view that checks role and organization, then sends `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
- Secrets come from environment variables. The app refuses to start without `SECRET_KEY` outside development.
- Logs never contain passwords, tokens, session data, file contents or full email addresses.

## 7. Background jobs

django-q2 uses the PostgreSQL ORM as its broker, so no extra broker runs. Two job types:

- `send_email`: sends reminders, invitations, verification and reset emails.
- `check_evidence`: detects type, checks CSV structure, then marks the file CLEAN or REJECTED.

Jobs retry up to 3 times with backoff. A failed job is kept in the django-q2 failure table and logged with an error code. Each job checks the current status before acting, so a repeated run does nothing new.

The `qcluster` process runs as its own container from the same image.

## 8. Seed data (KAN-57)

`python manage.py seed_demo --seed 42` rebuilds all demo data from scratch. Migrations create the schema. The command only inserts rows.

- Faker is seeded with the given seed, and Faker is pinned to one version so output stays identical across machines.
- Same seed, same data. Record IDs are UUIDv5 values derived from natural keys.
- The command finishes in under 2 minutes.
- It refuses to run without `SEED_USER_PASSWORD`.

Counts: Kestrel has 10 users, 11 controls and 5 evidence files, one per data check (payments, vendors, approvals, purchase orders, leavers). Blue Heron has 2 users, 1 control and 1 evidence file. One AI test file with a hidden instruction is written to .local/ai_cases/.

Seven planted problems sit on P2P-02, P2P-04, P2P-05, P2P-06, INV-02, ITGC-02 and ITGC-03. The answer key is written to `.local/answer_key.json`, which is listed in `.gitignore`. Only the scorer reads it. It is never stored in the database or served by any view.

## 9. Testing

Django `TestCase`, run with `python manage.py test`. Must-have tests:

| Area | Test |
|---|---|
| Seed | Same seed gives identical plan. Different seed gives different data. Counts match. Rerun leaves no duplicates. Refuses without password. Finishes in under 2 minutes |
| Organization isolation | Blue Heron user gets not-found on a Kestrel control. `for_org(None)` raises |
| Soft delete | Hidden after delete. Visible after restore |
| Planted problems | Seven entries on distinct controls. Each planted row exists in its evidence file |
| Answer key | Problem identifiers appear in no database text field |
| Roles | Each list and detail view tested for each role and for no sign-in |
| Uploads | Wrong type rejected. Renamed file detected by content. Oversize rejected. Invalid CSV rejected |

CI runs ruff and the test suite on each pull request. Coverage target: 80% for core, accounts and evidence.

## 10. Logging and health

- One JSON line per event on stdout. Fields: timestamp, level, event, request ID, user ID, organization ID, route, status, duration.
- Middleware sets `X-Request-ID` and returns it in the error page, so a user can quote it.
- `DEBUG = False` in any deployed environment. Errors show a request ID only, never a stack trace.
- `/healthz` checks database reachability.

## 11. Deployment

Docker Compose services:
- `web`: gunicorn running Django
- `db`: PostgreSQL with pgvector
- `qcluster`: django-q2 worker, same image as `web`
- `mailpit`: local email inbox, SMTP on port 1025, web UI on port 8025

Migrations run before `web` starts. Setup steps are in README.md (a Docker Compose file is planned). Locally, run `python manage.py seed_demo --seed 42`.

## 12. Open decisions

| Ref | Question | Owner |
|---|---|---|
| D-1 | Hand-in date | Team and mentor |
| D-2 | Seed evidence count changed from 2 to 11 so each planted problem has its evidence. Confirm | Mentor |
| D-3 | Malware scanning: none in this build, only Python checks. Is that acceptable for the security CTF? | Mentor |
| D-4 | Login throttling with a cache versus a package such as django-axes | Team |
| D-5 | Evidence retention period | Mentor |

## Security controls for the audit chain and evidence (KAN-59, KAN-69)

- **Organization links:** every audit model refuses a link to a row in another organization (save raises `ValueError`). Tests cover each link.
- **Ratings and rounds:** risk, issue and sample ratings must be on the project type's scale, and a testing round must be one the project type allows. Enforced on save.
- **Action belongs to an Issue:** an action cannot exist without an issue, and the issue must be in the same organization.
- **Evidence download:** only CLEAN evidence is served. Another organization's file, or a business user's file on another owner's control, returns 404. The content type is the one detected at upload. Only PNG and JPG are shown inline. Responses send `nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`, and `Cache-Control: private, no-store`.
- **Request size:** a request whose declared body is over 11 MB (10 MB file plus form overhead) gets 413 before the view runs. Production must also cap the body at the reverse proxy (for example, nginx `client_max_body_size 11m`), because requests without a declared length are not covered by the application check.
- **Not yet built:** the audit pages (list, create, detail), the Report, custom fields, and the preview link on the control page.
