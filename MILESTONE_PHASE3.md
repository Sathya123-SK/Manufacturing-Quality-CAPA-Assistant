# Milestone: Phase 3 — structured verification, overdue tracking, recommendation filtering, Docker

Status: **complete and verified** (full test suite re-run after every change; a separate scripted smoke
test exercised the real HTTP server end to end — see "Verification" below).

## Scope
The Phase 3 task document (`NEXT_SESSION_PROMPT.md` at the start of this session) asked for: a structured
effectiveness-verification workflow in place of the free-text-only process; complete in-app overdue
action/verification tracking with audit events; tighter historical-recommendation filtering; and Docker
deployment completion including the Phase 1 volume-permission issue. Role capabilities, the CAPA lifecycle,
the recommendation engine's model and core API/frontend were already fully implemented in the Phase 2
checkpoint and are preserved unchanged except where noted.

## 1. Structured effectiveness verification (`app/workflow.py`, `app/db.py`, `app/main.py`, `app/static/app.js`)
- New table `verification_plans` (schema v5): measurable criteria (JSON list), a due date, status
  (`Open`/`Completed`), creator, timestamps, and an `auto_created` flag.
- `POST /api/incidents/{id}/verification-plan` (Quality Officer; while *Approved – Actions In Progress* or
  *Awaiting Effectiveness Verification*; one open plan per investigation cycle): 1–10 criteria, a future
  due date.
- Verification suggestions already produced by the rule-based recommendation engine (`PLAYBOOKS[...]
  ['verification']` in `app/knowledge.py`, surfaced via `ml.recommend`) are exposed as
  `verification_suggestions` on incident detail and offered with a "Use as criterion" button in the UI,
  exactly like the existing corrective/preventive suggestion buttons.
- `record_verification` now requires every plan criterion to be explicitly assessed (met / not met); an
  outcome of *Effective* is rejected (HTTP 400) while any criterion is unmet — the result is a decision
  that reflects the recorded criteria and evidence, not only the presence of a free-text note.
- **Backward compatibility**: calling `/verification` with no prior plan still works — an implicit plan
  with no criteria is created for it automatically (`auto_created=1`), so the pre-Phase-3 API and any
  existing integration keep working unchanged, which is also why none of the 255 Phase 2 tests needed to
  change for this part.
- **Separation of duties** ("where practical", per the task document): if the same Quality Officer who
  created an explicit plan tries to also record its outcome, the request is rejected (409) when another
  active Quality Officer exists; when none does, it is allowed and a `Separation of duties not enforced`
  audit event is logged so the exception is visible in the incident's own history, not silent.
- Verification history across reopened cycles was already recorded (the existing `verifications` table,
  one row per cycle); Phase 3 adds `plan_id`, `criteria_results` and `due_date` to each row so a closed
  incident's record shows exactly what was checked, not only the outcome and note.
- Closure is unaffected and remains gated on an *Effective* verification for the current cycle (Phase 2
  `resolve_incident` / closure logic, unchanged).

## 2. Overdue action and verification-plan tracking (`app/workflow.py::scan_overdue`)
Per-action overdue detection, dashboard overdue counts, and per-owner overdue lists already existed from
Phase 2 (`my_actions`, `dashboard`). What Phase 3 adds, per the task document's explicit instruction ("if
no email or background scheduling infrastructure exists, implement reliable in-app overdue tracking and
audit events — do not build an unnecessarily complex notification system"):
- `scan_overdue(con)` runs opportunistically on every `GET /api/dashboard` and `GET /api/incidents` call
  (the two endpoints any role hits routinely) rather than on a cron/scheduler that does not exist in this
  deployment. For each open action or verification plan whose due date has passed, it logs exactly one
  `Action overdue` / `Verification plan overdue` audit event and marks the row (`overdue_logged_at`) so it
  is never logged twice; an action overdue by more than 7 days additionally gets one `Action escalated —
  severely overdue` event (`escalated_at`), also exactly once.
- The dashboard now also reports `open_verification_plans` and `overdue_verification_plans`, shown as a KPI
  tile next to the existing overdue-actions tile.

## 3. Historical recommendation filtering (`app/workflow.py::_case_corpus`)
The task document listed five specific exclusions/behaviours; all five were checked against the Phase 2
code and two were not yet correct:
- **Fixed**: `'Pending Manager Approval'` was included in the retrievable-history status filter — a plan
  that has not yet been approved was being offered as if it were a validated example. Removed from the
  filter.
- **Fixed**: actions were pulled from *every* cycle of a ticket, so a reopened-and-superseded (ineffective)
  first-cycle action could still surface as a "suggested corrective action" for someone else's incident even
  after a second, successful cycle replaced it. Now only the ticket's current cycle's actions are used.
- Already correct and left unchanged: rejected plans are not retrievable (a `Rejected - Revision Required`
  ticket is not in the allowed-status list); the current incident excludes itself (`exclude=tid` in every
  caller); and only `root_cause`-populated, approved-or-further incidents are used at all.
- New tests: `tests/test_verification_plans.py::test_historical_recommendations_exclude_pending_approval_and_earlier_cycles`
  and `::test_historical_recommendations_use_only_the_approved_cycle_of_a_reopened_case`. Fixing this also
  required updating one Phase 2 test, `tests/test_workflow.py::test_facility_records_feed_retrieval`, whose
  fixture relied on the since-corrected "pending approval is retrievable" behaviour — the test itself and
  its assertion are unchanged, it now additionally calls manager approval before asserting retrievability,
  which is what the corrected behaviour actually requires.

## 4. Docker deployment completion
- **Fixed the Phase 1 volume-permission issue**: `docker-compose.yml` bind-mounted `./data` and
  `./uploads` from the host into a container that runs as a non-root user; a bind-mounted host folder keeps
  the host's own ownership, which practically never matches that user, so SQLite could not create its
  database file and uploads could not be written. Replaced with named volumes `capa_data` and
  `capa_uploads`, and added `VOLUME ["/app/data", "/app/uploads"]` to the `Dockerfile` (after the existing
  `chown -R capa:capa /app`) so Docker populates each named volume from the image's own, correctly-owned
  directory the first time it is created. This is reliable identically on Linux, macOS and Windows hosts,
  and does not depend on matching a host UID.
- `requirements.txt` pinned `scikit-learn==1.9.1`, a version that does not exist on PyPI (verified against
  the live package index in this session); corrected to `1.7.2`, the newest release available, and the full
  test suite was re-run against it (see "Verification"). Nothing else in `requirements.txt` needed a change.
- README gained a full "Docker deployment" section: prerequisites, environment configuration and secret
  generation, initial administrator creation, build/start/stop commands, health checks, container logs,
  persistent storage (with the volume-permission explanation above), database backup and restoration,
  upload backup, HTTPS and secure-cookie configuration, reverse proxy and proxy-header configuration, and a
  troubleshooting table.
- **Docker was not installed in this working environment**, so no real `docker build` / `docker compose up`
  was performed here. What was done instead: the `Dockerfile` and `docker-compose.yml` were reviewed
  line by line against the task's container-requirements checklist (suitable Python base image ✓, installs
  from `requirements.txt` ✓, runs the Starlette app through Uvicorn ✓, exposes port 8000 ✓, runs as a
  non-root user ✓, health check against `/api/health` ✓, `restart: unless-stopped` ✓, configuration and
  secrets via environment variables with no hardcoded production secret ✓, persistent named-volume storage
  ✓ as described above), and `docker-compose.yml` was parsed with PyYAML to confirm it is well-formed and
  that the named volumes are wired as intended. **A real Docker build and container run were not performed
  and this has not been verified on an actual Docker installation.**

## Tests
- `tests/test_verification_plans.py` — 11 new tests: plan validation (criteria required, future due date),
  duplicate-open-plan rejection, verification-suggestion prefill, criteria-must-be-assessed and
  effective-requires-all-met enforcement, the no-explicit-plan backward-compatible path, separation of
  duties (blocked with a second Quality Officer available, allowed and logged when sole), overdue
  detection/escalation and its idempotency, and both historical-filtering fixes.
- One existing test updated (`test_facility_records_feed_retrieval`, see above); no test removed, skipped or
  weakened.
- Full suite: **266 passed, 0 failed, 0 skipped** (Python 3.10.12 in this session's sandbox — the Phase 2
  checkpoint's own recorded environment was Python 3.12.3; both pin `starlette==1.7.0`). See
  `docs/TEST_RESULTS.md`.

## Verification
Beyond `pytest`, a scripted end-to-end smoke test (`httpx` against a real `uvicorn app.main:app` process,
not the in-process `TestClient` that the unit tests use) exercised: admin bootstrap via environment
variables, user creation, the full lifecycle from incident submission through investigation, Quality
Review, manager approval, **creating a verification plan**, completing actions, **recording a verification
against the plan's criteria**, manager closure, and the dashboard's new overdue-verification-plan counters
— all against the actual HTTP server and a real SQLite file, plus confirming `/`, `/static/app.js` and
`/static/style.css` are served correctly. **A real browser UI click-through was not performed** (no GUI
browser was available in this working environment) — this is the same limitation already recorded in
`docs/TEST_RESULTS.md` for Phase 2, now additionally confirmed not to have been closed in Phase 3 either.

## Known limits / follow-ups
- Separation of duties for verification is enforced only "where practical", per the task document: a
  single-Quality-Officer facility has no second reviewer to require, so the check is skipped there (and
  logged as skipped, not silently bypassed).
- Overdue detection and escalation run on read (dashboard/incident-list), not on a background schedule —
  by design, since no scheduler or e-mail infrastructure exists in this deployment and the task document
  explicitly said not to build one.
- Docker changes are statically reviewed only; they have not been exercised with a real `docker build` /
  `docker compose up` in this environment (see "Docker deployment completion" above).
- Real browser/UI click-through is still outstanding, as in Phase 2.
