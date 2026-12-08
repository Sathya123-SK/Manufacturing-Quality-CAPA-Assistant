import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from tests.conftest import PASSWORD

NEWPW = 'Brand-New-Passw0rd!'
QS = [{'id': 'first_school', 'answer': "St. Mary's School"}, {'id': 'first_pet', 'answer': 'Bruno the Beagle'}]


def setup_recovery(c, pw=PASSWORD, items=QS):
    return c.post('/api/auth/recovery/setup', json={'current_password': pw, 'questions': items})


def reset(client, email='hospital_staff@example.test', answers=("st marys school", "bruno the beagle"), new=NEWPW, confirm=None):
    return client.post('/api/auth/recovery/reset', json={'email': email, 'answers': list(answers), 'new_password': new,
                                                         'confirm_password': new if confirm is None else confirm})


def db_row(email):
    from app.db import db
    con = db(); r = con.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone(); con.close(); return r


@pytest.fixture()
def staff(team):
    ids, c = team
    assert setup_recovery(c['hospital_staff']).status_code == 200
    return ids, c


def anon():
    from starlette.testclient import TestClient
    from app.main import app
    return TestClient(app)


# ---------------------------------------------------------------- success path
def test_successful_recovery_changes_password(staff):
    ids, c = staff
    a = anon()
    qs = a.post('/api/auth/recovery/questions', json={'email': 'hospital_staff@example.test'}).json()['questions']
    assert [q['id'] for q in qs] == ['first_school', 'first_pet']
    r = reset(a)
    assert r.status_code == 200, r.text
    assert a.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD}).status_code == 401
    assert a.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': NEWPW}).status_code == 200


def test_answer_normalisation_is_consistent(staff):
    a = anon()
    row = db_row('hospital_staff@example.test')
    from app import security
    print('Stored question IDs:', row['recovery_q1'], row['recovery_q2'])
    print('Answer 1 matches stored hash:', security.verify_answer('  ST. MARY\u2019S   school!! ', row['recovery_a1_hash']))
    print('Answer 2 matches stored hash:', security.verify_answer('BRUNO  the beagle', row['recovery_a2_hash']))
    r = reset(a, answers=("  ST. MARY\u2019S   school!! ", "BRUNO  the beagle"))
    assert r.status_code == 200, r.text


def test_existing_sessions_invalidated_after_reset(staff):
    ids, c = staff
    assert c['hospital_staff'].get('/api/auth/me').status_code == 200
    assert reset(anon()).status_code == 200
    assert c['hospital_staff'].get('/api/auth/me').status_code == 401
    assert c['hospital_staff'].get('/api/incidents').status_code == 401


def test_new_password_cannot_equal_current(staff):
    r = reset(anon(), new=PASSWORD)
    assert r.status_code == 400 and 'not used before' in r.json()['detail']
    assert db_row('hospital_staff@example.test')['token_version'] == 0  # nothing changed


@pytest.mark.parametrize('new,confirm,frag', [(NEWPW, 'different-Passw0rd', 'do not match'), ('short', 'short', 'at least 10')])
def test_password_rules(staff, new, confirm, frag):
    r = reset(anon(), new=new, confirm=confirm)
    assert r.status_code == 400 and frag in r.json()['detail']


def test_requires_two_answers(staff):
    r = anon().post('/api/auth/recovery/reset', json={'email': 'hospital_staff@example.test', 'answers': ['only one'], 'new_password': NEWPW, 'confirm_password': NEWPW})
    assert r.status_code == 400


# ---------------------------------------------------------------- wrong answers, lockout, rate limits
def test_wrong_answer_is_generic_and_changes_nothing(staff):
    a = anon()
    r = reset(a, answers=('wrong', 'bruno the beagle'))
    assert r.status_code == 400 and 'could not be completed' in r.json()['detail']
    assert a.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD}).status_code == 200


def test_lockout_after_repeated_failures_even_with_correct_answers(staff):
    a = anon()
    for _ in range(5):
        assert reset(a, answers=('no', 'no')).status_code == 400
    r = reset(a)  # correct answers, but account is now locked
    assert r.status_code == 429
    assert a.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD}).status_code == 200


def test_lock_expires(staff, env):
    a = anon()
    for _ in range(5):
        reset(a, answers=('no', 'no'))
    from app import security
    security.recovery_email_throttle.reset_all()          # in-memory throttle restarts with the process
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    con = sqlite3.connect(env / 'test.db'); con.execute('UPDATE users SET recovery_locked_until=?', (past,)); con.commit(); con.close()
    assert reset(a).status_code == 200


def test_unknown_account_gets_identical_response_to_wrong_answers(staff):
    a = anon()
    real = reset(a, answers=('x', 'y'))
    ghost = reset(a, email='nobody@example.test', answers=('x', 'y'))
    assert (real.status_code, real.json()) == (ghost.status_code, ghost.json())


def test_questions_endpoint_does_not_reveal_existence(staff):
    a = anon()
    ghost1 = a.post('/api/auth/recovery/questions', json={'email': 'ghost@example.test'}).json()['questions']
    ghost2 = a.post('/api/auth/recovery/questions', json={'email': 'ghost@example.test'}).json()['questions']
    assert len(ghost1) == 2 and ghost1 == ghost2                      # stable decoy, not random per call
    unconfigured = a.post('/api/auth/recovery/questions', json={'email': 'safety_auditor@example.test'}).json()['questions']
    assert len(unconfigured) == 2 and unconfigured[0]['id'] != unconfigured[1]['id']
    assert a.post('/api/auth/recovery/questions', json={'email': ''}).status_code == 200


def test_account_without_recovery_cannot_reset(team):
    ids, c = team
    r = reset(anon(), email='safety_auditor@example.test', answers=('anything', 'else'))
    assert r.status_code == 400 and 'administrator' in r.json()['detail']


def test_ip_rate_limit_on_question_lookups(team):
    a = anon()
    codes = [a.post('/api/auth/recovery/questions', json={'email': f'u{i}@example.test'}).status_code for i in range(32)]
    assert codes[:30] == [200] * 30 and codes[-1] == 429


def test_disabled_account_cannot_recover(staff):
    ids, c = staff
    c['admin'].patch(f'/api/admin/users/{ids["hospital_staff"]}', json={'role': 'hospital_staff', 'active': False})
    assert reset(anon()).status_code == 400


# ---------------------------------------------------------------- storage & logging
def test_answers_stored_only_as_salted_hashes(staff, env):
    row = db_row('hospital_staff@example.test')
    assert row['recovery_a1_hash'].startswith('pbkdf2_sha256$') and row['recovery_a2_hash'].startswith('pbkdf2_sha256$')
    blob = (env / 'test.db').read_bytes().lower()
    for secret in (b'marys', b'bruno', b'beagle'):
        assert secret not in blob
    # same answer set twice -> different salts -> different hashes
    from app import security
    assert security.hash_answer('same') != security.hash_answer('same')


def test_no_secrets_in_logs_activity_or_responses(staff, caplog):
    caplog.set_level(logging.DEBUG)
    a = anon()
    r1 = reset(a, answers=('totally-wrong-answer', 'bruno the beagle'))
    r2 = reset(a)
    ids, c = staff
    audit = str(c['admin'].get('/api/admin/audit').json())
    for text in (caplog.text, audit, r1.text, r2.text):
        for secret in (NEWPW, PASSWORD, 'totally-wrong-answer', 'marys', 'beagle'):
            assert secret.lower() not in text.lower(), secret
    assert 'Password reset by recovery questions' in audit and 'Failed password-recovery attempt' in audit


# ---------------------------------------------------------------- set-up of recovery
def test_setup_requires_login_and_current_password(team):
    ids, c = team
    assert anon().post('/api/auth/recovery/setup', json={}).status_code == 401
    assert setup_recovery(c['hospital_staff'], pw='wrong-password-1').status_code == 403


@pytest.mark.parametrize('items,frag', [
    ([{'id': 'first_school', 'answer': 'abc def'}, {'id': 'first_school', 'answer': 'xyz uvw'}], 'two different'),
    ([{'id': 'nope', 'answer': 'abc def'}, {'id': 'first_pet', 'answer': 'xyz uvw'}], 'two different'),
    ([{'id': 'first_school', 'answer': 'ab'}, {'id': 'first_pet', 'answer': 'xyz uvw'}], 'at least'),
    ([{'id': 'first_school', 'answer': 'Rex!'}, {'id': 'first_pet', 'answer': 'rex'}], 'different'),
    ([{'id': 'first_school', 'answer': 'Hospital Staff'}, {'id': 'first_pet', 'answer': 'xyz uvw'}], 'name'),
    ([{'id': 'first_school', 'answer': 'abc def'}], 'exactly two'),
])
def test_setup_validation(team, items, frag):
    ids, c = team
    r = setup_recovery(c['hospital_staff'], items=items)
    assert r.status_code == 400 and frag in r.json()['detail']


def test_status_endpoint_and_options(team):
    ids, c = team
    s = c['hospital_staff']
    assert s.get('/api/auth/recovery/status').json()['configured'] is False
    setup_recovery(s)
    st = s.get('/api/auth/recovery/status').json()
    assert st['configured'] and [q['id'] for q in st['questions']] == ['first_school', 'first_pet'] and 'answer' not in str(st).lower().replace('answers', '')
    assert len(anon().get('/api/auth/recovery/options').json()) >= 8


# ---------------------------------------------------------------- change password
def test_change_password_keeps_this_session_kills_others(team, login):
    ids, c = team
    other = login('hospital_staff@example.test')
    me = c['hospital_staff']
    assert me.post('/api/auth/change-password', json={'current_password': 'bad', 'new_password': NEWPW, 'confirm_password': NEWPW}).status_code == 403
    assert me.post('/api/auth/change-password', json={'current_password': PASSWORD, 'new_password': PASSWORD, 'confirm_password': PASSWORD}).status_code == 400
    assert me.post('/api/auth/change-password', json={'current_password': PASSWORD, 'new_password': NEWPW, 'confirm_password': NEWPW}).status_code == 200
    assert me.get('/api/auth/me').status_code == 200
    assert other.get('/api/auth/me').status_code == 401
    assert anon().post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': NEWPW}).status_code == 200


# ---------------------------------------------------------------- administrator-assisted recovery
def test_admin_reset_flow(team, login):
    ids, c = team
    old = c['hospital_staff']
    r = c['admin'].post(f'/api/admin/users/{ids["hospital_staff"]}/reset-password')
    assert r.status_code == 200
    temp = r.json()['temporary_password']
    assert len(temp) >= 12 and temp != PASSWORD
    assert old.get('/api/auth/me').status_code == 401                          # old session dead
    assert anon().post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD}).status_code == 401
    s = anon()
    lg = s.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': temp})
    assert lg.status_code == 200 and lg.json()['user']['must_change_password'] is True
    assert s.get('/api/incidents').status_code == 403                          # blocked until changed
    assert s.get('/api/dashboard').status_code == 403
    assert s.get('/api/auth/me').json()['user']['must_change_password'] is True
    assert s.post('/api/auth/change-password', json={'current_password': temp, 'new_password': NEWPW, 'confirm_password': NEWPW}).status_code == 200
    assert s.get('/api/incidents').status_code == 200
    assert 'temporary' not in str(c['admin'].get('/api/admin/audit').json()).lower().replace('temporary password issued', '')
    assert temp not in str(c['admin'].get('/api/admin/audit').json())


def test_admin_reset_permissions_and_clears_lockout(staff):
    ids, c = staff
    for role in ('hospital_staff', 'quality_officer', 'department_manager', 'safety_auditor'):
        assert c[role].post(f'/api/admin/users/{ids["hospital_staff"]}/reset-password').status_code == 403
    assert c['admin'].post(f'/api/admin/users/{ids["admin"]}/reset-password').status_code == 400
    assert c['admin'].post('/api/admin/users/USR-NOPE/reset-password').status_code == 404
    a = anon()
    for _ in range(5):
        reset(a, answers=('no', 'no'))
    assert db_row('hospital_staff@example.test')['recovery_locked_until']
    c['admin'].post(f'/api/admin/users/{ids["hospital_staff"]}/reset-password')
    assert db_row('hospital_staff@example.test')['recovery_locked_until'] is None


# ---------------------------------------------------------------- migration safety
def _v2_db(path):
    con = sqlite3.connect(path)
    con.execute('''CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                   role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)''')
    con.execute("INSERT INTO users VALUES ('U1','Old Staff','old@x.test','pbkdf2_sha256$1$00$00','hospital_staff',1,'2026-01-01')")
    con.execute('PRAGMA user_version=2'); con.commit(); con.close()


def test_v2_database_upgrades_with_backup_and_keeps_users(env, monkeypatch):
    path = env / 'v2.db'; _v2_db(path)
    monkeypatch.setenv('CAPA_DB_PATH', str(path))
    from app import db as dbmod
    dbmod.reset_init_cache()
    con = dbmod.db()
    u = con.execute('SELECT * FROM users').fetchone()
    assert u['email'] == 'old@x.test' and u['token_version'] == 0 and u['recovery_q1'] is None and u['must_change_password'] == 0
    assert con.execute('PRAGMA user_version').fetchone()[0] == dbmod.SCHEMA_VERSION
    con.close()
    assert (env / f'v2.db.pre-v{dbmod.SCHEMA_VERSION}.bak').exists()
    bak = sqlite3.connect(env / f'v2.db.pre-v{dbmod.SCHEMA_VERSION}.bak')
    assert bak.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 1 and bak.execute('PRAGMA user_version').fetchone()[0] == 2
    bak.close()


def test_failed_dry_run_leaves_original_untouched(env, monkeypatch):
    path = env / 'v2b.db'; _v2_db(path)
    monkeypatch.setenv('CAPA_DB_PATH', str(path))
    from app import db as dbmod
    monkeypatch.setattr(dbmod, '_apply_schema', lambda con: con.execute('DELETE FROM users'))  # simulates a destructive migration bug
    dbmod.reset_init_cache()
    with pytest.raises(RuntimeError, match='dry run'):
        dbmod.db()
    con = sqlite3.connect(path)
    assert con.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 1 and con.execute('PRAGMA user_version').fetchone()[0] == 2
    con.close()
