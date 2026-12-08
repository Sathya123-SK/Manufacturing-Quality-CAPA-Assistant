# Final completion report — Healthcare Quality & Patient Safety CAPA Assistant (v3)

> **Not production-ready without independent security, privacy and operational validation.** This is a
> non-clinical, synthetic-data demonstration project. It has not had an independent security assessment, a
> real Docker build/run in an environment that has Docker installed, or a real browser UI click-through in
> this working environment. See "Deployment verification status" below for exactly what was and was not
> checked, and `docs/SECURITY_REVIEW.md` for the full, honest security limitations.

## Completed functionality
The full CAPA lifecycle described in the README is implemented and tested end to end: incident reporting
(with ML-assisted category and rule-based severity, transparent and overridable), investigation with Quality
Review, manager approval/rejection, corrective and preventive action assignment and tracking, **structured
effectiveness verification** (criteria-based plans, not only free text), manager closure acceptance,
reopening with full multi-cycle history preservation, per-incident activity history and an admin audit log,
sharing, cancellation/resolution, and account security (security-question recovery, change password,
administrator-assisted reset). Phase 3 of this session added the verification-plan workflow, in-app overdue
action/verification tracking with audit events, two historical-recommendation-filtering corrections, and a
Docker deployment fix — detailed in `MILESTONE_PHASE3.md`.

## Workflow architecture
`Submitted → (More Information Required) → Under Investigation → Pending Quality Review → (Correction
Required) → Pending Manager Approval → (Rejected – Revision Required) → Approved – Actions In Progress →
Awaiting Effectiveness Verification → Pending Closure Acceptance → Closed`, with `Reopened – Investigation
Required` restarting the cycle after an Ineffective verification while every earlier cycle's actions and
verification record remain in place. All business rules and state checks live in `app/workflow.py`
(framework-independent); `app/main.py` only authenticates, parses and delegates. See README "Architecture"
and "Workflow" for the full description, and `docs/ARCHITECTURE_DECISION.md` for why Starlette rather than
FastAPI.

## Roles and permissions
Hospital Staff, Safety Auditor, Quality Officer, Department Manager, Administrator — capabilities exactly as
listed in the README's "Roles" table, enforced on the server by role **and** incident state (never only by
hiding a button in the frontend). Department Managers are scoped to their assigned department(s) unless
granted `facility_access`; this is not changed in Phase 3.

## Database migrations
SQLite, schema version 5 as of this session (was 4 at the Phase 2 checkpoint): Phase 3 added the
`verification_plans` table and three columns on `verifications` (`plan_id`, `criteria_results`, `due_date`)
and two on `actions` (`overdue_logged_at`, `escalated_at`), all additive. Migration is backup-then-dry-run:
a `*.pre-v5.bak` file is written before anything is touched, the migration is rehearsed on a temporary copy
first (row counts and `PRAGMA integrity_check` compared before/after), and only then applied to the real
file. `tests/test_v3_enhancements.py::test_v3_to_v4_migration_preserves_all_records` exercises this against
`dbmod.SCHEMA_VERSION` dynamically, so it continues to cover the migration path as the schema version moves.

## Recommendation engine
Preserved unchanged: TF-IDF (word 1–2-grams + character 3–5-grams) → Logistic Regression (balanced),
rule-based severity, category playbooks (containment/corrective/preventive/**verification** suggestions),
similar-historical-incident retrieval, confidence warnings. Phase 3 did not retrain or replace the model; it
corrected two gaps in which historical incidents feed that retrieval (`app/workflow.py::_case_corpus`):
`Pending Manager Approval` incidents are no longer treated as validated historical examples, and only a
ticket's current (approved) investigation cycle's actions are used, not an earlier, superseded cycle. The
existing verification-suggestion list (already produced by `ml.recommend`) is now additionally surfaced as a
starting point when drafting a verification plan, with the same "use as" affordance as the existing
corrective/preventive suggestions.

## Security controls
Unchanged from Phase 2 (`docs/SECURITY_REVIEW.md` is the authoritative, honest summary): secure-question
password recovery (weaker than e-mail/MFA, which is not implemented), server-side authorization on every
sensitive endpoint, file-upload validation (type/size/content, EXIF stripped), heuristic PII guard on free
text, in-memory throttles (not persistent across restarts), no retention policy or encryption at rest. Phase
3 added one new authorization-relevant rule: a verification plan's own creator cannot also be its sole
verifier when another active Quality Officer exists (separation of duties), enforced server-side in
`record_verification`, not only suggested in the UI.

## Docker deployment
`Dockerfile` and `docker-compose.yml` reviewed and fixed in this session (Phase 1 had flagged, but not
fixed, a volume-permission problem): the compose file now uses named volumes (`capa_data`, `capa_uploads`)
instead of host bind-mounts, and the `Dockerfile` declares them as `VOLUME`s after `chown`-ing their paths to
the non-root `capa` user, so a fresh volume is populated with correct ownership on first use regardless of
host OS. `requirements.txt`'s `scikit-learn` pin was corrected from a non-existent version (`1.9.1`) to the
newest one actually available (`1.7.2`), and the full test suite was re-run against it. See README's "Docker
deployment" section for the full build/run/backup/troubleshooting documentation this session added.

## Test results
**266 passed, 0 failed, 0 skipped** (Python 3.10.12 in this session, Starlette 1.7.0). Full breakdown and
history in `docs/TEST_RESULTS.md`. No test was removed, skipped or weakened at any point in this session; one
existing test was updated to match a corrected (not weakened) behaviour, documented in `MILESTONE_PHASE3.md`.

## Known limitations
- Synthetic-only training data; the ML methodology numbers describe synthetic text only.
- Department Managers are not scoped by department unless explicitly granted a department or facility
  access (unchanged from Phase 2; an intended behaviour, not a defect).
- SQLite single-node; no horizontal scaling.
- No e-mail notifications of any kind (overdue tracking is in-app audit events only, by design — see
  below).
- The PII/privacy guard on free text is heuristic, not a guarantee.
- The request-size limit relies on the `Content-Length` header.
- No automatic data retention/archiving policy.
- Separation of duties for verification is not enforced when only one active Quality Officer exists in the
  facility (logged, not silently skipped).
- Overdue detection runs opportunistically on dashboard/incident-list reads, not on a background schedule —
  there is no scheduler or e-mail infrastructure in this deployment, and the task for this session explicitly
  said not to build one.

## Features not implemented
- E-mail/MFA account recovery (README "Future enhancements", unchanged).
- A persistent (cross-restart) rate limiter — throttles are in-memory only.
- CSV export of incidents.
- Any background job scheduler — overdue tracking and escalation are read-time, idempotent audit events
  instead (see "Known limitations").
- An optional FastAPI port (mentioned as a future enhancement in the README; out of scope for this session).

## Deployment verification status
| Item | Status |
|---|---|
| Full automated test suite | Run in this session: 266 passed, 0 failed, 0 skipped. |
| Scripted HTTP smoke test against a real running server | Run in this session (`httpx` against `uvicorn`, not the pytest `TestClient`): full lifecycle including the new verification-plan endpoints, admin bootstrap, static file serving. Passed. |
| Real browser UI click-through | **Not performed** — no GUI browser was available in this working environment. |
| Real `docker build` / `docker compose up` | **Not performed** — Docker is not installed in this working environment. `docker-compose.yml` was parsed with PyYAML to confirm it is well-formed; the `Dockerfile` and compose file were reviewed line by line against the stated container requirements. |
| Independent security assessment | **Not performed.** See `docs/SECURITY_REVIEW.md` for the project's own honest self-assessment. |
| Real-world (non-synthetic) ML accuracy | **Not assessed** — all training and evaluation data is synthetic by design (see README). |
