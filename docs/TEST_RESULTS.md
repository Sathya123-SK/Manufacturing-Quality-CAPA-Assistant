# Test results

Executed in the sandbox (Python 3.10.12, temporary databases only):

    python -m pytest -q -p no:cacheprovider tests   ->  266 passed, 0 failed, 0 skipped in ~85 s (with pytest-xdist -n4)
                                                         (also independently reconfirmed single-threaded at 255/255 passed
                                                          for the pre-existing suite before the 11 Phase 3 tests were added)

History: v2 delivered 209. Phase 2: 255 passed (228 existing + 27 new Unicode-normalisation tests), re-verified
independently at the start of Phase 3 (scikit-learn was re-pinned from a non-existent 1.9.1 to 1.7.2 to do this —
see requirements.txt and MILESTONE_PHASE3.md). Phase 3 adds 11 new tests
(tests/test_verification_plans.py) covering verification plans, separation of duties, overdue tracking and the
corrected historical-recommendation filter, and updates one existing test
(tests/test_workflow.py::test_facility_records_feed_retrieval) whose fixture needed an added manager-approval
step after that filter was corrected — its assertion is unchanged. No test was removed, skipped or weakened.

255 + 11 = 266 passed, 0 failed, 0 skipped.

Additional verification beyond pytest: a scripted end-to-end smoke test (httpx against a real `uvicorn
app.main:app` process, not the pytest TestClient) exercised admin bootstrap, user creation, the full incident
lifecycle through a verification plan and a criteria-assessed verification, manager closure, and the
dashboard's new overdue-verification-plan counters, plus confirmed `/`, `/static/app.js` and `/static/style.css`
are served correctly by the real server.

Not verified: real browser/UI click-through for v3 (no GUI browser available in this working environment), a
real Docker build/run (Docker itself is not installed here — docker-compose.yml was parsed with PyYAML and the
Dockerfile reviewed line by line against the stated requirements instead), real e-mail delivery (not
implemented), production deployment, real-world ML accuracy.
