from datetime import date, timedelta

import pytest
from tests.conftest import INCIDENT

FUTURE = (date.today() + timedelta(days=14)).isoformat()


def _submit(c, **kw):
    r = c['hospital_staff'].post('/api/incidents', data={**INCIDENT, **kw})
    assert r.status_code == 201, r.text
    return r.json()['id']


def _accept_investigation(c, tid):
    """Quality Review gate: record findings + conclusion, submit for Quality Review, Quality Officer accepts."""
    qo = c['quality_officer']
    r = qo.put(f'/api/incidents/{tid}/investigation', json={
        'findings': 'Load log lacks signed release step.',
        'investigation_conclusion': 'Release step control missing; corrective and preventive actions needed.'})
    assert r.status_code == 200, r.text
    r = qo.post(f'/api/incidents/{tid}/submit-for-quality-review', json={})
    assert r.status_code == 200, r.text
    r = qo.post(f'/api/incidents/{tid}/review-investigation', json={'decision': 'accept', 'note': 'Reviewed and accepted.'})
    assert r.status_code == 200, r.text


def _to_pending_approval(ids, c, tid):
    qo = c['quality_officer']
    assert qo.post(f'/api/incidents/{tid}/start-investigation', json={}).status_code == 200
    assert qo.put(f'/api/incidents/{tid}/investigation', json={
        'root_cause': 'Packs were released before the indicator check was completed.', 'category': 'sterilisation',
        'findings': 'Load log lacks signed release step.'}).status_code == 200
    for kind, text in (('corrective', 'Recall and reprocess all packs from the load'), ('preventive', 'Make indicator check a signed release step')):
        r = qo.post(f'/api/incidents/{tid}/actions', json={'kind': kind, 'description': text, 'owner_id': ids['hospital_staff'], 'due_date': FUTURE})
        assert r.status_code == 201, r.text
    _accept_investigation(c, tid)
    r = qo.post(f'/api/incidents/{tid}/submit-for-approval', json={})
    assert r.status_code == 200, r.text


def _approve(c, tid):
    r = c['department_manager'].post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'approve', 'note': 'Plan is adequate.'})
    assert r.status_code == 200, r.text


def _complete_actions(c, tid):
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    for a in d['actions']:
        if a['current_cycle']:
            r = c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{a["id"]}', json={'status': 'Completed', 'note': 'Done and checked'})
            assert r.status_code == 200, r.text


def status(c, tid):
    return c['quality_officer'].get(f'/api/incidents/{tid}').json()['status']


def test_full_lifecycle_to_closure(team):
    ids, c = team
    tid = _submit(c)
    assert status(c, tid) == 'Submitted'
    _to_pending_approval(ids, c, tid)
    assert status(c, tid) == 'Pending Manager Approval'
    _approve(c, tid)
    assert status(c, tid) == 'Approved - Actions In Progress'
    # staff owns both actions: first completion keeps state, second moves to verification
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    first, second = d['actions']
    r = c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{first["id"]}', json={'status': 'In Progress'})
    assert r.status_code == 200 and status(c, tid) == 'Approved - Actions In Progress'
    c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{first["id"]}', json={'status': 'Completed', 'note': 'Recall done'})
    assert status(c, tid) == 'Approved - Actions In Progress'
    c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{second["id"]}', json={'status': 'Completed', 'note': 'Step added'})
    assert status(c, tid) == 'Awaiting Effectiveness Verification'
    r = c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'No indicator failures in 30 days of loads.'})
    assert r.status_code == 200 and status(c, tid) == 'Pending Closure Acceptance'
    r = c['department_manager'].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': 'Accepted'})
    assert r.status_code == 200 and status(c, tid) == 'Closed'
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    events = [a['event'] for a in d['activity']]
    for e in ('Incident submitted', 'Investigation started', 'Investigation updated', 'Submitted for manager approval',
              'Manager approved plan', 'All actions completed', 'Verified effective', 'Verification accepted — incident closed'):
        assert e in events, e
    assert d['verifications'][0]['decision'] == 'Accepted'
    assert d['available_actions'] == []


def test_ineffective_verification_reopens_and_cycle_restarts(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    _approve(c, tid)
    _complete_actions(c, tid)
    r = c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Ineffective', 'note': 'Indicator failure recurred in the next week.'})
    assert r.status_code == 200
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    assert d['status'] == 'Reopened - Investigation Required' and d['reopen_count'] == 1
    qo = c['quality_officer']
    # cannot submit without NEW actions for the new cycle
    assert qo.post(f'/api/incidents/{tid}/start-investigation', json={}).status_code == 200
    r = qo.post(f'/api/incidents/{tid}/submit-for-approval', json={})
    assert r.status_code == 400 and 'corrective' in r.json()['detail']
    # old actions stay in the record and cannot be deleted
    old = d['actions'][0]
    assert qo.delete(f'/api/incidents/{tid}/actions/{old["id"]}').status_code == 409
    for kind in ('corrective', 'preventive'):
        assert qo.post(f'/api/incidents/{tid}/actions', json={'kind': kind, 'description': f'Second round {kind} step', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE}).status_code == 201
    _accept_investigation(c, tid)
    assert qo.post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 200
    _approve(c, tid)
    _complete_actions(c, tid)
    assert status(c, tid) == 'Awaiting Effectiveness Verification'
    c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Stable for four weeks of loads.'})
    c['department_manager'].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': ''})
    d = qo.get(f'/api/incidents/{tid}').json()
    assert d['status'] == 'Closed' and len(d['verifications']) == 2 and d['verifications'][0]['outcome'] == 'Ineffective'


def test_manager_rejection_returns_to_quality_officer(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    r = c['department_manager'].post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'reject', 'note': ''})
    assert r.status_code == 400  # rejection needs a reason
    r = c['department_manager'].post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'reject', 'note': 'Preventive action lacks an owner check.'})
    assert r.status_code == 200 and status(c, tid) == 'Rejected - Revision Required'
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    assert 'edit_investigation' in d['available_actions'] and d['manager_note'].startswith('Preventive')
    assert c['quality_officer'].post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 200
    assert status(c, tid) == 'Pending Manager Approval'


def test_closure_returned_goes_back_to_verification(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    _approve(c, tid)
    _complete_actions(c, tid)
    c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Looks fine after one week.'})
    r = c['department_manager'].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'return', 'note': 'One week is too short a sample.'})
    assert r.status_code == 200 and status(c, tid) == 'Awaiting Effectiveness Verification'


def test_request_more_information_roundtrip(team):
    ids, c = team
    tid = _submit(c)
    qo, staff = c['quality_officer'], c['hospital_staff']
    assert qo.post(f'/api/incidents/{tid}/request-info', json={'note': ''}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/request-info', json={'note': 'Which autoclave cycle number?'}).status_code == 200
    assert status(c, tid) == 'More Information Required'
    d = staff.get(f'/api/incidents/{tid}').json()
    assert 'provide_info' in d['available_actions'] and d['info_request'].startswith('Which')
    assert c['safety_auditor'].post(f'/api/incidents/{tid}/provide-info', json={'note': 'Cycle 14'}).status_code == 404
    assert staff.post(f'/api/incidents/{tid}/provide-info', json={'note': 'Cycle 14 on Autoclave 2'}).status_code == 200
    d = qo.get(f'/api/incidents/{tid}').json()
    assert d['status'] == 'Submitted' and 'Cycle 14 on Autoclave 2' in d['description']


# ---------------- role & state enforcement
def test_only_correct_roles_can_perform_each_step(team):
    ids, c = team
    tid = _submit(c)
    for role in ('hospital_staff', 'safety_auditor', 'department_manager', 'admin'):
        assert c[role].post(f'/api/incidents/{tid}/start-investigation', json={}).status_code in (403, 404), role
    c['quality_officer'].post(f'/api/incidents/{tid}/start-investigation', json={})
    for role in ('hospital_staff', 'department_manager', 'admin'):
        assert c[role].put(f'/api/incidents/{tid}/investigation', json={'root_cause': 'x' * 20}).status_code == 403
        assert c[role].post(f'/api/incidents/{tid}/actions', json={'kind': 'corrective'}).status_code == 403
        assert c[role].post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 403


def test_manager_decision_enforced(team):
    ids, c = team
    tid = _submit(c)
    # wrong state
    assert c['department_manager'].post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'approve'}).status_code == 409
    _to_pending_approval(ids, c, tid)
    for role in ('hospital_staff', 'quality_officer', 'safety_auditor', 'admin'):
        assert c[role].post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'approve', 'note': ''}).status_code in (403, 404)
    assert c['department_manager'].post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'maybe'}).status_code == 400


def test_cannot_skip_states(team):
    ids, c = team
    tid = _submit(c)
    qo, dm = c['quality_officer'], c['department_manager']
    assert qo.post(f'/api/incidents/{tid}/submit-for-approval', json={}).status_code == 409
    assert qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'long enough note'}).status_code == 409
    assert dm.post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept'}).status_code == 409
    assert qo.post(f'/api/incidents/{tid}/actions', json={'kind': 'corrective', 'description': 'abcdef', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE}).status_code == 409


def test_submit_requires_root_cause_confirmed_category_and_both_action_kinds(team):
    ids, c = team
    tid = _submit(c)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    r = qo.post(f'/api/incidents/{tid}/submit-for-approval', json={})
    detail = r.json()['detail']
    assert r.status_code == 400 and all(w in detail for w in ('root cause', 'category', 'corrective', 'preventive'))


def test_action_validation(team):
    ids, c = team
    tid = _submit(c)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    base = {'kind': 'corrective', 'description': 'Retrain staff', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE}
    assert qo.post(f'/api/incidents/{tid}/actions', json={**base, 'kind': 'other'}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/actions', json={**base, 'description': 'a'}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/actions', json={**base, 'owner_id': 'USR-NOBODY'}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/actions', json={**base, 'owner_id': ids['admin']}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/actions', json={**base, 'due_date': '2020-01-01'}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/actions', json={**base, 'due_date': 'tomorrow'}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/actions', json={**base, 'due_date': (date.today() + timedelta(days=900)).isoformat()}).status_code == 400
    aid = qo.post(f'/api/incidents/{tid}/actions', json=base).json()['id']
    assert qo.delete(f'/api/incidents/{tid}/actions/{aid}').status_code == 200
    assert qo.delete(f'/api/incidents/{tid}/actions/{aid}').status_code == 404


def test_action_update_permissions_and_rules(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    aid = c['quality_officer'].get(f'/api/incidents/{tid}').json()['actions'][0]['id']
    # not approved yet
    assert c['hospital_staff'].patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'In Progress'}).status_code == 409
    _approve(c, tid)
    assert c['safety_auditor'].patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'In Progress'}).status_code == 404
    assert c['department_manager'].patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'In Progress'}).status_code == 403
    staff = c['hospital_staff']
    assert staff.patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'Completed'}).status_code == 400  # needs note
    assert staff.patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'bogus'}).status_code == 400
    assert staff.patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'Assigned'}).status_code == 409
    assert staff.patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'Completed', 'note': 'All done here'}).status_code == 200
    assert staff.patch(f'/api/incidents/{tid}/actions/{aid}', json={'status': 'In Progress'}).status_code == 409


def test_action_owner_can_view_incident_but_not_investigator_data(team, make_user, login):
    ids, c = team
    tid = _submit(c)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    qo.post(f'/api/incidents/{tid}/actions', json={'kind': 'corrective', 'description': 'Check the steriliser', 'owner_id': ids['safety_auditor'], 'due_date': FUTURE})
    d = c['safety_auditor'].get(f'/api/incidents/{tid}')
    assert d.status_code == 200 and 'similar_cases' not in d.json() and 'recommendations' not in d.json()
    assert tid in {i['id'] for i in c['safety_auditor'].get('/api/incidents').json()}
    mine = c['safety_auditor'].get('/api/actions/mine').json()
    assert len(mine) == 1 and mine[0]['incident_id'] == tid


def test_severity_override_requires_justification_and_is_audited(team):
    ids, c = team
    tid = _submit(c)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    auto = qo.get(f'/api/incidents/{tid}').json()['severity']
    target = 'Low' if auto != 'Low' else 'High'
    assert qo.put(f'/api/incidents/{tid}/investigation', json={'severity': target}).status_code == 400
    assert qo.put(f'/api/incidents/{tid}/investigation', json={'severity': target, 'severity_justification': 'Isolated, contained before any use.'}).status_code == 200
    d = qo.get(f'/api/incidents/{tid}').json()
    assert d['severity'] == target and d['severity_overridden']
    assert any('overridden' in a['detail'] for a in d['activity'])
    assert qo.put(f'/api/incidents/{tid}/investigation', json={'severity': 'Extreme', 'severity_justification': 'xxxxxxxxxxxx'}).status_code == 400


def test_category_change_recomputes_severity_and_is_logged(team):
    ids, c = team
    tid = _submit(c, title='Weekly register not signed', description='The weekly cleaning register had no supervisor signature for the whole week in the ward.')
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    before = qo.get(f'/api/incidents/{tid}').json()
    assert qo.put(f'/api/incidents/{tid}/investigation', json={'category': 'bogus'}).status_code == 400
    assert qo.put(f'/api/incidents/{tid}/investigation', json={'category': 'sterilisation'}).status_code == 200
    after = qo.get(f'/api/incidents/{tid}').json()
    assert after['category'] == 'sterilisation' and after['category_confirmed']
    assert any('category' in a['detail'] for a in after['activity'])
    assert after['predicted_category'] == before['predicted_category']  # original model prediction preserved


def test_low_confidence_flag_and_dashboard_count(team):
    ids, c = team
    tid = _submit(c, title='Unclear thing happened', description='Something zzzz qqqq happened over there with the thing and stuff.')
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    assert d['low_confidence'] and not d['category_confirmed']
    assert c['quality_officer'].get('/api/dashboard').json()['low_confidence_unconfirmed'] == 1
    assert any('Low confidence' in n or 'low' in n.lower() for n in d['recommendations']['notes'])


def test_incident_input_validation(team):
    _, c = team
    s = c['hospital_staff']
    for bad in ({'title': 'abc'}, {'description': 'too short'}, {'department': 'Nowhere'}, {'occurred_on': '2999-01-01'},
                {'occurred_on': 'yesterday'}, {'title': ''}, {'description': 'x' * 3001}):
        assert s.post('/api/incidents', data={**INCIDENT, **bad}).status_code == 400, bad


def test_search_and_filters(team):
    ids, c = team
    a = _submit(c)
    b = _submit(c, title='Fire exit blocked by trolleys', description='Fire exit door on ward corridor blocked by stored linen trolleys and boxes.', department='Inpatient Ward')
    qo = c['quality_officer']
    assert {i['id'] for i in qo.get('/api/incidents?q=fire').json()} == {b}
    assert {i['id'] for i in qo.get('/api/incidents?category=facility_hazard').json()} == {b}
    assert {i['id'] for i in qo.get('/api/incidents?status=Submitted').json()} == {a, b}
    assert qo.get('/api/incidents?status=Closed').json() == []
    assert qo.get("/api/incidents?q=' OR 1=1 --").json() == []  # parameterised


def test_facility_records_feed_retrieval(team):
    ids, c = team
    a = _submit(c)
    _to_pending_approval(ids, c, a)
    # Phase 3: historical retrieval only draws on incidents whose CAPA plan has actually been
    # manager-approved (see tests/test_verification_plans.py for the exclusion itself), so the
    # manager approval step is needed here too before this case becomes retrievable history.
    _approve(c, a)
    b = _submit(c, title='Pack indicator again incomplete', description='Chemical indicator in the instrument pack again showed incomplete sterilisation in theatre store.')
    d = c['quality_officer'].get(f'/api/incidents/{b}').json()
    sources = {s['id']: s['source'] for s in d['similar_cases']}
    assert sources.get(a) == 'Facility record'
