# Healthcare Quality & Patient Safety CAPA Assistant

A non-clinical healthcare quality-management web app: report operational incidents, classify and prioritise them,
retrieve similar past incidents, investigate, estimate financial impact, obtain Department Manager approval, track
corrective and preventive actions (CAPA), verify effectiveness, reopen if ineffective, and close with a full audit history.

> **Scope.** Operational and process incidents only. No diagnosis, treatment, prescribing or clinical decisions.
> Do not enter patient-identifiable information (a heuristic filter rejects common identifier formats).
> All bundled data is **synthetic**.

## Important technical note
This project grew from a FastAPI prototype. FastAPI could not be installed in the build environment, so the HTTP layer
is written on **Starlette** (the ASGI toolkit FastAPI is built on), served by Uvicorn. Everything was executed and tested
there. Routes, cookie-session auth, SQLite and the vanilla-JS front end keep the original architecture.

## Features
- 9 healthcare categories; roles: Hospital Staff, Safety Auditor, Quality Officer, Department Manager, Administrator.
- Lifecycle: Submitted → (More information) → Under Investigation → Pending Manager Approval → (Rejected → revise) →
  Approved – Actions In Progress → Awaiting Effectiveness Verification → Pending Closure Acceptance → Closed;
  an *Ineffective* verification reopens the incident for a new action cycle (earlier cycles stay in the record).
- Server-enforced role + state permissions; per-incident activity history; admin audit log.
- Financial estimate: `units affected × rework cost per unit + downtime hours × downtime cost per hour` (Decimal arithmetic,
  strict input parsing). Example: 20 × ₹150 + 2 h × ₹2,000 = ₹3,000 + ₹4,000 = **₹7,000**.
- Dashboard from live database records: KPIs, severity donut, category / status bars, 6-month trend, attention list, activity.
- Evidence images: JPG/PNG/WEBP, ≤5 MB, content-sniffed and re-encoded (EXIF stripped), served only to authorised users.
- Responsive teal/blue UI with sidebar navigation; no external CDNs.

## AI / ML (all local, no API keys)
| Capability | Implementation |
|---|---|
| Classification | TF-IDF (word 1–2-gram + char 3–5-gram) + Logistic Regression, 315 synthetic sentences, 9 classes |
| Confidence | Top probability shown; below **45%** (or no known vocabulary) → *low confidence*, Quality Officer must confirm category |
| Severity | Transparent additive rules (baseline per category, modifiers, critical triggers); every fired rule is displayed; Quality Officer may override with a recorded justification |
| Similar incidents | TF-IDF cosine similarity over 18 synthetic reference cases + this facility's investigated incidents (lexical; **not** a vector DB, no embeddings) |
| Recommendations | Category playbooks + actions of retrieved cases; one click copies a suggestion into the action form |

Measured accuracy (computed at runtime, shown in the app under *Model and safety notes*): **82.2 %** by 5-fold stratified
cross-validation on the synthetic training set. This is **not** clinical validation and will not predict real-world accuracy.
On that CV, predictions at ≥45 % confidence were ≈93 % correct while ≈37 % of cases were routed to manual review.
Not implemented: image analysis, LLMs, external AI, embeddings.

## Install
Requires Python 3.11+ (verified on 3.13).
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python create_admin.py                                  # create the first administrator
```
Optional: `python seed_demo.py` loads synthetic demo users and incidents (random password printed once; refuses to run if incidents exist).

## Run
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000. Self-signup creates Hospital Staff or Safety Auditor accounts; the administrator creates
Quality Officer and Department Manager accounts in *Administration*. See `.env.example` for configuration
(`CAPA_SECRET_KEY`, `CAPA_COOKIE_SECURE=1` behind HTTPS, storage paths).

## Test
```bash
pip install -r requirements-dev.txt
python -m pytest -q tests
```
Result in the build environment: **102 passed**. Coverage: finance (incl. the exact brief scenario through form → DB → API),
ML/severity/retrieval, authentication and permissions for every role, full lifecycle + reopen + rejection paths, state
enforcement, image-upload attacks, privacy filter, legacy-database migration, dashboard-vs-database consistency.
Additionally a Playwright browser run (not shipped) drove the UI end-to-end: report → ₹7,000 preview/result/detail →
investigate → assign → approve → complete → ineffective verification → reopen; XSS payloads rendered inert; mobile width had no horizontal scroll.

## Migration from the manufacturing app
On first start the schema is upgraded additively (`PRAGMA user_version`), a `*.pre-v2.bak` copy is written first, legacy roles
map to the new ones (quality_controller→Quality Officer, manager/financial_advisor→Department Manager, customer→Hospital
Staff, inspector→Safety Auditor), legacy statuses are mapped, and old rows are kept (flagged *legacy*). A `quality.db` in the
project root is copied (not moved) to `data/capa.db`.

## Layout
`app/main.py` routes · `workflow.py` lifecycle rules · `ml.py` classifier/severity/retrieval · `knowledge.py`,`training_extra.py`
synthetic data · `finance.py` · `db.py` · `security.py` · `images.py` · `validation.py` · `static/` UI · `tests/` · `docs/AUDIT_REPORT.md`.

## Known limitations
- Classifier trained on short synthetic sentences; real reports will be noisier. Low-confidence routing exists for this reason.
- Department Managers see all departments (no per-department scoping); one Quality Officer pool.
- SQLite, single-node; login throttle is in-memory (per process). No email notifications, no CSV export.
- The privacy filter is a pattern heuristic and cannot guarantee anonymity; free text is still the reporter's responsibility.
- Request-size limit relies on `Content-Length`; run behind a reverse proxy that enforces body limits in production.
- Original FastAPI code could not be executed here, so the financial bug root cause is established by code analysis (see docs).
