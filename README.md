# Healthcare Quality & Patient Safety CAPA Assistant

A **non-clinical** web application for reporting, classifying, investigating and closing operational healthcare incidents
(hygiene lapses, equipment-maintenance gaps, facility hazards, documentation gaps, and similar) through a full
Corrective and Preventive Action (CAPA) lifecycle with human approval and an audit trail.

> **Not a clinical tool and not production-ready.** It makes no diagnosis, treatment or clinical decisions, has had no clinical
> validation, and has not had an independent security assessment. All bundled data is **synthetic**. Do not enter patient
> identifiers or real patient information.

## Problem statement
Quality teams often track incidents, root causes, corrective actions and follow-up in scattered spreadsheets, so actions go
unverified and repeat incidents are missed. This app gives one structured workflow: report → classify → investigate → plan → approve →
implement → verify effectiveness → close (or reopen), with each step attributed to a named user.

## Domain adaptation: manufacturing quality to healthcare operations
The project originated as a **Manufacturing Quality Inspection and CAPA Assistant**, concerned with quality inspection,
defect tracking, batch-related quality issues, historical quality records, root-cause investigation, and corrective and
preventive actions. The current V3 application is presented as a **Healthcare Quality & Patient Safety CAPA Assistant**.
Healthcare was selected as the adapted domain because NovintiX operates in the medical technology domain; this is the
project's design rationale, not a claim that NovintiX explicitly requested or approved the change.

The adaptation retains the original quality-management and CAPA principles—structured issue reporting, investigation,
human review and approval, action ownership and tracking, effectiveness verification, closure, and an audit trail—while
using them for non-clinical healthcare operational quality and patient-safety issues. Manufacturing terms are mapped
conceptually to healthcare operational terms; they are not direct technical equivalents. For example, product defects are
treated as operational quality incidents, and quality-engineer review is represented by Quality Officer investigation/review.
The current application does not implement manufacturing production-line inspection, batch traceability, or manufacturing
product-defect management. See [Domain Adaptation](docs/DOMAIN_ADAPTATION.md) for the detailed mapping, implemented scope,
and limitations.


## Features
- Incident reporting with optional JPG/PNG/WEBP evidence image (text and images only; no audio or video).
- ML-assisted category with visible confidence; low confidence requires Quality Officer confirmation.
- Transparent, rule-based severity (every fired rule is shown; overrides need a recorded reason).
- Similar-incident retrieval and rule-based recommendations (suggestions only).
- Planning-estimate calculator: `units × cost per unit + downtime hours × cost per hour`, e.g. 20 × ₹150 + 2 × ₹2,000 = **₹7,000**.
- Manager approval, rejection/revision, action tracking, closure acceptance, reopening.
- Structured effectiveness verification: a Quality Officer drafts a plan of measurable criteria and a due date
  (optionally seeded from the rule-based recommendation engine's verification suggestions) before the outcome is
  recorded; every criterion must be assessed, an Effective outcome requires all of them met, and — where another
  active Quality Officer exists — the plan's own creator cannot also be its sole verifier.
- In-app overdue tracking and escalation for actions and verification plans (audit events, dashboard counts and
  per-owner lists), with no e-mail or scheduler dependency.
- Per-incident activity history and admin audit log; dashboard computed from database records with empty-state handling.
- Account security: secure forgot-password via security questions, change password, administrator-assisted reset.

## Tech stack
Python 3.11+ · Starlette + Uvicorn · SQLite (`sqlite3`) · scikit-learn (TF-IDF + Logistic Regression) · Pillow · itsdangerous ·
vanilla JavaScript SPA with SVG charts (no CDNs). Why Starlette rather than FastAPI: see `docs/ARCHITECTURE_DECISION.md`.

## Architecture
`app/main.py` routes and middleware · `workflow.py` lifecycle, permissions, dashboard · `recovery.py` password recovery ·
`finance.py` estimates · `ml.py` + `knowledge.py` + `training_*.py` classifier, severity rules, retrieval, playbooks ·
`db.py` schema and migrations · `security.py` hashing, sessions, throttles · `images.py`, `validation.py` · `static/` UI ·
`tools/` ML evaluation · `tests/`. Business rules live in framework-independent modules; routes only authenticate, parse and delegate.

## Roles
| Role | Can |
|---|---|
| Hospital Staff | Report incidents; complete assigned actions; view own incidents |
| Safety Auditor | Report incidents; view own incidents |
| Quality Officer | View all; investigate; confirm category; override severity; plan actions; submit for approval; verify effectiveness; reopen |
| Department Manager | View all; approve/reject plans; accept or reject closure |
| Administrator | Manage users and roles; reset passwords; view audit log |

Permissions are enforced on the server by role **and** incident state.

## Workflow
Submitted → (More Information Required) → Under Investigation → Pending Manager Approval → (Rejected – Revision Required) →
Approved – Actions In Progress → Awaiting Effectiveness Verification → Pending Closure Acceptance → Closed.
An *Ineffective* verification moves it to Reopened – Investigation Required for a new action cycle; earlier cycles remain recorded.

A verification plan (criteria + due date) can be drafted once actions are approved, and is completed when the outcome is
recorded against it; calling the verification endpoint directly with no plan still works (an implicit plan with no criteria
is created for it), so the planning step is an enhancement, not a hard requirement of the API.

## ML methodology and limitations
TF-IDF (word 1–2-grams + character 3–5-grams) → Logistic Regression (balanced) trained on 423 synthetic sentences across 9 categories.
Confidence below 0.45 is flagged for human confirmation. Full per-category precision/recall/F1, confusion matrices, leakage and duplicate
checks and configuration comparison: `docs/ML_EVALUATION.md` (regenerate with `python -m tools.evaluate_model`).
Reported: 5-fold cross-validation accuracy **0.842**; a separate 72-sentence hold-out **0.944**. The hold-out is small and written in a
similar style, so the cross-validated figure is the more conservative one. **These numbers describe synthetic text only and do not predict
real-world performance.** The model is lexical: it does not understand context, and it analyses no images.

## Financial methodology
Decimal arithmetic with strict parsing (commas, ₹ and "Rs" accepted; negatives, NaN and oversized values rejected). Zero and empty are
distinct from missing. Missing figures are shown as *incomplete*, and historical records with only a stored total are labelled
*legacy total*. The same function feeds the detail page, manager review and dashboard. All figures are **operational planning estimates,
not accounting values.**

## Windows installation (PowerShell)
```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python create_admin.py
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Linux/macOS: `python3 -m venv .venv && source .venv/bin/activate`, then the same commands. Open http://127.0.0.1:8000.
## Docker deployment

### Prerequisites
Docker Engine 24+ (or Docker Desktop on Windows/macOS) with the Compose plugin (`docker compose version`).
No other local Python/package install is needed — the image installs everything itself.

### Environment configuration and secret generation
Copy `.env.example` to `.env` next to `docker-compose.yml` and fill in real values (`.env` is listed in
`.gitignore` and `.dockerignore` — never commit it). At minimum, set `CAPA_SECRET_KEY`:
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste the output into CAPA_SECRET_KEY
```
If `CAPA_SECRET_KEY` is left unset, a key is generated once into the `capa_data` volume (`data/.secret_key`)
and reused on restart — fine for a single instance, but set it explicitly before running more than one.

### Initial administrator creation
Either set `CAPA_ADMIN_EMAIL` / `CAPA_ADMIN_PASSWORD` in `.env` before the first start (the app bootstraps
that one administrator automatically if no users exist yet), or run the interactive script inside the
running container once it is up:
```bash
docker compose exec capa python create_admin.py
```

### Build and start / stop commands
```bash
docker compose build          # build the image
docker compose up -d          # start in the background
docker compose ps              # confirm it is "healthy" (see Health checks below)
docker compose down            # stop and remove the container (named volumes are kept)
```
Open http://localhost:8000 (or the host/port you mapped).

### Health checks
The image defines a `HEALTHCHECK` that polls `/api/health` from inside the container every 30s, and
`docker-compose.yml` mirrors the same check so `docker compose ps` and `docker inspect` report
`healthy`/`unhealthy` directly:
```bash
docker inspect --format='{{json .State.Health}}' healthcare-capa-assistant
```

### Container logs
```bash
docker compose logs -f capa        # follow
docker compose logs --tail=200 capa
```

### Persistent storage (named volumes, not host bind-mounts)
`docker-compose.yml` mounts two **named volumes**, `capa_data` (`/app/data` — the SQLite database and the
generated secret key) and `capa_uploads` (`/app/uploads` — evidence images), instead of bind-mounting host
folders. This is a deliberate fix for a permission problem identified in an earlier phase: the container
runs as a non-root user (`capa`), and a bind-mounted host folder keeps the *host's* ownership, which
practically never matches that user — so SQLite could not create its database file and uploads could not
be saved. A Docker named volume has no pre-existing host ownership to conflict with, so on first use
Docker populates it from the image's own `/app/data` and `/app/uploads` (which the `Dockerfile` already
`chown`s to `capa:capa`), and every later write from the non-root process succeeds. This is reliable the
same way on Linux, macOS and Windows hosts, and the following checklist is satisfied by it directly: SQLite
can create and write the database (no permission error on first start); uploaded evidence can be stored;
both directories exist at startup (`mkdir -p` in the `Dockerfile`, populated into the volume on first use);
the application user has the permissions it needs (it owns the volume's content); and the database and
uploads survive container restarts and `docker compose down` / `up` cycles (a named volume is only removed
by an explicit `docker compose down -v` or `docker volume rm`).

### Database backup and restoration
```bash
# Backup: copy the live database out of the named volume into ./backups on the host
mkdir -p backups
docker run --rm -v capa_data:/data -v "$(pwd)/backups:/backup" alpine \
  cp /data/capa.db /backup/capa-$(date +%Y%m%d-%H%M%S).db

# Restore: stop the app, copy a backup file back in, then start again
docker compose stop capa
docker run --rm -v capa_data:/data -v "$(pwd)/backups:/backup" alpine \
  cp /backup/capa-20261201-120000.db /data/capa.db
docker compose start capa
```
The application also keeps its own `*.pre-v<N>.bak` file inside `capa_data` before any in-place schema
migration (see "Database initialisation and migration" above) — that is a safety net for the migration
itself, not a substitute for the external backups above.

### Upload backup
Evidence images live in the `capa_uploads` volume and are backed up/restored the same way:
```bash
docker run --rm -v capa_uploads:/data -v "$(pwd)/backups:/backup" alpine \
  tar czf /backup/uploads-$(date +%Y%m%d-%H%M%S).tar.gz -C /data .
```

### HTTPS and secure-cookie configuration
This container serves plain HTTP on port 8000; put a TLS-terminating reverse proxy in front of it for any
real deployment (see below) and set `CAPA_COOKIE_SECURE=1` in `.env` so the session cookie is marked
`Secure` once traffic actually arrives over HTTPS. Do not set it to `1` while still testing over plain
HTTP — the browser will then refuse to send the cookie back and login will appear to silently fail.

### Reverse proxy and proxy-header configuration
Example Nginx server block terminating TLS and forwarding to the container:
```nginx
server {
    listen 443 ssl;
    server_name capa.example.org;
    ssl_certificate     /etc/ssl/certs/capa.example.org.pem;
    ssl_certificate_key /etc/ssl/private/capa.example.org.key;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
The application does not currently trust `X-Forwarded-*` headers for anything security-sensitive (no
behaviour depends on the client IP beyond its own in-memory throttles — see `docs/SECURITY_REVIEW.md`), so
no extra `ProxyHeadersMiddleware` configuration is required for correctness; it is still good practice to
keep the proxy on a private network or otherwise ensure the app is not reachable except through it.

### Troubleshooting
| Symptom | Likely cause / fix |
|---|---|
| `sqlite3.OperationalError: unable to open database file` on first start | You are bind-mounting a host folder instead of using the `capa_data`/`capa_uploads` named volumes from `docker-compose.yml` — see "Persistent storage" above. |
| `docker compose ps` shows `unhealthy` | Check `docker compose logs capa` for a startup exception (commonly a missing/invalid `CAPA_SECRET_KEY` placeholder value, which is rejected on purpose). |
| Login appears to succeed but the next request is logged out | `CAPA_COOKIE_SECURE=1` while still testing over plain HTTP — set it back to `0` until HTTPS is actually in front of the app. |
| Changes to `app/static/*` don't appear | Rebuild the image (`docker compose build`) — static files are baked into the image, not bind-mounted. |
| Need a clean slate | `docker compose down -v` removes the named volumes too (irreversible — back up first). |


## Environment variables
See `.env.example`. No `.env` loader is bundled; set variables in your shell or process manager.
| Variable | Purpose |
|---|---|
| `CAPA_SECRET_KEY` | Session signing key. If unset, a random key is generated once into `data/.secret_key`. The placeholder value is rejected. |
| `CAPA_COOKIE_SECURE` | `1` when served over HTTPS |
| `CAPA_ADMIN_EMAIL`, `CAPA_ADMIN_PASSWORD` | Optional first-run administrator bootstrap |
| `CAPA_DB_PATH`, `CAPA_UPLOAD_DIR` | Storage overrides (default `data/capa.db`, `uploads/`) |

## Database initialisation and migration
The database is created on first start. Upgrading an existing database (schema v3): a `*.pre-v3.bak` backup is written, the migration is
first **dry-run on a temporary copy** (row counts and integrity check), and only then applied to the real file. Migrations are additive;
users and incidents are preserved. Keep your own backups as well.

## Demo accounts
No accounts ship with a fixed password. `python create_admin.py` creates your administrator. `python seed_demo.py` (only on an empty
database) loads 8 synthetic incidents with synthetic illustrations and four users (`hospital_staff@`, `safety_auditor@`,
`quality_officer@`, `department_manager@demo.example`) and **prints a random shared password once**. Demo users are for local testing only.

## Running the tests
```bash
pip install -r requirements-dev.txt
python -m pytest -q tests
```
Tests use temporary databases and uploads only. Latest recorded result: see `docs/TEST_RESULTS.md` (see that file for the current count).

## Security
Summary and honest limitations are in `docs/SECURITY_REVIEW.md`. Key limits: security-question recovery is weaker than e-mail/MFA; **e-mail
recovery is not implemented**; throttles are in memory; no retention policy or encryption at rest; coarse role scoping.

## Screenshots
`docs/screenshots/`: `dashboard.png`, `incidents.png`, `incident_detail.png`, `mobile_dashboard.png` (synthetic demo data).

## Repository evolution
`main` = original manufacturing prototype · `development` = enhanced manufacturing version · `healthcare-capa` = this healthcare app.
This archive was prepared without Git access: place the files on `healthcare-capa` yourself and do not commit `.env`, databases,
secret keys, uploads, caches or virtual environments (`.gitignore` covers them).

## Known limitations
Synthetic-only training data · Department Managers are not scoped by department · SQLite single node · no e-mail notifications ·
privacy filter is heuristic · request-size limit relies on `Content-Length` · no automatic data retention · overdue detection and
the historical-recommendation filter run opportunistically on dashboard/list reads rather than on a background schedule (there is
none, by design — see FINAL_COMPLETION_REPORT.md) · separation of duties for verification is not enforced when only one active
Quality Officer exists.

## Future enhancements
E-mail/MFA recovery · department scoping · real de-identified labelled data and re-evaluation · persistent rate limiting ·
retention and archiving · optional FastAPI port with the existing tests as the acceptance suite · CSV export.
