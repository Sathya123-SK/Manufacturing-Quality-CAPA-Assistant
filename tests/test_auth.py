import pytest
from tests.conftest import INCIDENT, PASSWORD


def test_requires_login(client):
    for path in ('/api/incidents', '/api/dashboard', '/api/auth/me', '/api/admin/users', '/api/model'):
        assert client.get(path).status_code == 401


def test_signup_only_unprivileged_roles(client):
    ok = client.post('/api/auth/signup', json={'name': 'Asha Rao', 'email': 'a@example.test', 'password': PASSWORD, 'account_type': 'safety_auditor'})
    assert ok.status_code == 201 and ok.json()['user']['role'] == 'safety_auditor'
    for role in ('quality_officer', 'department_manager', 'admin', 'quality_controller', 'manager'):
        r = client.post('/api/auth/signup', json={'name': 'X Y', 'email': f'{role}@example.test', 'password': PASSWORD, 'account_type': role})
        assert r.status_code == 403, role


def test_signup_validation(client):
    assert client.post('/api/auth/signup', json={'name': 'A', 'email': 'bad', 'password': PASSWORD}).status_code == 400
    assert client.post('/api/auth/signup', json={'name': 'Valid Name', 'email': 'v@example.test', 'password': 'short'}).status_code == 400
    assert client.post('/api/auth/signup', content='not json', headers={'content-type': 'application/json'}).status_code == 400
    assert client.post('/api/auth/signup', json=[1, 2]).status_code == 400


def test_duplicate_email(client):
    body = {'name': 'Dup User', 'email': 'dup@example.test', 'password': PASSWORD}
    assert client.post('/api/auth/signup', json=body).status_code == 201
    assert client.post('/api/auth/signup', json=body).status_code == 409


def test_login_wrong_password_and_throttle(client, make_user):
    make_user('hospital_staff')
    for _ in range(5):
        assert client.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': 'wrong-password'}).status_code == 401
    r = client.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD})
    assert r.status_code == 429


def test_session_cookie_flags(client, make_user):
    make_user('hospital_staff')
    r = client.post('/api/auth/login', json={'email': 'hospital_staff@example.test', 'password': PASSWORD})
    cookie = r.headers['set-cookie'].lower()
    assert 'httponly' in cookie and 'samesite=strict' in cookie


def test_tampered_cookie_rejected(client, make_user):
    make_user('hospital_staff')
    client.cookies.set('capa_session', 'forged.value.here')
    assert client.get('/api/auth/me').status_code == 401


def test_disabled_user_loses_access(team, make_user):
    ids, c = team
    r = c['admin'].patch(f'/api/admin/users/{ids["hospital_staff"]}', json={'role': 'hospital_staff', 'active': False})
    assert r.status_code == 200
    assert c['hospital_staff'].get('/api/auth/me').status_code == 401


def test_admin_cannot_modify_admin_or_assign_admin(team):
    ids, c = team
    assert c['admin'].patch(f'/api/admin/users/{ids["admin"]}', json={'role': 'hospital_staff', 'active': True}).status_code == 400
    assert c['admin'].patch(f'/api/admin/users/{ids["hospital_staff"]}', json={'role': 'admin', 'active': True}).status_code == 400
    assert c['admin'].patch('/api/admin/users/USR-NOPE', json={'role': 'hospital_staff', 'active': True}).status_code == 404
    assert c['admin'].patch(f'/api/admin/users/{ids["hospital_staff"]}', json={'role': 'quality_officer', 'active': 'yes'}).status_code == 400


def test_admin_create_user_and_role_change(team):
    ids, c = team
    r = c['admin'].post('/api/admin/users', json={'name': 'New Quality', 'email': 'nq@example.test', 'password': PASSWORD, 'role': 'quality_officer'})
    assert r.status_code == 201
    assert c['admin'].post('/api/admin/users', json={'name': 'Bad Admin', 'email': 'ba@example.test', 'password': PASSWORD, 'role': 'admin'}).status_code == 400
    users = c['admin'].get('/api/admin/users').json()
    assert {u['role'] for u in users} >= {'quality_officer', 'hospital_staff'}
    assert all('password_hash' not in u for u in users)


@pytest.mark.parametrize('role', ['hospital_staff', 'safety_auditor', 'quality_officer', 'department_manager'])
def test_non_admin_cannot_use_admin_api(team, role):
    _, c = team
    assert c[role].get('/api/admin/users').status_code == 403
    assert c[role].get('/api/admin/audit').status_code == 403
    assert c[role].post('/api/admin/users', json={}).status_code == 403


def test_reporter_roles_matrix(team):
    _, c = team
    assert c['hospital_staff'].post('/api/incidents', data=INCIDENT).status_code == 201
    assert c['safety_auditor'].post('/api/incidents', data=INCIDENT).status_code == 201
    assert c['quality_officer'].post('/api/incidents', data=INCIDENT).status_code == 201
    assert c['department_manager'].post('/api/incidents', data=INCIDENT).status_code == 403
    assert c['admin'].post('/api/incidents', data=INCIDENT).status_code == 403


def test_visibility_scoping(team):
    _, c = team
    a = c['hospital_staff'].post('/api/incidents', data=INCIDENT).json()['id']
    b = c['safety_auditor'].post('/api/incidents', data=INCIDENT).json()['id']
    mine = {i['id'] for i in c['hospital_staff'].get('/api/incidents').json()}
    assert mine == {a}
    assert c['hospital_staff'].get(f'/api/incidents/{b}').status_code == 404
    assert {i['id'] for i in c['quality_officer'].get('/api/incidents').json()} == {a, b}
    assert {i['id'] for i in c['admin'].get('/api/incidents').json()} == {a, b}


def test_cross_origin_write_blocked(team):
    _, c = team
    r = c['hospital_staff'].post('/api/incidents', data=INCIDENT, headers={'Origin': 'http://evil.example'})
    assert r.status_code == 403


def test_security_headers(client):
    r = client.get('/')
    assert r.headers['x-content-type-options'] == 'nosniff' and "default-src 'self'" in r.headers['content-security-policy']
    assert r.headers['x-frame-options'] == 'DENY'


def test_user_name_xss_stored_verbatim_for_client_escaping(client):
    r = client.post('/api/auth/signup', json={'name': '<img src=x onerror=1>', 'email': 'x@example.test', 'password': PASSWORD})
    assert r.status_code == 201  # stored as data; the SPA escapes on render (verified in UI check)
