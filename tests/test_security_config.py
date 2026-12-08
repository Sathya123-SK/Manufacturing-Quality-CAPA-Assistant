"""Secrets, cookies, injection, traversal and CSRF behaviour."""
import os
import stat

import pytest
from tests.conftest import INCIDENT, PASSWORD


def test_no_default_secret_ships_and_placeholder_is_rejected(env, monkeypatch):
    from app import config as C
    for bad in ('', 'replace-with-a-long-random-secret'):
        monkeypatch.setenv('CAPA_SECRET_KEY', bad)
        C._secret_cache.clear()
        key = C.secret_key()
        assert key != bad and len(key) >= 48                       # random per-install key, never the placeholder
    src = open(os.path.join(os.path.dirname(C.__file__), 'config.py')).read()
    assert 'change-me' not in src.lower() and 'dev-secret' not in src.lower()


def test_generated_key_is_persistent_private_and_unique_per_install(tmp_path, monkeypatch):
    from app import config as C
    monkeypatch.delenv('CAPA_SECRET_KEY', raising=False)
    keys = []
    for name in ('a', 'b'):
        monkeypatch.setenv('CAPA_DB_PATH', str(tmp_path / name / 'x.db'))
        C._secret_cache.clear()
        k1 = C.secret_key(); C._secret_cache.clear(); k2 = C.secret_key()
        assert k1 == k2                                             # stable across restarts
        mode = stat.S_IMODE((tmp_path / name / '.secret_key').stat().st_mode)
        assert mode & 0o077 == 0 or os.name == 'nt'                 # owner-only permissions
        keys.append(k1)
    assert keys[0] != keys[1]


def test_session_signed_with_configured_key_only(env, monkeypatch, make_user):
    from starlette.testclient import TestClient
    from app.main import app
    make_user('hospital_staff')
    with TestClient(app) as c:
        c.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD})
        token = c.cookies.get('capa_session')
        assert c.get('/api/auth/me').status_code == 200
        monkeypatch.setenv('CAPA_SECRET_KEY', 'a-different-secret-key-0123456789abcdef')
        assert c.get('/api/auth/me').status_code == 401            # cookie forged/rotated key is rejected
        assert token


def test_secure_cookie_flag_follows_configuration(env, monkeypatch, make_user):
    from starlette.testclient import TestClient
    from app.main import app
    make_user('hospital_staff')
    monkeypatch.setenv('CAPA_COOKIE_SECURE', '1')
    with TestClient(app) as c:
        r = c.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD})
        assert 'secure' in r.headers['set-cookie'].lower()


def test_session_cookie_is_httponly_strict_and_expires(env, make_user):
    from starlette.testclient import TestClient
    from app.main import app
    make_user('hospital_staff')
    with TestClient(app) as c:
        h = c.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD}).headers['set-cookie'].lower()
        assert 'httponly' in h and 'samesite=strict' in h and 'max-age=' in h


def test_password_hashes_are_salted_and_not_plaintext(env, make_user):
    make_user('hospital_staff', email='a@example.test'); make_user('hospital_staff', email='b@example.test')
    from app.db import db
    con = db(); hs = [r[0] for r in con.execute('SELECT password_hash FROM users')]; con.close()
    assert len(set(hs)) == 2 and all(h.startswith('pbkdf2_sha256$') and PASSWORD not in h for h in hs)


@pytest.mark.parametrize('payload', ["' OR '1'='1", "'; DROP TABLE tickets;--", '%', '_', '\\', "a' UNION SELECT password_hash FROM users--"])
def test_sql_injection_in_filters_and_search(team, payload):
    _, c = team
    c['hospital_staff'].post('/api/incidents', data=INCIDENT)
    for q in ({'q': payload}, {'status': payload}, {'severity': payload}, {'category': payload}):
        r = c['quality_officer'].get('/api/incidents', params=q)
        assert r.status_code == 200 and isinstance(r.json(), list)
    assert len(c['quality_officer'].get('/api/incidents').json()) == 1        # table intact
    r = c['hospital_staff'].post('/api/incidents', data={**INCIDENT, 'title': payload + ' title text', 'location': payload})
    assert r.status_code in (201, 400)


def test_sql_injection_in_login_and_ids(team):
    ids, c = team
    from starlette.testclient import TestClient
    from app.main import app
    a = TestClient(app)
    assert a.post('/api/auth/login', json={'email': "x' OR '1'='1", 'password': "x' OR '1'='1"}).status_code == 401
    for path in ("/api/incidents/' OR 1=1--", '/api/incidents/..%2F..%2Fetc%2Fpasswd', '/api/incidents/HQ-1;DROP TABLE users'):
        assert c['quality_officer'].get(path).status_code in (404, 400)
    assert c['admin'].get('/api/admin/users').status_code == 200


def test_path_traversal_on_static_and_images(team):
    ids, c = team
    for path in ('/static/../app/main.py', '/static/%2e%2e/app/main.py', '/static/..%2fapp%2fmain.py', '/static/app.py', '/uploads/x'):
        r = c['hospital_staff'].get(path)
        assert r.status_code in (404, 400, 307) and 'create_user' not in r.text


def test_static_serves_only_the_ui_files(client):
    for p in ('/static/index.html', '/static/app.js', '/static/style.css'):
        assert client.get(p).status_code == 200
    assert client.get('/static/../../data/capa.db').status_code in (404, 400)


def test_csrf_protection_layers(team):
    """Defence in depth: SameSite=Strict cookie + Origin check on every state-changing method + JSON/multipart only."""
    _, c = team
    s = c['hospital_staff']
    evil = {'Origin': 'https://evil.example'}
    assert s.post('/api/incidents', data=INCIDENT, headers=evil).status_code == 403
    assert s.post('/api/auth/change-password', json={}, headers=evil).status_code == 403
    assert s.patch('/api/admin/users/x', json={}, headers=evil).status_code == 403
    assert s.delete('/api/incidents/x/actions/y', headers=evil).status_code == 403
    assert s.put('/api/incidents/x/investigation', json={}, headers=evil).status_code == 403
    same = {'Origin': 'http://testserver'}
    assert s.post('/api/incidents', data=INCIDENT, headers=same).status_code == 201


def test_request_size_limit(team):
    _, c = team
    r = c['hospital_staff'].post('/api/incidents', content=b'x' * (9 * 1024 * 1024), headers={'content-type': 'application/octet-stream'})
    assert r.status_code == 413


def test_error_responses_do_not_leak_internals(team):
    _, c = team
    r = c['hospital_staff'].post('/api/incidents', content='{bad json', headers={'content-type': 'application/json'})
    assert r.status_code == 400 and 'Traceback' not in r.text and 'sqlite' not in r.text.lower()
    r = c['hospital_staff'].get('/api/incidents/HQ-NOPE')
    assert r.status_code == 404 and r.json() == {'detail': 'Incident not found.'}


def test_user_enumeration_resistance_on_login(client, make_user):
    make_user('hospital_staff')
    a = client.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': 'wrong-password-1'})
    b = client.post('/api/auth/login', json={'email': 'nobody@example.test', 'password': 'wrong-password-1'})
    assert (a.status_code, a.json()) == (b.status_code, b.json())
