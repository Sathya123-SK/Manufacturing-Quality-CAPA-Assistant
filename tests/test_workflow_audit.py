"""Phase B audit: transitions, ownership, cross-incident integrity, server-side role enforcement, history."""
from datetime import date, timedelta

import pytest
from tests.conftest import INCIDENT
from tests.test_workflow import FUTURE, _accept_investigation, _approve, _complete_actions, _submit, _to_pending_approval, status


def _two_owner_plan(ids, c, tid):
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    qo.put(f'/api/incidents/{tid}/investigation', json={'root_cause': 'Root cause recorded for audit test.', 'category': 'facility_hazard'})
    a = qo.post(f'/api/incidents/{tid}/actions', json={'kind': 'corrective', 'description': 'Clear the obstruction', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE}).json()['id']
    b = qo.post(f'/api/incidents/{tid}/actions', json={'kind': 'preventive', 'description': 'Mark storage bays', 'owner_id': ids['safety_auditor'], 'due_date': FUTURE}).json()['id']
    _accept_investigation(c, tid)
    assert qo.post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 200
    return a, b


def test_investigation_can_be_edited_repeatedly_before_submission_but_not_after(team):
    ids, c = team
    tid = _submit(c)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    for i in range(3):
        assert qo.put(f'/api/incidents/{tid}/investigation', json={'root_cause': f'Draft root cause revision {i} text', 'findings': f'f{i}', 'containment': f'c{i}'}).status_code == 200
    d = qo.get(f'/api/incidents/{tid}').json()
    assert d['root_cause'].endswith('revision 2 text') and d['findings'] == 'f2' and d['containment'] == 'c2'
    assert sum(a['event'] == 'Investigation updated' for a in d['activity']) == 3
    qo.put(f'/api/incidents/{tid}/investigation', json={'category': 'sterilisation'})
    for kind in ('corrective', 'preventive'):
        qo.post(f'/api/incidents/{tid}/actions', json={'kind': kind, 'description': f'{kind} step text', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE})
    _accept_investigation(c, tid)
    assert qo.post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 200
    # locked while pending approval and after approval
    assert qo.put(f'/api/incidents/{tid}/investigation', json={'root_cause': 'Sneaky post-submission change here'}).status_code == 409
    assert qo.post(f'/api/incidents/{tid}/actions', json={'kind': 'corrective', 'description': 'late addition', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE}).status_code == 409
    _approve(c, tid)
    assert qo.put(f'/api/incidents/{tid}/investigation', json={'root_cause': 'Sneaky post-approval change here'}).status_code == 409


def test_actions_belong_to_their_incident(team):
    ids, c = team
    t1, t2 = _submit(c), _submit(c)
    a1, b1 = _two_owner_plan(ids, c, t1)
    a2, b2 = _two_owner_plan(ids, c, t2)
    _approve(c, t1); _approve(c, t2)
    # action id of incident 1 addressed through incident 2's URL -> not found, nothing changes
    assert c['quality_officer'].patch(f'/api/incidents/{t2}/actions/{a1}', json={'status': 'In Progress'}).status_code == 404
    assert c['quality_officer'].delete(f'/api/incidents/{t2}/actions/{a1}').status_code in (404, 409)
    d1 = c['quality_officer'].get(f'/api/incidents/{t1}').json()
    assert {a['id'] for a in d1['actions']} == {a1, b1} and all(a['status'] == 'Assigned' for a in d1['actions'])
    d2 = c['quality_officer'].get(f'/api/incidents/{t2}').json()
    assert {a['id'] for a in d2['actions']} == {a2, b2}
    # completing the actions of incident 1 does not move incident 2
    for aid, role in ((a1, 'hospital_staff'), (b1, 'safety_auditor')):
        assert c[role].patch(f'/api/incidents/{t1}/actions/{aid}', json={'status': 'Completed', 'note': 'Completed and checked'}).status_code == 200
    assert status(c, t1) == 'Awaiting Effectiveness Verification' and status(c, t2) == 'Approved - Actions In Progress'


def test_owner_cannot_touch_someone_elses_action(team):
    ids, c = team
    tid = _submit(c)
    a, b = _two_owner_plan(ids, c, tid)
    _approve(c, tid)
    assert c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{b}', json={'status': 'Completed', 'note': 'not mine to complete'}).status_code == 403
    assert c['safety_auditor'].patch(f'/api/incidents/{tid}/actions/{a}', json={'status': 'In Progress'}).status_code == 403
    assert c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{a}', json={'status': 'In Progress'}).status_code == 200
    # QO may update any action; manager and admin never
    assert c['quality_officer'].patch(f'/api/incidents/{tid}/actions/{b}', json={'status': 'Completed', 'note': 'verified done on site'}).status_code == 200
    for role in ('department_manager', 'admin'):
        assert c[role].patch(f'/api/incidents/{tid}/actions/{a}', json={'status': 'Completed', 'note': 'attempt'}).status_code in (403, 404)


def test_actions_list_is_per_owner(team):
    ids, c = team
    tid = _submit(c)
    a, b = _two_owner_plan(ids, c, tid)
    assert [x['id'] for x in c['hospital_staff'].get('/api/actions/mine').json()] == [a]
    assert [x['id'] for x in c['safety_auditor'].get('/api/actions/mine').json()] == [b]
    assert c['department_manager'].get('/api/actions/mine').json() == []


def test_completion_evidence_is_stored_and_displayed(team):
    ids, c = team
    tid = _submit(c)
    a, b = _two_owner_plan(ids, c, tid)
    _approve(c, tid)
    c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{a}', json={'status': 'Completed', 'note': 'Boxes removed, photo taken, exit clear.'})
    act = [x for x in c['quality_officer'].get(f'/api/incidents/{tid}').json()['actions'] if x['id'] == a][0]
    assert act['completion_note'].startswith('Boxes removed') and act['completed_at'] and act['status'] == 'Completed'


def test_verification_and_closure_roles(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid); _approve(c, tid); _complete_actions(c, tid)
    body = {'outcome': 'Effective', 'note': 'Checked for thirty days without recurrence.'}
    for role in ('hospital_staff', 'safety_auditor', 'department_manager', 'admin'):
        assert c[role].post(f'/api/incidents/{tid}/verification', json=body).status_code in (403, 404), role
    assert c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Maybe', 'note': 'long enough note here'}).status_code == 400
    assert c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'short'}).status_code == 400
    assert c['quality_officer'].post(f'/api/incidents/{tid}/verification', json=body).status_code == 200
    for role in ('hospital_staff', 'safety_auditor', 'quality_officer', 'admin'):
        assert c[role].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': ''}).status_code in (403, 404), role
    assert status(c, tid) == 'Pending Closure Acceptance'
    assert c['department_manager'].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': ''}).status_code == 200


def test_closed_incident_is_immutable(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid); _approve(c, tid); _complete_actions(c, tid)
    c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Checked for thirty days without recurrence.'})
    c['department_manager'].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': ''})
    qo, dm = c['quality_officer'], c['department_manager']
    for r in (qo.post(f'/api/incidents/{tid}/start-investigation', json={}), qo.put(f'/api/incidents/{tid}/investigation', json={'root_cause': 'changing history'}),
              qo.post(f'/api/incidents/{tid}/request-info', json={'note': 'reopen please'}), qo.post(f'/api/incidents/{tid}/submit-for-approval', json={}),
              dm.post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'reject', 'note': 'trying to reject closed'}),
              qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Ineffective', 'note': 'too late for this now'}),
              dm.post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': ''})):
        assert r.status_code == 409, r.text


def test_earlier_cycle_actions_cannot_be_updated_after_reopen(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid); _approve(c, tid)
    old = c['quality_officer'].get(f'/api/incidents/{tid}').json()['actions']
    _complete_actions(c, tid)
    c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Ineffective', 'note': 'Problem came back after actions.'})
    assert c['quality_officer'].patch(f'/api/incidents/{tid}/actions/{old[0]["id"]}', json={'status': 'In Progress'}).status_code == 409


def test_history_records_responsible_user_for_every_transition(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid); _approve(c, tid); _complete_actions(c, tid)
    c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Checked for thirty days without recurrence.'})
    c['department_manager'].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': ''})
    from app.db import db
    con = db()
    rows = [dict(r) for r in con.execute('SELECT * FROM activity WHERE ticket_id=? ORDER BY id', (tid,))]
    con.close()
    expect = {'Incident submitted': 'hospital_staff', 'Investigation started': 'quality_officer', 'Investigation updated': 'quality_officer',
              'Corrective action assigned': 'quality_officer', 'Preventive action assigned': 'quality_officer',
              'Submitted for manager approval': 'quality_officer', 'Manager approved plan': 'department_manager',
              'Action completed': 'hospital_staff', 'Verified effective': 'quality_officer', 'Verification accepted — incident closed': 'department_manager'}
    by_event = {}
    for r in rows:
        by_event.setdefault(r['event'], r)
    for event, role in expect.items():
        assert event in by_event, event
        assert by_event[event]['actor_role'] == role and by_event[event]['actor_id'] == ids[role] and by_event[event]['at'], event
    assert by_event['All actions completed']['actor_role'] == 'system'
    assert [r['id'] for r in rows] == sorted(r['id'] for r in rows)  # append-only ordering


def test_every_mutating_endpoint_requires_authentication(team):
    ids, c = team
    tid = _submit(c)
    from starlette.testclient import TestClient
    from app.main import app
    a = TestClient(app)
    calls = [('post', '/api/incidents', {}), ('post', f'/api/incidents/{tid}/start-investigation', {}),
             ('put', f'/api/incidents/{tid}/investigation', {}), ('post', f'/api/incidents/{tid}/actions', {}),
             ('patch', f'/api/incidents/{tid}/actions/X', {}), ('delete', f'/api/incidents/{tid}/actions/X', None),
             ('post', f'/api/incidents/{tid}/submit-for-approval', {}), ('post', f'/api/incidents/{tid}/manager-decision', {}),
             ('post', f'/api/incidents/{tid}/verification', {}), ('post', f'/api/incidents/{tid}/closure-decision', {}),
             ('post', f'/api/incidents/{tid}/request-info', {}), ('post', f'/api/incidents/{tid}/provide-info', {}),
             ('post', '/api/finance/estimate', {}), ('post', '/api/auth/change-password', {}), ('post', '/api/auth/recovery/setup', {}),
             ('post', '/api/admin/users', {}), ('patch', '/api/admin/users/U', {}), ('post', '/api/admin/users/U/reset-password', {})]
    for method, url, body in calls:
        r = getattr(a, method)(url, **({} if body is None else {'json': body}))
        assert r.status_code == 401, (method, url, r.status_code)


def test_manager_sees_estimate_and_cannot_edit_it(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    d = c['department_manager'].get(f'/api/incidents/{tid}').json()
    assert d['estimate']['total'] == 7000 and 'manager_decision' in d['available_actions'] and 'edit_investigation' not in d['available_actions']
    assert c['department_manager'].put(f'/api/incidents/{tid}/investigation', json={'quantity_affected': 1}).status_code == 403
