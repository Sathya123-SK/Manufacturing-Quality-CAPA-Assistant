# Work log (v2)
1. Verified the uploaded ZIP equals the v1 delivery; ran 102 baseline tests.
2. A: recovery module, schema v3 (backup + dry-run), token_version session invalidation, UI, 30 tests.
3. B: audited lifecycle and roles; added 11 tests; no defects.
4. C/G: healthcare seed data with synthetic illustrations; dashboard checks; charts moved to a 2x2 grid.
5. D/E: evaluation tool, hold-out set, severity rule M6, finance edge cases and legacy totals.
6. F: security tests, login timing fix, docs/SECURITY_REVIEW.md, docs/ARCHITECTURE_DECISION.md.
7. Docs rewritten; full suite 209 passed; clean-extraction test and packaging.

# Phase 2 (v3) - authorization / workflow bypass fixes
1. resolve_incident: now only possible at "Pending Closure Acceptance" and re-checks investigation acceptance, completed current-cycle actions and an Effective verification; returns 409 listing missing stages otherwise. "resolve_incident" is only offered in available_actions at that stage.
2. submit_for_approval: requires investigation_accepted (Quality Review accepted); "submit_for_approval" only offered once accepted. Manager rejection -> resubmit still needs no second review; reopen/start_investigation resets acceptance as before.
3. Department managers: facility-wide access only with facility_access=1. A manager with no assigned department no longer gets it by default (existing unassigned managers must be granted a department or facility access by an admin).
4. Tests: tests/test_phase2_bypass_fixes.py (13 cases). Existing tests/seed_demo.py updated to pass Quality Review before approval; shared test manager given explicit facility_access.

# Session resumed from ZIP checkpoint (Healthcare_CAPA_V3_Phase2.zip)
1. Extracted to a fresh working directory; V2 and the earlier ZIPs not used. Nothing pushed to GitHub.
2. The previous session's workspace changes were NOT in the ZIP: no MILESTONE_PHASE2.md, stale status docs (v2, 209 tests), security.py corruption still present.
3. Baseline: 227 passed, 1 failed (test_recovery.py::test_answer_normalisation_is_consistent). Installed pinned dependencies.
4. Root cause: apostrophe translate table in app/security.py had literal "?" bytes instead of typographic apostrophes, so curly apostrophes became separators.
5. Fixed app/security.py (escape-based table, U+00B4 omitted because NFKC decomposes it first, legacy-hash-compatible verify_answer). Full-project scan for corruption: only two double-encoded em dashes in app/main.py docstrings; fixed. app.js/index.html intact.
6. Added tests/test_phase2_unicode_normalisation.py (27 cases incl. fixed hash vectors and a mojibake guard; fails 10 ways on the original files).
7. Rewrote MILESTONE_PHASE2.md, PROJECT_STATUS.md, NEXT_SESSION_PROMPT.md, docs/TEST_RESULTS.md; README test-count line.
8. Full suite: 255 passed, 0 failed, 0 skipped. Packaged Healthcare_CAPA_V3_Phase2_Corrected.zip.

# Phase 3 (v3) - structured verification, overdue tracking, recommendation filtering, Docker
1. Verified the Phase 2 checkpoint independently: 255 passed, 0 failed (scikit-learn 1.9.1 as pinned does
   not exist on PyPI; substituted 1.7.2, the newest available, for this verification and for the fix below).
   Backup written to backups/ before any change.
2. Verification plans: new `verification_plans` table (schema v4 -> v5); `POST .../verification-plan`
   (criteria + due date, Quality Officer, one open plan per cycle); `record_verification` now requires every
   criterion to be assessed and blocks an Effective outcome while any is unmet; verification suggestions from
   the existing recommendation engine are surfaced and offered as "Use as criterion"; calling `/verification`
   with no prior plan still works via an auto-created implicit plan (no existing test needed to change for
   this reason). Separation of duties: a plan's own creator cannot also be its sole verifier unless no other
   active Quality Officer exists, in which case it is allowed and logged.
3. Overdue tracking: `scan_overdue` logs one `Action overdue` / `Verification plan overdue` event per row
   (idempotent) on dashboard/incident-list reads, plus one `Action escalated` event past 7 days overdue;
   dashboard reports `open_verification_plans` / `overdue_verification_plans`.
4. Recommendation filtering: `_case_corpus` no longer treats `Pending Manager Approval` incidents as
   retrievable history, and only pulls actions from a ticket's current (approved) investigation cycle, not an
   earlier, superseded one. One Phase 2 test (`test_facility_records_feed_retrieval`) updated to add the
   manager-approval step its fixture now requires; assertion unchanged.
5. Docker: fixed the Phase 1 bind-mount permission issue with named volumes (`capa_data`, `capa_uploads`) plus
   a `VOLUME` directive in the `Dockerfile`; corrected the non-existent scikit-learn pin; added a full Docker
   section to README (build/run, health checks, logs, backup/restore, HTTPS, reverse proxy, troubleshooting).
   Docker itself is not installed in this working environment, so the build was reviewed statically, not run.
6. Tests: `tests/test_verification_plans.py`, 11 new cases. Full suite: 266 passed, 0 failed, 0 skipped.
   Scripted smoke test against a real running `uvicorn` server (not the pytest `TestClient`) exercised the
   full lifecycle including the new endpoints; a real browser UI click-through was not performed (no GUI
   browser available here).
7. Docs rewritten: MILESTONE_PHASE3.md, PROJECT_STATUS.md, WORK_LOG.md, NEXT_SESSION_PROMPT.md,
   docs/TEST_RESULTS.md, README.md (features, workflow, known limitations, Docker section).
