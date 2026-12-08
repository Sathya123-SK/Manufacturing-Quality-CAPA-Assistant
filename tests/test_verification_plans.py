"""Phase 3: structured effectiveness-verification workflow, overdue tracking, and the tightened
historical-recommendation filter. Builds on the full-lifecycle helpers in tests/test_workflow.py."""
from datetime import date, timedelta

from tests.conftest import INCIDENT, PASSWORD
from tests.test_workflow import _approve, _complete_actions, _submit, _to_pending_approval

FUTURE = (date.today() + timedelta(days=14)).isoformat()
PAST = '2020-01-01'


def _to_await_verify(ids, c, tid):
    _to_pending_approval(ids, c, tid)
    _approve(c, tid)
    _complete_actions(c, tid)


def test_plan_requires_at_least_one_criterion_and_a_future_due_date(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    _approve(c, tid)
    qo = c['quality_officer']
    assert qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': [], 'due_date': FUTURE}).status_code == 400
    assert qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['Recheck the load log weekly'], 'due_date': PAST}).status_code == 400
    r = qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['Recheck the load log weekly for 4 weeks'], 'due_date': FUTURE})
    assert r.status_code == 201, r.text
    d = qo.get(f'/api/incidents/{tid}').json()
    assert len(d['verification_plans']) == 1
    plan = d['verification_plans'][0]
    assert plan['display_status'] == 'Open' and plan['criteria'] == ['Recheck the load log weekly for 4 weeks']
    assert 'create_verification_plan' not in d['available_actions']  # only one open plan per cycle


def test_duplicate_open_plan_rejected(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    _approve(c, tid)
    qo = c['quality_officer']
    assert qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['Check A'], 'due_date': FUTURE}).status_code == 201
    r = qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['Check B'], 'due_date': FUTURE})
    assert r.status_code == 409


def test_verification_suggestions_prefill_from_recommendation_engine(team):
    ids, c = team
    tid = _submit(c)
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    assert d['verification_suggestions'] and all(isinstance(s, str) for s in d['verification_suggestions'])


def test_effective_outcome_blocked_while_a_criterion_is_unmet(team):
    ids, c = team
    tid = _submit(c)
    _to_await_verify(ids, c, tid)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['No recurrence in 30 days', 'Staff retrained'], 'due_date': FUTURE})
    r = qo.post(f'/api/incidents/{tid}/verification', json={
        'outcome': 'Effective', 'note': 'All good except one item.',
        'criteria_results': {'0': True, '1': False}})
    assert r.status_code == 400, r.text
    r = qo.post(f'/api/incidents/{tid}/verification', json={
        'outcome': 'Ineffective', 'note': 'One criterion was not met after the window.',
        'criteria_results': {'0': True, '1': False}})
    assert r.status_code == 200
    assert c['quality_officer'].get(f'/api/incidents/{tid}').json()['status'] == 'Reopened - Investigation Required'


def test_missing_criteria_assessment_is_rejected(team):
    ids, c = team
    tid = _submit(c)
    _to_await_verify(ids, c, tid)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['No recurrence in 30 days'], 'due_date': FUTURE})
    r = qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Looks fine, did not check the box.'})
    assert r.status_code == 400
    r = qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'All criteria met.', 'criteria_results': {'0': True}})
    assert r.status_code == 200


def test_verification_without_an_explicit_plan_still_works(team):
    """Backward compatibility: calling /verification directly (no prior plan) still succeeds via
    an implicit auto-created plan, so existing integrations and the pre-Phase-3 API keep working."""
    ids, c = team
    tid = _submit(c)
    _to_await_verify(ids, c, tid)
    r = c['quality_officer'].post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'No criteria were pre-defined for this one.'})
    assert r.status_code == 200
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    assert len(d['verification_plans']) == 1 and d['verification_plans'][0]['auto_created'] == 1
    assert d['verification_plans'][0]['display_status'] == 'Completed'


def test_separation_of_duties_blocks_plan_creator_when_another_qo_exists(team, make_user, login):
    ids, c = team
    make_user('quality_officer', email='qo2@example.test')
    qo2 = login('qo2@example.test')
    tid = _submit(c)
    _to_await_verify(ids, c, tid)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['No recurrence in 30 days'], 'due_date': FUTURE})
    r = qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Same person who wrote the plan.', 'criteria_results': {'0': True}})
    assert r.status_code == 409, r.text
    r = qo2.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Independent verifier.', 'criteria_results': {'0': True}})
    assert r.status_code == 200, r.text


def test_separation_of_duties_not_enforced_for_sole_quality_officer(team):
    ids, c = team
    tid = _submit(c)
    _to_await_verify(ids, c, tid)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['No recurrence in 30 days'], 'due_date': FUTURE})
    r = qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Only QO in this facility.', 'criteria_results': {'0': True}})
    assert r.status_code == 200, r.text
    events = [a['event'] for a in qo.get(f'/api/incidents/{tid}').json()['activity']]
    assert 'Separation of duties not enforced' in events


def test_overdue_action_and_plan_logged_once_and_escalated(team):
    ids, c = team
    tid = _submit(c)
    _to_pending_approval(ids, c, tid)
    _approve(c, tid)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{tid}/verification-plan', json={'criteria': ['Recheck in 2 weeks'], 'due_date': FUTURE})
    from app.db import db
    con = db()
    con.execute("UPDATE actions SET due_date=? WHERE ticket_id=?", (PAST, tid))
    con.execute("UPDATE verification_plans SET due_date=? WHERE ticket_id=?", (PAST, tid))
    con.commit(); con.close()
    # dashboard triggers scan_overdue
    d = c['department_manager'].get('/api/dashboard').json()
    assert d['overdue_actions'] == 2 and d['overdue_verification_plans'] == 1
    events = [a['event'] for a in qo.get(f'/api/incidents/{tid}').json()['activity']]
    assert events.count('Action overdue') == 2
    assert events.count('Verification plan overdue') == 1
    assert events.count('Action escalated — severely overdue') == 2  # already 1 day+ past the 7-day cutoff too
    # calling again does not duplicate the events (idempotent)
    c['department_manager'].get('/api/dashboard')
    events2 = [a['event'] for a in qo.get(f'/api/incidents/{tid}').json()['activity']]
    assert events2.count('Action overdue') == 2 and events2.count('Verification plan overdue') == 1


def test_historical_recommendations_exclude_pending_approval_and_earlier_cycles(team):
    ids, c = team
    # Case left sitting in Pending Manager Approval — must never be offered as a similar/approved case
    # to a *different*, unrelated incident (unlike the ticket's own detail view, a third party's
    # retrieval has no "exclude current ticket" reason to leave it out, so this isolates the filter).
    tid_pending = _submit(c, title='Indicator release step missing A', description=INCIDENT['description'])
    _to_pending_approval(ids, c, tid_pending)
    from app.db import db
    con = db()
    assert con.execute('SELECT status FROM tickets WHERE id=?', (tid_pending,)).fetchone()[0] == 'Pending Manager Approval'
    con.close()

    # Case fully closed — IS a valid historical case.
    tid_closed = _submit(c, title='Indicator release step missing B', description=INCIDENT['description'])
    _to_await_verify(ids, c, tid_closed)
    c['quality_officer'].post(f'/api/incidents/{tid_closed}/verification', json={'outcome': 'Effective', 'note': 'No recurrence after the fix.'})
    c['department_manager'].post(f'/api/incidents/{tid_closed}/closure-decision', json={'decision': 'accept', 'note': 'Accepted'})

    # A brand-new, unrelated third incident of the same category/text retrieves historical matches.
    tid_new = _submit(c, title='Indicator release step missing C', description=INCIDENT['description'])
    d = c['quality_officer'].get(f'/api/incidents/{tid_new}').json()
    sources = {s['id'] for s in d['similar_cases']}
    assert tid_pending not in sources  # excluded: plan not yet approved
    assert tid_closed in sources       # closed, approved case is offered


def test_historical_recommendations_use_only_the_approved_cycle_of_a_reopened_case(team):
    ids, c = team
    tid = _submit(c, title='Indicator release step missing D', description=INCIDENT['description'])
    _to_await_verify(ids, c, tid)
    qo = c['quality_officer']
    d = qo.get(f'/api/incidents/{tid}').json()
    first_cycle_action = d['actions'][0]['description']
    # First cycle is ruled ineffective and reopened; the ticket is investigated and approved again.
    qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Ineffective', 'note': 'Recurred the following week.'})
    qo.post(f'/api/incidents/{tid}/start-investigation', json={})
    qo.put(f'/api/incidents/{tid}/investigation', json={
        'root_cause': 'The first fix did not address the actual root cause.', 'category': 'sterilisation',
        'findings': 'Deeper audit found a second contributing factor.'})
    qo.post(f'/api/incidents/{tid}/actions', json={'kind': 'corrective', 'description': 'Second-cycle corrective action', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE})
    qo.post(f'/api/incidents/{tid}/actions', json={'kind': 'preventive', 'description': 'Second-cycle preventive action', 'owner_id': ids['hospital_staff'], 'due_date': FUTURE})
    qo.put(f'/api/incidents/{tid}/investigation', json={'findings': 'Deeper audit found a second contributing factor.'})
    qo.post(f'/api/incidents/{tid}/submit-for-quality-review', json={})
    qo.post(f'/api/incidents/{tid}/review-investigation', json={'decision': 'accept', 'note': 'Reviewed.'})
    qo.post(f'/api/incidents/{tid}/submit-for-approval', json={})
    c['department_manager'].post(f'/api/incidents/{tid}/manager-decision', json={'decision': 'approve', 'note': 'Second plan is adequate.'})
    _complete_actions(c, tid)
    qo.post(f'/api/incidents/{tid}/verification', json={'outcome': 'Effective', 'note': 'Stable this time.'})
    c['department_manager'].post(f'/api/incidents/{tid}/closure-decision', json={'decision': 'accept', 'note': 'Accepted'})

    tid_new = _submit(c, title='Indicator release step missing E', description=INCIDENT['description'])
    d2 = qo.get(f'/api/incidents/{tid_new}').json()
    matched = next((s for s in d2['similar_cases'] if s['id'] == tid), None)
    assert matched is not None
    assert first_cycle_action not in matched['corrective']  # superseded, ineffective first-cycle action excluded
    assert 'Second-cycle corrective action' in matched['corrective']
