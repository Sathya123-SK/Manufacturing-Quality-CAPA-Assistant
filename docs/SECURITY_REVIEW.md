# Security, privacy and architecture review (v2)

Scope: the code in this archive. Evidence column names the automated tests that exercise each control
(`tests/test_security_config.py`, `test_auth.py`, `test_recovery.py`, `test_uploads_privacy.py`, `test_workflow*.py`).
This is a self-review, **not** an independent penetration test or certification.

## Controls
| Area | Implementation | Evidence |
|---|---|---|
| Passwords | PBKDF2-HMAC-SHA256, 310,000 rounds, 16-byte random salt, min length 10, max 256 | `test_password_hashes_are_salted…`, `test_signup_validation` |
| Security answers | Normalised (NFKC, casefold, punctuation and spacing removed) then salted PBKDF2; never stored, logged or returned in plaintext; two answers required; must differ from name/e-mail | `test_answers_stored_only_as_salted_hashes`, `test_answer_normalisation…`, `test_no_secrets_in_logs…` |
| Account recovery | Decoy questions for unknown/unconfigured accounts, identical generic failures, 5 wrong attempts → 15-minute persistent lockout, e-mail and IP throttles, equal-CPU dummy hashing | `test_unknown_account_gets_identical_response…`, `test_lockout…`, `test_ip_rate_limit…` |
| Sessions | Signed (itsdangerous) cookie: HttpOnly, SameSite=Strict, Secure when `CAPA_COOKIE_SECURE=1`, 8-hour max age; carries a per-user `token_version` so reset, password change and admin reset revoke all earlier sessions | `test_existing_sessions_invalidated…`, `test_change_password_keeps_this_session_kills_others` |
| Secret key | `CAPA_SECRET_KEY`, otherwise a random key generated on first run into `data/.secret_key` (0600, git-ignored). The `.env.example` placeholder is rejected, so no default secret exists | `test_no_default_secret_ships…`, `test_generated_key_is_persistent…` |
| Login | Per e-mail+client throttle (5/5 min); dummy hash for unknown e-mails (median 54.8 ms vs 54.5 ms measured) | `test_login_wrong_password_and_throttle`, `test_user_enumeration_resistance…` |
| RBAC | Every route authenticates; each workflow function checks role **and** incident state on the server; the UI only mirrors `available_actions` from the API | `test_only_correct_roles…`, `test_every_mutating_endpoint_requires_authentication`, `test_owner_cannot_touch_someone_elses_action` |
| Object access | Reporters see their own incidents (or those where they own an action); others receive 404, not 403 | `test_visibility_scoping`, `test_valid_png_stored_and_served_to_authorised_only` |
| Admin | Cannot edit/reset administrator accounts via API; role changes and resets are audited; temporary passwords force a change and are shown once | `test_admin_reset_flow`, `test_admin_cannot_modify_admin…` |
| CSRF | SameSite=Strict + `Origin` must match `Host` on POST/PUT/PATCH/DELETE + JSON/multipart only | `test_csrf_protection_layers`, `test_cross_origin_write_blocked` |
| XSS | All dynamic UI text passes through `esc()`; CSP `default-src 'self'` with no inline script or style; `nosniff`; `X-Frame-Options: DENY` | `test_xss_payload_is_stored_as_text…` + browser check (payload rendered inert, 0 injected elements) |
| SQL | Every query parameterised; search wildcards stripped; the only dynamic SQL composes fixed fragments | `test_sql_injection_in_filters_and_search`, `…_in_login_and_ids` |
| Uploads | Type decided from content (Pillow), JPG/PNG/WEBP only, ≤5 MB, ≤25 MP, full decode, re-encode (strips EXIF/GPS and payloads), random server-side name | `test_uploads_privacy.py` (fake image, SVG/GIF, truncated, oversize, EXIF) |
| Image access / traversal | Served only through a permission-checked endpoint that uses `Path(name).name` and confirms the parent directory; no public `/uploads` mount | `test_path_traversal_in_stored_name…`, `test_path_traversal_on_static_and_images` |
| Input validation | Length, format, enumerations, dates, finance bounds validated server-side | `test_incident_input_validation`, `test_limits_boundaries` |
| Privacy guard | Heuristic rejection of e-mails, phone numbers, 12-digit IDs, MRN/UHID patterns, "patient name:" labels, dates of birth in free text | `test_pii_rejected` |
| Migrations | `PRAGMA user_version`; file backup; **dry-run on a temporary copy** (row counts + integrity check) before the real migration; additive only | `test_v2_database_upgrades_with_backup…`, `test_failed_dry_run_leaves_original_untouched`, `test_legacy_database_migrates_safely` |

## Privacy and data retention
* Only synthetic data is bundled. Users must not enter patient identifiers; the filter above is a safety net, not a guarantee.
* Stored personal data: staff name, e-mail, role, password hash, recovery-answer hashes, activity log (actor name/role).
* **No automatic retention or deletion is implemented.** Incident records, images and the audit trail are kept until an operator removes
  them. A real deployment needs a retention policy (suggested starting point: define a period per local regulation, archive then delete
  closed incidents and evidence, and purge deactivated accounts). Deactivating a user preserves their history by design.
* Evidence images are stored unencrypted in `uploads/`; protect the directory with OS permissions and disk encryption.

## E-mail recovery alternative (not implemented)
No mail service is configured, so e-mail recovery is **not** available and the app does not pretend otherwise. A stronger design than
security questions, if you can send mail: store only a SHA-256 hash of a random 32-byte single-use token with a 15-minute expiry,
mail the link to the verified address, show the same response whether or not the account exists, rate-limit by address and IP, bump
`token_version` on use, and notify the account owner of the change. Administrator-assisted reset remains the fallback.

## Known limitations and residual risks
1. Security questions are weaker than e-mail or MFA recovery: answers can be guessable or discoverable. Mitigated by lockout and throttles, not eliminated.
2. Login and recovery throttles for e-mail/IP are in memory (per process, reset on restart; behind a proxy all clients may share one IP). Persistent account lockout for recovery is in the database.
3. No MFA, no password-breach checks, no password expiry.
4. The request-size limit trusts `Content-Length`; enforce limits at a reverse proxy in production. Serve over HTTPS and set `CAPA_COOKIE_SECURE=1`.
5. SQLite, single node; no encryption at rest; no automated backups beyond the pre-migration copy.
6. The privacy filter is pattern-based and misses unusual identifiers; free text remains the reporter's responsibility.
7. Role scoping is coarse (all Quality Officers/Managers see all incidents).
8. Not production-ready without: HTTPS termination, a retention policy, backups, monitoring, and an independent security assessment.
