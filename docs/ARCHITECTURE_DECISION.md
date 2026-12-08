# Decision record: keep Starlette or port back to FastAPI?

**Decision: keep Starlette for now. Do not port in this release.** Revisit using the criteria at the end.

## Context
The original prototype used FastAPI. The v1 healthcare rebuild moved the HTTP layer to Starlette because FastAPI could not be
installed in the build sandbox (no network for package installs), so a FastAPI app could neither be started nor tested there.
The same constraint still applies, which I re-checked: `import fastapi` fails and package installs are blocked in this environment.

## What the code actually does today
`app/main.py` (~480 lines) holds route functions; all business rules live in framework-independent modules
(`workflow.py`, `recovery.py`, `finance.py`, `ml.py`, `images.py`, `validation.py`). Routes parse JSON/multipart by hand and delegate.
The ASGI app is a plain `Starlette(routes=…)` with one middleware (security headers, origin check, size limit) and exception handlers.

## Options compared
| | Keep Starlette | Port to FastAPI |
|---|---|---|
| Verified here | Yes: 190+ automated tests and browser runs execute against it | **No**: cannot be installed or run in this environment; a port would ship untested |
| Validation | Hand-written, centralised in `validation.py`/`finance.py`, covered by tests | Pydantic models would be tidier and give OpenAPI, but would duplicate/replace tested rules |
| Dependencies | starlette, uvicorn (+ multipart, itsdangerous) | adds fastapi, pydantic (+ pydantic-core) |
| API docs | None | Automatic `/docs` |
| Risk | None new | Rewriting every handler touches auth, permission and upload paths that are currently well covered |
| Lock-in | FastAPI *is* Starlette: handlers, middleware, `Request`, `TestClient`, cookies all port almost 1:1 | — |

## Rationale
A framework change gives no user-visible benefit for this release and removes the ability to verify the result. Because FastAPI is a
thin layer over Starlette and the business logic is already separate, a later port is mechanical and low-risk **if it can be tested**.

## If you want FastAPI later (separate, tested change)
1. Work on a dedicated branch from `healthcare-capa`, on a machine where `pip install fastapi` works.
2. Replace `Route(...)` with `@app.get/post` handlers that call the same functions; add Pydantic request models only at the edges.
3. Keep `tests/` unchanged: they use `TestClient` and HTTP only, so they are the acceptance suite for the port. All must stay green.
4. Re-run `tools/evaluate_model.py` and the browser checks; compare `docs/TEST_RESULTS.md` before/after.

## Revisit when any of these is true
* A maintainer needs auto-generated OpenAPI documentation or typed request models for integrations.
* The API surface grows beyond what hand validation comfortably covers.
* The deployment environment provides FastAPI and a CI pipeline that runs the test suite.
