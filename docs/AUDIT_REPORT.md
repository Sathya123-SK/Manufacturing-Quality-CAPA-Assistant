# Audit of the uploaded Strip 2 project

Method: every file was read in full (`app/main.py` 350 lines, `app.js`, `index.html`, `style.css`,
`requirements.txt`, `README.md`, `STRIP2_NOTES.md`, `create_admin.py`, `.env.example`).
**Limitation:** FastAPI is not installed in the build sandbox and package installs are blocked, so the
original application could not be started. Findings below come from code reading, not from running it.

## Architecture found
FastAPI + SQLite (raw `sqlite3`), signed cookie session (itsdangerous), PBKDF2 passwords, vanilla JS SPA,
scikit-learn TF-IDF + Logistic Regression, 20 training sentences, 7 hard-coded history records.
Tables: `tickets` (30+ columns, additive migrations), `users`.

## Financial estimate — what the code showed
Trace: form fields → `Form(0)` params → arithmetic → `financial_estimate_json` / columns → `renderEstimate`.
The arithmetic itself was correct. Defects that make the UI show zero / "Incomplete" / nothing:
1. `complete` flag required `quantity_affected > 0`; downtime-only entries displayed ₹0 rework + "Incomplete" total even
   though a downtime cost existed. `estimated_cost` was stored as NULL in that case.
2. `quantity_affected: int = Form(0)` and `float` fields: an empty or "20.5"/"1,500" value caused a FastAPI 422 whose
   `detail` is a *list*; the client did `new Error(list)` → unreadable "[object Object]" and no ticket.
3. The creation response's `financial_estimate` was never shown; the form only printed the category.
4. Only the original reporter (often a customer who doesn't know costs) could enter figures; nobody could correct them later.
5. Tickets created before the Strip 2 migration have default 0 values and NULL JSON → displayed as zero / "unavailable".
I could not reproduce the exact zero the user saw (cannot run the original), so I fixed all of the above causes and
added tests that run the exact brief scenario through multipart form → parser → DB → API → UI (see README).

## Other findings
| Area | Finding | Fixed |
|---|---|---|
| Authz | Anyone could self-register as **Quality Controller** (`/api/auth/signup`) | Self-signup limited to Hospital Staff / Safety Auditor |
| Authz | `reporter` taken from client form field (spoofable) | Derived from session |
| Authz | `/uploads/{name}` served any image to any logged-in user (IDOR) | Per-incident, permission-checked image endpoint |
| Workflow | No state checks: QC/manager could act on any ticket in any state | State machine enforced server-side |
| Workflow | No actions, owners, verification, reopening, history | Implemented |
| Admin UI | `updateUser` always sent `active:true` (could never disable) | Fixed; admin audit logged |
| Secrets | Default hard-coded `CAPA_SECRET_KEY` fallback | Random per-install key in `data/.secret_key` |
| Cookie | `samesite=lax`, `secure=False` fixed | `Strict`; `Secure` configurable; Origin check |
| Brute force | None | Throttle: 5 failures / 5 min per email+client |
| Input | `body: dict` signup unvalidated; unlimited text lengths | Validation on all inputs |
| Images | Extension check + `verify()` only; EXIF kept; no pixel limit | Content-sniffed, fully decoded, re-encoded (EXIF stripped), pixel cap |
| Privacy | Nothing prevented identifiers in free text | Heuristic PII rejection |
| ML | 20 sentences, 4 manufacturing classes, confidence unused, severity = keyword list | 315 synthetic sentences, 9 classes, confidence threshold, explained severity |
| ML | Retrieval from 7 hard-coded rows, threshold 0.02 | 18 reference cases + facility's own investigated incidents |
| DB | Schema check ran on every connection | Initialised once; `user_version`; pre-migration backup |
| Deprecated | `@app.on_event` | lifespan |
