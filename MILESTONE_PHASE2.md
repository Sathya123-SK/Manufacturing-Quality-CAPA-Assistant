# Milestone: Phase 2 - approval workflow bypass fixes

Status: **complete and verified** (re-verified against the source and a full test run when work resumed in a new session).

## Scope
Phase 1 found three ways to move an incident past required CAPA stages or to see more than intended. Phase 2 closed them and fixed one
regression found by the Phase 2 baseline (recovery-answer normalisation).

## Changes (verified in source)
| # | Area | Change | Where |
|---|------|--------|-------|
| 1 | Resolve bypass | `resolve_incident` only works at *Pending Closure Acceptance* and re-checks: investigation accepted, manager approval, all current-cycle actions Completed, an *Effective* verification for the current cycle. Otherwise HTTP 409 listing what is missing. The action is offered in `available_actions` only at that stage. | `app/workflow.py` `_resolution_blockers`, `resolve_incident` |
| 2 | Approval bypass | `submit_for_approval` requires `investigation_accepted` (Quality Review accepted). Reopen / re-assignment reset acceptance. | `app/workflow.py` |
| 3 | Manager scope | Department managers get facility-wide visibility only with `facility_access=1`. A manager with no department no longer gets it by default (admin must grant a department or facility access). | `app/workflow.py` `_has_facility_access` |
| 4 | Recovery-answer normalisation (root cause below) | The apostrophe table in `app/security.py` had been corrupted to literal `?` characters, so typographic apostrophes became word separators. Rewritten with `\u` escapes (so a transfer cannot corrupt it again). `verify_answer` also accepts the legacy form (curly apostrophe -> separator) so any hash stored while the corruption existed still verifies; new hashes always use the canonical form. | `app/security.py` |

Compatibility note for item 4: answers typed with a straight apostrophe (the test data and the normal case) hash identically before and
after, so existing stored hashes are unaffected. `U+00B4` is deliberately not in the table (NFKC turns it into a space + accent first).

| 5 | Text corruption | Two docstrings in `app/main.py` held a double-encoded em dash (shown as a-circumflex, euro sign, quote). Replaced by the real em dash; BOM and CRLF endings preserved. A full scan of all .py/.md/.js/.html/.css/.yml files found no other corruption (no U+FFFD, no control characters, no other lost-character substitutions; `app.js`, `index.html` are intact). | `app/main.py` lines 1, 506 |

## Root cause of the Phase 2 baseline failure
`app/security.py` `normalise_answer` removed apostrophes with a translate table whose typographic entries (right/left single quotation mark and similar) had been replaced by literal `?` bytes (0x3F) by an encoding/transfer accident. A curly apostrophe therefore fell through to the generic non-word regex and became a space ("Mary\u2019s" -> "mary s"), so `St. MARY\u2019S school` no longer matched the stored hash of `St. Mary's School` ("marys"). Straight-apostrophe answers were never affected.

## Tests
- `tests/test_phase2_bypass_fixes.py` - 13 tests (items 1-3).
- `tests/test_phase2_unicode_normalisation.py` - 27 test cases (items 4-5): straight/curly apostrophes, curly and guillemet quotation marks, two fixed hash vectors generated independently with hashlib (canonical and legacy), new-hash form, end-to-end recovery reset (curly vs straight, legacy stored hash, wrong answer), apostrophe-table guard, project-wide mojibake guard. Run against the original corrupted files these tests fail 10 ways, so they do detect the defect.
- `tests/test_recovery.py::test_answer_normalisation_is_consistent` - failing at the Phase 2 baseline, passing now.
- `seed_demo.py` and the shared test manager updated for the stricter rules.

## Known limits / follow-ups
- Existing department managers without a department must be granted one by an admin (intended behaviour change).
- Source files `app/main.py`, `app/security.py`, `tests/test_recovery.py`, `tests/test_v3_enhancements.py` use CRLF line endings (and the first two a BOM); left unchanged to keep diffs minimal.
- Effectiveness verification is still only a free-text note at the end of Phase 2 (Phase 3 scope).
- The legacy-hash fallback means an answer typed with a curly apostrophe can match either of two hashes for one stored answer; this only widens acceptance for those users to the form they originally typed, and only for hashes created before the fix.
- Phase 2 test result: **255 passed, 0 failed, 0 skipped** (Python 3.12.3, Starlette 1.7.0, ~164 s). Baseline when resumed from the ZIP: 227 passed, 1 failed.
