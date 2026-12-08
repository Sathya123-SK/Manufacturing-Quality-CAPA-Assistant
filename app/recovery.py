"""Account recovery by security questions, password change and administrator-assisted reset.

Design rules
* Answers are normalised (security.normalise_answer) then stored ONLY as salted PBKDF2 hashes.
* The recovery endpoints never reveal whether an e-mail exists or has recovery configured: unknown
  or unconfigured accounts receive deterministic decoy questions and the same generic failure text.
* Wrong answers count against the account (persistent lockout) and against e-mail / IP throttles.
* A successful reset or password change bumps users.token_version, which invalidates every
  previously issued session cookie.
* Neither answers nor passwords are ever written to logs or the audit trail.
E-mail based recovery is NOT implemented (no mail service is configured); see docs/SECURITY_REVIEW.md.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from . import config as C
from . import security
from .db import log_activity, now

GENERIC_FAIL = 'Recovery could not be completed. Check your details, or ask an administrator to reset your password.'
LOCKED = 'Too many attempts. Please wait before trying again, or ask an administrator to reset your password.'


class RecoveryError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


def options():
    return [{'id': k, 'text': v} for k, v in C.RECOVERY_QUESTIONS.items()]


def _decoy_ids(email: str):
    """Stable pseudo-random pair of questions for an e-mail that has no real recovery set-up."""
    h = hmac.new(C.secret_key().encode(), email.encode(), hashlib.sha256).digest()
    ids = list(C.RECOVERY_QUESTIONS)
    a = h[0] % len(ids)
    b = h[1] % (len(ids) - 1)
    if b >= a:
        b += 1
    return ids[a], ids[b]


def _utcnow():
    return datetime.now(timezone.utc)


def _locked(row) -> bool:
    until = row['recovery_locked_until']
    return bool(until) and datetime.fromisoformat(until) > _utcnow()


def _user_by_email(con, email):
    return con.execute('SELECT * FROM users WHERE email=? AND active=1', (email,)).fetchone()


def _check_password_rules(new, confirm):
    if new != confirm:
        raise RecoveryError('The new password and its confirmation do not match.')
    try:
        security.hash_password(new)  # length rules; hash discarded
    except ValueError as exc:
        raise RecoveryError(str(exc))


def get_questions(con, email: str):
    email = (email or '').strip().lower()
    row = _user_by_email(con, email) if email else None
    if row and row['recovery_q1'] and row['recovery_q2']:
        ids = (row['recovery_q1'], row['recovery_q2'])
    else:
        ids = _decoy_ids(email)
    return [{'id': i, 'text': C.RECOVERY_QUESTIONS[i]} for i in ids]


def reset_with_answers(con, email, answers, new_password, confirm):
    email = (email or '').strip().lower()
    if not isinstance(answers, list) or len(answers) != 2:
        raise RecoveryError('Provide an answer to both questions.')
    _check_password_rules(new_password, confirm)
    if security.recovery_email_throttle.blocked(email):
        raise RecoveryError(LOCKED, 429)
    row = _user_by_email(con, email)
    if row and _locked(row):
        raise RecoveryError(LOCKED, 429)
    configured = bool(row and row['recovery_q1'] and row['recovery_q2'] and row['recovery_a1_hash'] and row['recovery_a2_hash'])
    if not configured:
        security.dummy_verify(); security.dummy_verify()
        security.recovery_email_throttle.record_failure(email)
        raise RecoveryError(GENERIC_FAIL)
    ok1 = security.verify_answer(str(answers[0]), row['recovery_a1_hash'])
    ok2 = security.verify_answer(str(answers[1]), row['recovery_a2_hash'])
    if not (ok1 and ok2):
        fails = (row['recovery_failures'] or 0) + 1
        locked_until = None
        if fails >= C.RECOVERY_MAX_FAILURES:
            locked_until = (_utcnow() + timedelta(minutes=C.RECOVERY_LOCK_MINUTES)).isoformat(timespec='seconds')
            fails = 0
        con.execute('UPDATE users SET recovery_failures=?, recovery_locked_until=? WHERE id=?', (fails, locked_until, row['id']))
        log_activity(con, '-', {'id': row['id'], 'name': row['name'], 'role': row['role']}, 'Failed password-recovery attempt',
                     'Locked for %d minutes.' % C.RECOVERY_LOCK_MINUTES if locked_until else '')
        con.commit()
        security.recovery_email_throttle.record_failure(email)
        raise RecoveryError(GENERIC_FAIL)
    if security.verify_password(new_password, row['password_hash']):
        raise RecoveryError('Choose a password you have not used before: the new password matches the current one.')
    con.execute('''UPDATE users SET password_hash=?, token_version=token_version+1, must_change_password=0,
                   recovery_failures=0, recovery_locked_until=NULL WHERE id=?''', (security.hash_password(new_password), row['id']))
    log_activity(con, '-', {'id': row['id'], 'name': row['name'], 'role': row['role']}, 'Password reset by recovery questions',
                 'All existing sessions were invalidated.')
    con.commit()
    security.recovery_email_throttle.clear(email)


def status(con, user):
    row = con.execute('SELECT recovery_q1,recovery_q2,recovery_set_at FROM users WHERE id=?', (user['id'],)).fetchone()
    configured = bool(row['recovery_q1'] and row['recovery_q2'])
    return {'configured': configured, 'set_at': row['recovery_set_at'],
            'questions': [{'id': q, 'text': C.RECOVERY_QUESTIONS.get(q, q)} for q in (row['recovery_q1'], row['recovery_q2'])] if configured else []}


def setup(con, user, current_password, items):
    row = con.execute('SELECT * FROM users WHERE id=?', (user['id'],)).fetchone()
    if not security.verify_password(str(current_password or ''), row['password_hash']):
        raise RecoveryError('Current password is incorrect.', 403)
    if not isinstance(items, list) or len(items) != 2:
        raise RecoveryError('Choose exactly two recovery questions.')
    ids = [i.get('id') if isinstance(i, dict) else None for i in items]
    if any(i not in C.RECOVERY_QUESTIONS for i in ids) or ids[0] == ids[1]:
        raise RecoveryError('Choose two different questions from the list.')
    norms = [security.normalise_answer(i.get('answer')) for i in items]
    if any(len(n) < C.MIN_ANSWER_LENGTH for n in norms):
        raise RecoveryError(f'Each answer must contain at least {C.MIN_ANSWER_LENGTH} letters or digits.')
    if norms[0] == norms[1]:
        raise RecoveryError('The two answers must be different.')
    identity = {security.normalise_answer(row['email'].split('@')[0]), security.normalise_answer(row['name'])}
    if any(n in identity for n in norms):
        raise RecoveryError('An answer must not simply repeat your name or e-mail.')
    con.execute('''UPDATE users SET recovery_q1=?, recovery_a1_hash=?, recovery_q2=?, recovery_a2_hash=?, recovery_set_at=?,
                   recovery_failures=0, recovery_locked_until=NULL WHERE id=?''',
                (ids[0], security.hash_answer(items[0]['answer']), ids[1], security.hash_answer(items[1]['answer']), now(), user['id']))
    log_activity(con, '-', user, 'Recovery questions configured', '')
    con.commit()


def change_password(con, user, current, new, confirm):
    row = con.execute('SELECT * FROM users WHERE id=?', (user['id'],)).fetchone()
    if not security.verify_password(str(current or ''), row['password_hash']):
        raise RecoveryError('Current password is incorrect.', 403)
    _check_password_rules(new, confirm)
    if security.verify_password(new, row['password_hash']):
        raise RecoveryError('The new password must be different from the current password.')
    con.execute('UPDATE users SET password_hash=?, token_version=token_version+1, must_change_password=0 WHERE id=?',
                (security.hash_password(new), user['id']))
    log_activity(con, '-', user, 'Password changed', 'Other sessions were invalidated.')
    con.commit()
    return con.execute('SELECT token_version FROM users WHERE id=?', (user['id'],)).fetchone()[0]


def admin_reset(con, admin, uid):
    """Administrator-assisted recovery: issue a one-time temporary password that must be changed at next login."""
    row = con.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
    if not row:
        raise RecoveryError('User not found.', 404)
    if row['role'] == 'admin':
        raise RecoveryError('Administrator accounts cannot be reset here. Use create_admin.py.', 400)
    temp = secrets.token_urlsafe(12)  # 16 URL-safe characters
    con.execute('''UPDATE users SET password_hash=?, must_change_password=1, token_version=token_version+1,
                   recovery_failures=0, recovery_locked_until=NULL WHERE id=?''', (security.hash_password(temp), uid))
    log_activity(con, '-', admin, 'Administrator reset a user password', f'Target: {row["email"]}. Temporary password issued; change required at next login.')
    con.commit()
    return temp
