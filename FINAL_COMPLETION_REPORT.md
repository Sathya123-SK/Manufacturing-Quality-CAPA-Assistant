# Final completion report — Healthcare Quality & Patient Safety CAPA Assistant (v3)

> **Not production-ready without independent security, privacy and operational validation.** This is a
> non-clinical, synthetic-data demonstration project. It has not had an independent security assessment, a
> real Docker build/run in an environment that has Docker installed, or a real browser UI click-through in
> this working environment. See "Deployment verification status" below for exactly what was and was not
> checked, and `docs/SECURITY_REVIEW.md` for the full, honest security limitations.

## Domain Adaptation and Scope

### Original manufacturing problem statement
The project originated as a **Manufacturing Quality Inspection and CAPA Assistant**. Its original problem context covered
manufacturing quality inspection, defect tracking, batch-related quality issues, historical quality records, root-cause
investigation, and corrective and preventive actions (CAPA). The supplied V3 archive documents the repository's evolution
as `main` (original manufacturing prototype), `development` (enhanced manufacturing version), and `healthcare-capa` (the
healthcare application). The archive does not provide a more detailed original manufacturing requirements specification;
the description above is limited to the stated project background and repository documentation.

### Reason for domain adaptation
The current application is titled **Healthcare Quality & Patient Safety CAPA Assistant**. Healthcare was selected as the
adapted domain because NovintiX operates in the medical technology domain. This is the rationale for the project's design
adaptation. The supplied files do not establish that NovintiX explicitly requested, reviewed, or approved the adaptation.

### Manufacturing-to-healthcare conceptual mapping
The following table describes how the original quality-management ideas are interpreted in the current healthcare
operational context. These are **conceptual mappings, not direct technical equivalents**.

| Original manufacturing concept | Healthcare operational interpretation |
|---|---|
| Product defects | Healthcare operational quality incidents |
| Inspection failures | Safety and quality reporting / observations |
| Production-related quality records | Healthcare incident records |
| Repeated manufacturing defects | Recurring healthcare operational issues |
| Historical quality records | Historical incident and CAPA records |
| Root-cause investigation | Healthcare operational quality investigation |
| Corrective-action plan | Healthcare CAPA plan |
| Quality engineer review | Quality Officer investigation and review |
| Production manager approval | Department Manager approval |
| Manufacturing quality cost | Estimated operational financial impact |

The application vocabulary and categories reflect healthcare operations, including infection prevention and control,
medical equipment safety, medication storage, patient-identification processes, sterilisation, documentation, facility
hazards, and administrative quality issues. The mapping does not mean the application has manufacturing inspection,
production, or batch-management functions.

### Retained CAPA principles
The application retains a structured incident-to-CAPA process: incident submission and classification support; investigation;
Quality Officer review; Department Manager decision; corrective and preventive action assignment and tracking; effectiveness
verification; closure acceptance; reopening when verification is ineffective; and activity/audit history. Human review and
approval remain part of the workflow. The recommendation layer provides suggestions; it does not autonomously investigate
or determine root cause.

### Implemented capabilities evidenced in this V3 archive
- Non-clinical operational incident reporting, categorisation, severity assessment, and optional JPG/PNG/WEBP evidence upload.
  Uploaded images are validated/sanitised and stored as evidence; the ML layer does not classify images.
- Local ML-assisted text category classification, confidence handling, transparent rule-based severity assessment,
  lexical retrieval of similar synthetic/reference and eligible facility incidents, and category-playbook suggestions.
  These outputs support users and require human judgement; they are not autonomous root-cause analysis.
- Investigation findings and conclusions, Quality Officer review, Department Manager approval/rejection, and revision flow.
- Corrective/preventive actions with owners, due dates, status tracking, and in-app overdue audit events.
- Structured effectiveness verification plans and recorded criteria/outcomes, closure acceptance, and reopening with
  prior-cycle history retained.
- User/role-based workflow controls, per-incident activity history, administrator audit log, dashboard, and SQLite
  persistence, as described elsewhere in this report.
- An operational financial estimate calculated from user-supplied affected quantity, rework cost per unit, downtime hours,
  and downtime cost per hour. It is a rule-based planning estimate, not an independently sourced or fully automated
  assessment of financial impact.

### Manufacturing-specific capabilities not implemented
The supplied application does not implement manufacturing production-line or product inspection, production batch/lot
traceability, manufacturing defect disposition, manufacturing process-control integrations, or manufacturing quality
inspection equipment integrations. The healthcare incident categories and workflow are not evidence of those capabilities.
The legacy database retains a `tickets` table and migration mappings for older manufacturing-era roles/statuses for
compatibility; this persistence detail does not mean the current user-facing application implements manufacturing workflows.

### Scope boundaries and prototype limitations
This is a **non-clinical, synthetic-data demonstration prototype**, not a clinically validated product or production-ready
hospital system. It does not diagnose, prescribe, recommend treatment, or make clinical decisions. The bundled classifier
and reference/training material are synthetic and have not been validated on real-world healthcare data. ML similarity is
lexical TF-IDF cosine similarity, not semantic embeddings; recommendations are playbook/rule-based suggestions. No LLM,
agentic AI system, or image-classification capability is implemented.

The privacy guard is heuristic and cannot guarantee that free text contains no identifying information; the README instructs
users not to enter patient identifiers or real patient information. The financial estimate depends on supplied inputs and
existing calculation rules. Other documented limitations include SQLite single-node operation, no e-mail notifications,
in-memory throttling, no automatic retention/archiving policy, and overdue processing on dashboard/list reads rather than
a background scheduler. Deployment, security, browser, and test-verification caveats remain as stated in the sections below
and in the linked security/test documentation.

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
