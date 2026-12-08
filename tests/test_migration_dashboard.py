import sqlite3
from datetime import date

from tests.conftest import INCIDENT

LEGACY_TICKETS = '''CREATE TABLE tickets (
  id TEXT PRIMARY KEY, created_at TEXT, reporter TEXT, product TEXT, batch TEXT, machine TEXT,
  description TEXT, defect TEXT, confidence REAL, severity TEXT, image_path TEXT,
  similar_cases TEXT, recommendations TEXT, status TEXT, qc_note TEXT,
  estimated_cost REAL, finance_note TEXT, manager_note TEXT)'''
LEGACY_USERS = '''CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)'''


def _legacy_db(path):
    con = sqlite3.connect(path)
    con.execute(LEGACY_TICKETS); con.execute(LEGACY_USERS)
    for i, (role) in enumerate(['quality_controller', 'manager', 'customer', 'inspector', 'financial_advisor', 'admin']):
        con.execute('INSERT INTO users VALUES (?,?,?,?,?,1,?)', (f'U{i}', f'User {i}', f'u{i}@x.test', 'pbkdf2_sha256$1$00$00', role, '2025-01-01'))
    con.execute("INSERT INTO tickets (id,created_at,reporter,product,description,defect,confidence,severity,status,estimated_cost) VALUES ('QCAPA-OLD1','2025-02-01T10:00:00+00:00','Old','Pump housing','Crack near hole','Crack',0.8,'High','Reviewed - Awaiting Manager Decision',500)")
    con.execute("INSERT INTO tickets (id,created_at,reporter,product,description,defect,confidence,severity,status) VALUES ('QCAPA-OLD2','2025-02-02T10:00:00+00:00','Old','Shaft','Undersized','Dimensional',0.7,'Medium','Approved - Action to Implement')")
    con.commit(); con.close()


def test_legacy_database_migrates_safely(env, monkeypatch):
    path = env / 'legacy.db'
    _legacy_db(path)
    monkeypatch.setenv('CAPA_DB_PATH', str(path))
    from app import db as dbmod
    dbmod.reset_init_cache()
    con = dbmod.db()
    roles = {r['id']: r['role'] for r in con.execute('SELECT id,role FROM users')}
    assert roles == {'U0': 'quality_officer', 'U1': 'department_manager', 'U2': 'hospital_staff', 'U3': 'safety_auditor', 'U4': 'department_manager', 'U5': 'admin'}
    t = {r['id']: dict(r) for r in con.execute('SELECT * FROM tickets')}
    assert t['QCAPA-OLD1']['status'] == 'Pending Manager Approval' and t['QCAPA-OLD2']['status'] == 'Approved - Actions In Progress'
    assert t['QCAPA-OLD1']['legacy_defect'] == 'Crack' and t['QCAPA-OLD1']['description'] == 'Crack near hole'
    assert t['QCAPA-OLD1']['title'] == 'Pump housing' and t['QCAPA-OLD1']['estimated_cost'] == 500
    assert con.execute('PRAGMA user_version').fetchone()[0] == dbmod.SCHEMA_VERSION
    con.close()
    assert (env / f'legacy.db.pre-v{dbmod.SCHEMA_VERSION}.bak').exists()  # pre-migration backup written
    # idempotent: second init does not duplicate or break anything
    dbmod.reset_init_cache(); con = dbmod.db()
    assert con.execute('SELECT COUNT(*) FROM tickets').fetchone()[0] == 2
    con.close()


def test_migrated_legacy_incident_visible_in_api(env, monkeypatch, make_user):
    path = env / 'legacy2.db'
    _legacy_db(path)
    monkeypatch.setenv('CAPA_DB_PATH', str(path))
    from app import db as dbmod
    dbmod.reset_init_cache()
    from starlette.testclient import TestClient
    from app.main import app, create_user
    from tests.conftest import PASSWORD
    create_user('QO Person', 'qo@example.test', PASSWORD, 'quality_officer')
    with TestClient(app) as c:
        c.post('/api/auth/login', json={'email': 'qo@example.test', 'password': PASSWORD})
        rows = {i['id']: i for i in c.get('/api/incidents').json()}
        assert rows['QCAPA-OLD1']['legacy'] and rows['QCAPA-OLD1']['estimated_total'] == 500 and rows['QCAPA-OLD2']['estimated_total'] is None
        d = c.get('/api/incidents/QCAPA-OLD1').json()
        assert d['legacy_defect'] == 'Crack' and d['estimate']['provided'] and d['estimate']['legacy_total_only'] and d['estimate']['total'] == 500
        assert c.get('/api/dashboard').json()['total_estimated_impact'] == 500


def test_dashboard_matches_database(team):
    ids, c = team
    s = c['hospital_staff']
    s.post('/api/incidents', data=INCIDENT)
    s.post('/api/incidents', data={**INCIDENT, 'title': 'Fire exit blocked by trolleys', 'description': 'Fire exit door on ward corridor blocked by stored linen trolleys and boxes.', 'quantity_affected': '0', 'rework_cost_per_unit': '0', 'downtime_hours': '0', 'downtime_cost_per_hour': '0'})
    c['safety_auditor'].post('/api/incidents', data=INCIDENT)
    qo = c['quality_officer'].get('/api/dashboard').json()
    assert qo['total'] == 3 and qo['open'] == 3 and qo['closed'] == 0
    assert qo['total_estimated_impact'] == 14000
    assert sum(qo['by_status'].values()) == 3 and sum(qo['by_severity'].values()) == 3
    assert sum(x['count'] for x in qo['by_category']) == 3
    assert sum(m['reported'] for m in qo['monthly']) == 3 and len(qo['monthly']) == 6
    assert qo['monthly'][-1]['month'] == date.today().isoformat()[:7]
    # scoped view for reporters
    mine = s.get('/api/dashboard').json()
    assert mine['total'] == 2 and mine['scope'] == 'your incidents'
    from app.db import db
    con = db()
    assert con.execute('SELECT COUNT(*) FROM tickets').fetchone()[0] == 3
    con.close()


def test_dashboard_actions_overdue_and_effectiveness(team):
    ids, c = team
    from tests.test_workflow import _submit, _to_pending_approval, _approve, _complete_actions
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    _approve(c, tid)
    from app.db import db
    con = db(); con.execute("UPDATE actions SET due_date='2020-01-01' WHERE ticket_id=? AND kind='corrective'", (tid,)); con.commit(); con.close()
    d = c['department_manager'].get('/api/dashboard').json()
    assert d['open_actions'] == 2 and d['overdue_actions'] == 1 and d['pending_approval'] == 0
    _complete_actions(c, tid)
    c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Ineffective', 'note': 'Failure recurred during week two.'})
    d = c['department_manager'].get('/api/dashboard').json()
    assert d['reopened'] == 1 and d['verification_effective_rate'] == 0.0 and d['avg_days_to_close'] is None


def test_my_actions_overdue_flag(team):
    ids, c = team
    from tests.test_workflow import _submit, _to_pending_approval
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    from app.db import db
    con = db(); con.execute("UPDATE actions SET due_date='2020-01-01'"); con.commit(); con.close()
    acts = c['hospital_staff'].get('/api/actions/mine').json()
    assert len(acts) == 2 and all(a['overdue'] for a in acts) and not any(a['actionable'] for a in acts)


def test_audit_log_admin_and_role_change_logged(team):
    ids, c = team
    c['hospital_staff'].post('/api/incidents', data=INCIDENT)
    c['admin'].patch(f'/api/admin/users/{ids["safety_auditor"]}', json={'role': 'hospital_staff', 'active': True})
    log = c['admin'].get('/api/admin/audit').json()
    events = [e['event'] for e in log]
    assert 'Incident submitted' in events and 'User account updated' in events


def test_model_endpoint_and_meta(team):
    _, c = team
    m = c['hospital_staff'].get('/api/model').json()
    assert m['cross_validation']['examples'] == m['training_examples'] and 'accuracy' in m['cross_validation']
    meta = c['hospital_staff'].get('/api/meta').json()
    assert len(meta['categories']) == 9 and meta['roles']['hospital_staff'] == 'Hospital Staff'
