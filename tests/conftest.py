import io
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv('CAPA_DB_PATH', str(tmp_path / 'test.db'))
    monkeypatch.setenv('CAPA_UPLOAD_DIR', str(tmp_path / 'uploads'))
    monkeypatch.setenv('CAPA_SECRET_KEY', 'test-secret-not-for-production-use-0123456789')
    from app import db as dbmod, security
    dbmod.reset_init_cache()
    security.throttle.reset_all()
    security.signin_verify_throttle.reset_all()
    security.recovery_email_throttle.reset_all()
    security.recovery_ip_throttle.reset_all()
    return tmp_path


@pytest.fixture()
def client(env):
    from starlette.testclient import TestClient
    from app.main import app
    with TestClient(app, base_url='http://testserver') as c:
        yield c


PASSWORD = 'CorrectHorse-1234'


@pytest.fixture()
def make_user(env):
    from app.main import create_user

    def _make(role, name=None, email=None, **kw):
        name = name or role.replace('_', ' ').title()
        email = email or f'{role}@example.test'
        return create_user(name, email, PASSWORD, role, **kw)
    return _make


@pytest.fixture()
def login(client):
    from starlette.testclient import TestClient
    from app.main import app
    sessions = []

    def _login(email):
        c = TestClient(app, base_url='http://testserver')
        c.__enter__()
        sessions.append(c)
        r = c.post('/api/auth/login', json={'email': email, 'password': PASSWORD})
        assert r.status_code == 200, r.text
        return c
    yield _login
    for s in sessions:
        s.__exit__(None, None, None)


@pytest.fixture()
def team(make_user, login):
    """One user per role, each with an authenticated client."""
    ids = {}
    clients = {}
    for role in ('hospital_staff', 'safety_auditor', 'quality_officer', 'department_manager', 'admin'):
        # Managers no longer get facility-wide access by default: the shared test manager is granted it explicitly.
        ids[role] = make_user(role, facility_access=True) if role == 'department_manager' else make_user(role)
    for role in ids:
        clients[role] = login(f'{role}@example.test')
    return ids, clients


def png_bytes(size=(20, 20), color=(10, 120, 150), fmt='PNG', exif=False):
    from PIL import Image
    buf = io.BytesIO()
    im = Image.new('RGB', size, color)
    kw = {}
    if exif:
        ex = Image.Exif()
        ex[0x010F] = 'SecretCameraMaker'
        kw['exif'] = ex
    im.save(buf, format=fmt, **kw)
    return buf.getvalue()


INCIDENT = {
    'title': 'Sterilisation indicator failed on instrument pack',
    'description': 'Chemical indicator inside the instrument pack showed an incomplete sterilisation result when the pack was opened in the theatre store.',
    'department': 'Central Sterile Services', 'location': 'CSSD Autoclave 2', 'occurred_on': '2026-11-20',
    'quantity_affected': '20', 'rework_cost_per_unit': '150', 'downtime_hours': '2', 'downtime_cost_per_hour': '2000',
}
