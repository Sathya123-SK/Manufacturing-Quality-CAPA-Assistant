"""Regression tests for v3 enhancements: cross-role/department visibility, Safety Auditor investigation,
Quality Officer review, incident editing/cancellation/resolution, action progress & evidence,
sign-in security verification, v3->v4 migration, and authorisation checks."""
import sqlite3
from datetime import date, timedelta

import pytest
from starlette.testclient import TestClient

from tests.conftest import INCIDENT, PASSWORD, png_bytes

FUTURE = (date.today() + timedelta(days=14)).isoformat()


def _create_role(make_user, login, role, email, name=None, dept='', facility=False):
    from app.db import db
    uid = make_user(role, name=name or role.title(), email=email)
    con = db()
    con.execute('UPDATE users SET department=?, facility_access=? WHERE id=?', (dept, int(facility), uid))
    con.commit()
    con.close()
    return uid, login(email)


def test_cross_role_and_department_visibility(make_user, login):
    from app.main import app
    staff_id, staff_c = _create_role(make_user, login, 'hospital_staff', 's1@test.org', 'Ward Staff', dept='Inpatient Ward')
    other_staff_id, other_staff_c = _create_role(make_user, login, 'hospital_staff', 's2@test.org', 'Lab Staff', dept='Laboratory')
    aud_ward_id, aud_ward_c = _create_role(make_user, login, 'safety_auditor', 'aw@test.org', 'Ward Auditor', dept='Inpatient Ward')
    aud_fac_id, aud_fac_c = _create_role(make_user, login, 'safety_auditor', 'af@test.org', 'Facility Auditor', facility=True)
    dm_lab_id, dm_lab_c = _create_role(make_user, login, 'department_manager', 'dml@test.org', 'Lab Manager', dept='Laboratory')
    qo_id, qo_c = _create_role(make_user, login, 'quality_officer', 'qo@test.org', 'Quality Officer')
    adm_id, adm_c = _create_role(make_user, login, 'admin', 'adm@test.org', 'Admin User')

    t_ward = staff_c.post('/api/incidents', data={**INCIDENT, 'department': 'Inpatient Ward'}).json()['id']
    t_lab = other_staff_c.post('/api/incidents', data={**INCIDENT, 'department': 'Laboratory'}).json()['id']

    # Ward auditor sees ward incident, NOT lab incident
    assert {i['id'] for i in aud_ward_c.get('/api/incidents').json()} == {t_ward}
    assert aud_ward_c.get(f'/api/incidents/{t_lab}').status_code == 404

    # Facility auditor sees both
    assert {i['id'] for i in aud_fac_c.get('/api/incidents').json()} == {t_ward, t_lab}

    # Lab manager sees lab incident ONLY, cannot approve ward incident
    assert {i['id'] for i in dm_lab_c.get('/api/incidents').json()} == {t_lab}
    assert dm_lab_c.get(f'/api/incidents/{t_ward}').status_code == 404

    # Staff isolation until shared
    assert other_staff_c.get(f'/api/incidents/{t_ward}').status_code == 404
    r = qo_c.post(f'/api/incidents/{t_ward}/share', json={'user_id': other_staff_id, 'note': 'Relevant cross-ward alert'})
    assert r.status_code == 200
    assert other_staff_c.get(f'/api/incidents/{t_ward}').status_code == 200
    assert t_ward in {i['id'] for i in other_staff_c.get('/api/incidents').json()}

    # Admin retains organisation-wide visibility
    assert {i['id'] for i in adm_c.get('/api/incidents').json()} == {t_ward, t_lab}


def test_auditor_investigation_quality_review_and_full_lifecycle(make_user, login):
    staff_id, staff_c = _create_role(make_user, login, 'hospital_staff', 's@test.org', 'Staff One', dept='Inpatient Ward')
    aud_id, aud_c = _create_role(make_user, login, 'safety_auditor', 'a@test.org', 'Auditor One', dept='Inpatient Ward')
    qo_id, qo_c = _create_role(make_user, login, 'quality_officer', 'q@test.org', 'Quality Officer')
    dm_id, dm_c = _create_role(make_user, login, 'department_manager', 'm@test.org', 'Manager', dept='Inpatient Ward')
    adm_id, adm_c = _create_role(make_user, login, 'admin', 'ad@test.org', 'Admin')

    # Stage 1: report with manual category, preview, and manual finance (1 * 400 + 2 * 4 = 408)
    prev = staff_c.post('/api/incidents/preview', json={
        'title': 'Hand hygiene dispenser broken on Ward 4',
        'description': 'Wall-mounted hand rub dispenser pump was cracked and leaking on the ward entrance.',
        'quantity_affected': '1', 'rework_cost_per_unit': '400', 'downtime_hours': '2', 'downtime_cost_per_hour': '4',
    })
    assert prev.status_code == 200 and prev.json()['financial_estimate']['total'] == 408

    r = staff_c.post('/api/incidents', data={
        'title': 'Hand hygiene dispenser broken on Ward 4',
        'description': 'Wall-mounted hand rub dispenser pump was cracked and leaking on the ward entrance.',
        'department': 'Inpatient Ward', 'location': 'Ward 4 entrance', 'occurred_on': '2026-11-25',
        'category': 'infection_control', 'severity': 'High',
        'quantity_affected': '1', 'rework_cost_per_unit': '400', 'downtime_hours': '2', 'downtime_cost_per_hour': '4',
    })
    assert r.status_code == 201
    tid = r.json()['id']
    assert r.json()['financial_estimate']['total'] == 408

    # Admin assigns Safety Auditor
    assert adm_c.post(f'/api/incidents/{tid}/assign-investigator', json={'investigator_id': aud_id}).status_code == 200

    # Stage 2: Safety Auditor starts investigation, edits, uploads evidence, submits for Quality Review
    assert aud_c.post(f'/api/incidents/{tid}/start-investigation', json={}).status_code == 200
    assert aud_c.put(f'/api/incidents/{tid}/investigation', json={
        'root_cause': 'Plastic mounting bracket fatigued and cracked during refill.',
        'findings': 'Inspected all 6 dispensers in Ward 4; two brackets showed hairline cracks.',
        'containment': 'Replaced broken unit immediately and placed temporary tabletop bottle.',
        'contributing_factors': 'Heavy push force during cartridge replacement; no inspection checklist.',
        'investigation_conclusion': 'Replace bracket design and add weekly visual inspection.',
    }).status_code == 200
    ev = aud_c.post(f'/api/incidents/{tid}/evidence', data={'stage': 'investigation', 'caption': 'Cracked bracket'},
                    files={'image': ('ev.png', png_bytes(), 'image/png')})
    assert ev.status_code == 201
    ev_url = ev.json()['url']
    assert aud_c.get(ev_url).status_code == 200

    assert aud_c.post(f'/api/incidents/{tid}/submit-for-quality-review', json={}).status_code == 200
    d = aud_c.get(f'/api/incidents/{tid}').json()
    assert d['status'] == 'Pending Quality Review'
    assert 'edit_investigation' not in d['available_actions']
    assert aud_c.put(f'/api/incidents/{tid}/investigation', json={'root_cause': 'Late edit blocked'}).status_code == 409

    # Stage 3: Quality Officer requests corrections -> Auditor updates -> QO accepts
    assert qo_c.post(f'/api/incidents/{tid}/review-investigation', json={'decision': 'return', 'note': 'Please specify how many brackets across Ward 3 were also checked.'}).status_code == 200
    assert qo_c.get(f'/api/incidents/{tid}').json()['status'] == 'Correction Required'
    assert aud_c.put(f'/api/incidents/{tid}/investigation', json={'findings': 'Checked Ward 3 and Ward 4; all 12 dispensers inspected.'}).status_code == 200
    assert aud_c.post(f'/api/incidents/{tid}/submit-for-quality-review', json={}).status_code == 200
    assert qo_c.post(f'/api/incidents/{tid}/review-investigation', json={'decision': 'accept', 'note': 'Thorough check.'}).status_code == 200

    # QO creates CAPA actions & submits to Manager
    a1 = qo_c.post(f'/api/incidents/{tid}/actions', json={'kind': 'corrective', 'description': 'Install reinforced brackets in Ward 4', 'owner_id': staff_id, 'due_date': FUTURE}).json()['id']
    a2 = qo_c.post(f'/api/incidents/{tid}/actions', json={'kind': 'preventive', 'description': 'Add dispenser bracket check to weekly round', 'owner_id': staff_id, 'due_date': FUTURE}).json()['id']
    assert qo_c.post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 200

    # Stage 4: Manager rejects with mandatory reason, QO resubmits, Manager approves
    assert dm_c.post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'reject', 'note': ''}).status_code == 400
    assert dm_c.post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'reject', 'note': 'Extend bracket replacement to Ward 3 as well.'}).status_code == 200
    assert qo_c.post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 200
    assert dm_c.post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'approve', 'note': 'Approved.'}).status_code == 200

    # Stage 5: Action owner tracks progress, uploads action evidence, completes actions
    assert staff_c.patch(f'/api/incidents/{tid}/actions/{a1}', json={'status': 'In Progress', 'note': 'Brackets ordered'}).status_code == 200
    assert staff_c.patch(f'/api/incidents/{tid}/actions/{a1}', json={'status': 'In Progress', 'note': 'Installation 50% done'}).status_code == 200
    aev = staff_c.post(f'/api/incidents/{tid}/evidence', data={'stage': 'action', 'action_id': a1, 'caption': 'Installed bracket'},
                       files={'image': ('done.png', png_bytes(), 'image/png')})
    assert aev.status_code == 201
    assert staff_c.patch(f'/api/incidents/{tid}/actions/{a1}', json={'status': 'Completed', 'note': 'All brackets installed'}).status_code == 200
    assert staff_c.patch(f'/api/incidents/{tid}/actions/{a2}', json={'status': 'Completed', 'note': 'Checklist updated'}).status_code == 200
    assert qo_c.get(f'/api/incidents/{tid}').json()['status'] == 'Awaiting Effectiveness Verification'

    # Stage 6: Verification & Closure
    assert qo_c.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Verified for 14 days with zero broken brackets.'}).status_code == 200
    assert dm_c.post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': 'Closed cleanly.'}).status_code == 200
    final = adm_c.get(f'/api/incidents/{tid}').json()
    assert final['status'] == 'Closed'
    events = [a['event'] for a in final['activity']]
    assert 'Investigator assigned' in events
    assert 'Investigation submitted for Quality Review' in events
    assert 'Investigation returned for correction' in events
    assert 'Investigation accepted by Quality Officer' in events
    assert 'Action progress updated' in events
    assert 'Action evidence uploaded' in events


def test_incident_editing_cancellation_and_resolution(make_user, login):
    staff_id, staff_c = _create_role(make_user, login, 'hospital_staff', 's@test.org', dept='Emergency')
    dm_id, dm_c = _create_role(make_user, login, 'department_manager', 'm@test.org', dept='Emergency')
    qo_id, qo_c = _create_role(make_user, login, 'quality_officer', 'q@test.org')
    adm_id, adm_c = _create_role(make_user, login, 'admin', 'ad@test.org')

    tid = staff_c.post('/api/incidents', data={**INCIDENT, 'department': 'Emergency'},
                       files={'image': ('init.png', png_bytes(), 'image/png')}).json()['id']

    # Reporter edits description and manual financial figures
    ed = staff_c.put(f'/api/incidents/{tid}', data={
        'title': 'Updated sterilisation indicator issue',
        'description': 'Corrected description with full autoclave cycle details and pack count.',
        'department': 'Emergency',
        'category': 'sterilisation',
        'quantity_affected': '1', 'rework_cost_per_unit': '400', 'downtime_hours': '2', 'downtime_cost_per_hour': '4',
    }, files={'image': ('new.png', png_bytes(color=(200, 10, 10)), 'image/png')})
    assert ed.status_code == 200
    body = ed.json()
    assert body['estimate']['total'] == 408
    assert any(a['event'] == 'Incident edited' for a in body['activity'])
    assert len(body['evidence']) == 1  # previous image archived, never deleted

    # Manager cannot edit incident report details
    assert dm_c.put(f'/api/incidents/{tid}', json={'title': 'Manager edit'}).status_code == 403

    # Admin can manage / edit / resolve / reopen / cancel
    assert adm_c.put(f'/api/incidents/{tid}', json={'location': 'Emergency Bay 2'}).status_code == 200
    # Resolve can no longer bypass the CAPA lifecycle (full coverage in test_phase2_bypass_fixes.py)
    assert adm_c.post(f'/api/incidents/{tid}/resolve', json={'note': 'Immediate engineering fix verified and accepted.'}).status_code == 409
    assert adm_c.get(f'/api/incidents/{tid}').json()['status'] == 'Submitted'
    assert qo_c.post(f'/api/incidents/{tid}/start-investigation', json={}).status_code == 200

    # Cancellation requires mandatory reason and preserves record
    assert staff_c.post(f'/api/incidents/{tid}/cancel', json={'reason': 'Reporter cannot cancel once under investigation'}).status_code == 403
    assert adm_c.post(f'/api/incidents/{tid}/cancel', json={'reason': ''}).status_code == 400
    assert adm_c.post(f'/api/incidents/{tid}/cancel', json={'reason': 'Duplicate entry of HQ-0001; preserving record for audit.'}).status_code == 200
    cancelled = adm_c.get(f'/api/incidents/{tid}').json()
    assert cancelled['status'] == 'Cancelled' and cancelled['cancelled_by'] == 'Admin' and cancelled['available_actions'] == []


def test_login_does_not_require_security_question(team, env):
    from app.main import app
    ids, c = team

    # Recovery questions remain configured, but are not required for normal login.
    r = c['hospital_staff'].post('/api/auth/recovery/setup', json={
        'current_password': PASSWORD,
        'questions': [
            {'id': 'first_school', 'answer': 'Greenwood High'},
            {'id': 'first_pet', 'answer': 'Maximus'},
        ],
    })
    assert r.status_code == 200

    anon = TestClient(app, base_url='http://testserver')
    bad = anon.post('/api/auth/login', json={
        'email': 'hospital_staff@example.test',
        'password': 'wrong-password-1',
    })
    assert bad.status_code == 401
    assert anon.get('/api/auth/me').status_code == 401

    good = anon.post('/api/auth/login', json={
        'email': 'hospital_staff@example.test',
        'password': PASSWORD,
    })
    assert good.status_code == 200
    assert good.json()['user']['email'] == 'hospital_staff@example.test'
    assert 'requires_verification' not in good.json()
    assert anon.get('/api/auth/me').status_code == 200



def test_v3_to_v4_migration_preserves_all_records(env, monkeypatch):
    path = env / 'v3.db'
    con = sqlite3.connect(path)
    con.execute('''CREATE TABLE tickets (
      id TEXT PRIMARY KEY, created_at TEXT, reporter TEXT, product TEXT, batch TEXT, machine TEXT,
      description TEXT, defect TEXT, confidence REAL, severity TEXT, image_path TEXT,
      similar_cases TEXT, recommendations TEXT, status TEXT, qc_note TEXT,
      estimated_cost REAL, finance_note TEXT, manager_note TEXT,
      created_by TEXT, title TEXT, department TEXT, category TEXT)''')
    con.execute('''CREATE TABLE users (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL, token_version INTEGER NOT NULL DEFAULT 0, must_change_password INTEGER NOT NULL DEFAULT 0)''')
    con.execute("INSERT INTO users VALUES ('U1','Nurse A','n@x.test','pbkdf2_sha256$1$00$00','hospital_staff',1,'2026-01-01',0,0)")
    con.execute("INSERT INTO tickets (id,created_at,reporter,title,description,department,category,severity,status,created_by) VALUES ('HQ-V3','2026-01-02','Nurse A','Wet floor','Wet floor near reception desk','Emergency','facility_hazard','Medium','Submitted','U1')")
    con.execute('PRAGMA user_version=3')
    con.commit()
    con.close()

    monkeypatch.setenv('CAPA_DB_PATH', str(path))
    from app import db as dbmod
    dbmod.reset_init_cache()
    migrated = dbmod.db()
    assert migrated.execute('PRAGMA user_version').fetchone()[0] == dbmod.SCHEMA_VERSION
    assert migrated.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 1
    assert migrated.execute('SELECT COUNT(*) FROM tickets').fetchone()[0] == 1
    assert migrated.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='evidence'").fetchone() is not None
    assert migrated.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='incident_shares'").fetchone() is not None
    migrated.close()
    assert (env / f'v3.db.pre-v{dbmod.SCHEMA_VERSION}.bak').exists()


def test_new_mutating_endpoints_require_authentication(team):
    _, c = team
    tid = c['hospital_staff'].post('/api/incidents', data=INCIDENT).json()['id']
    from app.main import app
    anon = TestClient(app, base_url='http://testserver')
    calls = [
        ('post', '/api/incidents/preview', {}),
        ('put', f'/api/incidents/{tid}', {}),
        ('patch', f'/api/incidents/{tid}', {}),
        ('post', f'/api/incidents/{tid}/assign-investigator', {}),
        ('post', f'/api/incidents/{tid}/submit-for-quality-review', {}),
        ('post', f'/api/incidents/{tid}/review-investigation', {}),
        ('post', f'/api/incidents/{tid}/share', {}),
        ('post', f'/api/incidents/{tid}/cancel', {}),
        ('post', f'/api/incidents/{tid}/resolve', {}),
        ('post', f'/api/incidents/{tid}/reopen', {}),
        ('post', f'/api/incidents/{tid}/evidence', {}),
    ]
    for method, url, body in calls:
        r = getattr(anon, method)(url, json=body)
        assert r.status_code == 401, (method, url, r.status_code)
