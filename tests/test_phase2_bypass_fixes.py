"""Phase 2 regression tests: authorization / workflow bypasses.

1. resolve_incident must not skip Quality Review, Manager Approval, action implementation or verification.
2. submit_for_approval must require an accepted investigation.
3. A department manager with no assigned department and no facility_access must not get facility-wide access.

These tests drive the workflow layer directly against a real (temporary) SQLite database, so they need only the
`env` fixture from conftest.py.
"""
import json
import uuid
from datetime import date, timedelta

import pytest

from tests.conftest import INCIDENT

FUTURE = (date.today() + timedelta(days=14)).isoformat()
DEPT = INCIDENT['department']          # 'Central Sterile Services'
OTHER_DEPT = 'Emergency'


# ------------------------------------------------------------------ helpers
def _user(con, role, dept='', depts=None, facility=False):
    uid = 'USR-' + uuid.uuid4().hex[:10].upper()
    depts = depts or []
    con.execute('''INSERT INTO users (id,name,email,password_hash,role,department,assigned_departments,facility_access,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)''',
                (uid, f'{role} {uid[-4:]}', f'{uid.lower()}@example.test', 'x', role, dept, json.dumps(depts), int(facility),
                 '2026-01-01T00:00:00+00:00'))
    con.commit()
    return {'id': uid, 'name': f'{role} {uid[-4:]}', 'role': role, 'department': dept,
            'assigned_departments': depts, 'facility_access': facility}


@pytest.fixture()
def world(env):
    from app.db import db
    con = db()
    w = {'con': con,
         'staff': _user(con, 'hospital_staff', dept=DEPT),
         'qo': _user(con, 'quality_officer'),
         'adm': _user(con, 'admin'),
         'mgr': _user(con, 'department_manager', facility=True)}
    yield w
    con.close()


def _row(w, tid):
    return w['con'].execute('SELECT * FROM tickets WHERE id=?', (tid,)).fetchone()


def _new_incident(w):
    from app import workflow as W
    return W.create_incident(w['con'], w['staff'], dict(INCIDENT))['id']


def _investigate(w, tid):
    from app import workflow as W
    W.start_investigation(w['con'], w['qo'], tid)
    W.save_investigation(w['con'], w['qo'], tid, {
        'root_cause': 'Packs were released before the indicator check was completed.', 'category': 'sterilisation',
        'findings': 'Load log lacks signed release step.',
        'investigation_conclusion': 'Release step control missing; actions needed.'})


def _add_actions(w, tid):
    from app import workflow as W
    ids = []
    for kind in ('corrective', 'preventive'):
        ids.append(W.add_action(w['con'], w['qo'], tid, {'kind': kind, 'description': f'{kind} step for the load',
                                                         'owner_id': w['staff']['id'], 'due_date': FUTURE})['id'])
    return ids


def _quality_review_accept(w, tid):
    from app import workflow as W
    W.submit_for_quality_review(w['con'], w['qo'], tid)
    W.review_investigation(w['con'], w['qo'], tid, 'accept', 'Reviewed and accepted.')


def _walk_to_pending_closure(w, tid):
    from app import workflow as W
    con = w['con']
    _investigate(w, tid)
    _quality_review_accept(w, tid)
    aids = _add_actions(w, tid)
    W.submit_for_approval(con, w['qo'], tid)
    W.manager_decision(con, w['mgr'], tid, 'approve', 'Plan is adequate.')
    for aid in aids:
        W.update_action(con, w['staff'], tid, aid, 'Completed', 'Done and checked')
    W.record_verification(con, w['qo'], tid, 'Effective', 'No indicator failures in 30 days of loads.')
    assert _row(w, tid)['status'] == 'Pending Closure Acceptance'


NOTE = 'Immediate fix verified and accepted by the team.'


def _assert_resolve_blocked(w, tid, expected_status):
    from app import workflow as W
    for who in ('qo', 'mgr', 'adm'):
        with pytest.raises(W.WorkflowError) as ei:
            W.resolve_incident(w['con'], w[who], tid, NOTE)
        assert ei.value.status == 409, (who, expected_status)
        assert 'cannot be marked resolved' in ei.value.message or 'not available' in ei.value.message
    row = _row(w, tid)
    assert row['status'] == expected_status
    assert not row['resolved_by'] and not row['resolution_note']


# ------------------------------------------------------------------ 1. resolve_incident bypass
def test_resolve_blocked_at_every_stage_before_verification(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    _assert_resolve_blocked(world, tid, 'Submitted')

    W.start_investigation(con, world['qo'], tid)
    _assert_resolve_blocked(world, tid, 'Under Investigation')

    W.save_investigation(con, world['qo'], tid, {
        'root_cause': 'Packs were released before the indicator check was completed.', 'category': 'sterilisation',
        'findings': 'Load log lacks signed release step.', 'investigation_conclusion': 'Release step control missing.'})
    W.submit_for_quality_review(con, world['qo'], tid)
    _assert_resolve_blocked(world, tid, 'Pending Quality Review')

    W.review_investigation(con, world['qo'], tid, 'accept', 'Reviewed and accepted.')
    _assert_resolve_blocked(world, tid, 'Under Investigation')          # accepted, but no plan yet

    aids = _add_actions(world, tid)
    W.submit_for_approval(con, world['qo'], tid)
    _assert_resolve_blocked(world, tid, 'Pending Manager Approval')

    W.manager_decision(con, world['mgr'], tid, 'approve', 'Plan is adequate.')
    _assert_resolve_blocked(world, tid, 'Approved - Actions In Progress')

    for aid in aids:
        W.update_action(con, world['staff'], tid, aid, 'Completed', 'Done and checked')
    _assert_resolve_blocked(world, tid, 'Awaiting Effectiveness Verification')


def test_resolve_blocked_when_manager_rejected_plan(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    _investigate(world, tid)
    _quality_review_accept(world, tid)
    _add_actions(world, tid)
    W.submit_for_approval(con, world['qo'], tid)
    W.manager_decision(con, world['mgr'], tid, 'reject', 'Preventive action lacks an owner check.')
    _assert_resolve_blocked(world, tid, 'Rejected - Revision Required')


def test_resolve_not_offered_before_pending_closure_but_offered_after(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    for who in ('qo', 'mgr', 'adm'):
        assert 'resolve_incident' not in W.detail(con, world[who], tid)['available_actions']
    _walk_to_pending_closure(world, tid)
    for who in ('qo', 'mgr', 'adm'):
        assert 'resolve_incident' in W.detail(con, world[who], tid)['available_actions']


def test_resolve_allowed_only_after_full_lifecycle_then_reopen_works(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    _walk_to_pending_closure(world, tid)
    assert W.resolve_incident(con, world['mgr'], tid, NOTE) == 'Resolved'
    row = _row(world, tid)
    assert row['resolution_note'] == NOTE and row['resolved_by'] == world['mgr']['name']
    with pytest.raises(W.WorkflowError):                                   # not resolvable twice
        W.resolve_incident(con, world['adm'], tid, NOTE)
    assert W.reopen_incident(con, world['qo'], tid, 'Follow-up check revealed a repeat pack failure.') == 'Reopened - Investigation Required'


def test_resolve_still_validates_note_once_lifecycle_complete(world):
    from app import workflow as W
    tid = _new_incident(world)
    _walk_to_pending_closure(world, tid)
    with pytest.raises(W.WorkflowError) as ei:
        W.resolve_incident(world['con'], world['adm'], tid, 'short')
    assert ei.value.status == 400


@pytest.mark.parametrize('tamper', [
    "UPDATE tickets SET investigation_accepted=0 WHERE id=?",
    "DELETE FROM verifications WHERE ticket_id=?",
    "UPDATE actions SET status='In Progress' WHERE ticket_id=?",
])
def test_resolve_rechecks_lifecycle_evidence_not_just_status(world, tamper):
    """Even if a row is forced into Pending Closure, missing gate evidence still blocks resolution."""
    from app import workflow as W
    tid = _new_incident(world)
    _walk_to_pending_closure(world, tid)
    world['con'].execute(tamper, (tid,))
    world['con'].commit()
    with pytest.raises(W.WorkflowError) as ei:
        W.resolve_incident(world['con'], world['adm'], tid, NOTE)
    assert ei.value.status == 409
    assert _row(world, tid)['status'] == 'Pending Closure Acceptance'


# ------------------------------------------------------------------ 2. submit_for_approval requires accepted investigation
def test_submit_for_approval_requires_accepted_investigation(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    _investigate(world, tid)
    _add_actions(world, tid)
    assert not _row(world, tid)['investigation_accepted']
    assert 'submit_for_approval' not in W.detail(con, world['qo'], tid)['available_actions']
    with pytest.raises(W.WorkflowError) as ei:
        W.submit_for_approval(con, world['qo'], tid)
    assert ei.value.status == 400 and 'accepted' in ei.value.message
    assert _row(world, tid)['status'] == 'Under Investigation'

    # Awaiting Quality Review is still not enough
    W.submit_for_quality_review(con, world['qo'], tid)
    with pytest.raises(W.WorkflowError):
        W.submit_for_approval(con, world['qo'], tid)

    # A returned review does not count either
    W.review_investigation(con, world['qo'], tid, 'return', 'Please specify how many packs were checked.')
    assert not _row(world, tid)['investigation_accepted']

    W.submit_for_quality_review(con, world['qo'], tid)
    W.review_investigation(con, world['qo'], tid, 'accept', 'Reviewed and accepted.')
    assert 'submit_for_approval' in W.detail(con, world['qo'], tid)['available_actions']
    W.submit_for_approval(con, world['qo'], tid)
    assert _row(world, tid)['status'] == 'Pending Manager Approval'


def test_manager_rejection_resubmit_keeps_acceptance_but_reopen_resets_it(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    _investigate(world, tid)
    _quality_review_accept(world, tid)
    _add_actions(world, tid)
    W.submit_for_approval(con, world['qo'], tid)
    W.manager_decision(con, world['mgr'], tid, 'reject', 'Preventive action lacks an owner check.')
    W.submit_for_approval(con, world['qo'], tid)                       # no second review needed after a plan rejection
    assert _row(world, tid)['status'] == 'Pending Manager Approval'

    # After an ineffective cycle the incident is reopened and must be re-accepted before approval
    W.manager_decision(con, world['mgr'], tid, 'approve', 'Plan is adequate.')
    for a in con.execute('SELECT id FROM actions WHERE ticket_id=?', (tid,)).fetchall():
        W.update_action(con, world['staff'], tid, a['id'], 'Completed', 'Done and checked')
    W.record_verification(con, world['qo'], tid, 'Ineffective', 'Problem came back after the actions.')
    W.start_investigation(con, world['qo'], tid)
    assert not _row(world, tid)['investigation_accepted']
    _add_actions(world, tid)
    with pytest.raises(W.WorkflowError) as ei:
        W.submit_for_approval(con, world['qo'], tid)
    assert ei.value.status == 400 and 'accepted' in ei.value.message


# ------------------------------------------------------------------ 3. unassigned manager facility-wide access
def test_unassigned_manager_has_no_facility_wide_access(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    unassigned = _user(con, 'department_manager')
    assert W._has_facility_access(unassigned) is False
    assert W.list_incidents(con, unassigned) == []
    with pytest.raises(W.WorkflowError) as ei:
        W.get_visible_row(con, unassigned, tid)
    assert ei.value.status == 404

    # ...and cannot approve or resolve it either
    _investigate(world, tid)
    _quality_review_accept(world, tid)
    _add_actions(world, tid)
    W.submit_for_approval(con, world['qo'], tid)
    with pytest.raises(W.WorkflowError) as ei:
        W.manager_decision(con, unassigned, tid, 'approve', 'Trying to approve outside my scope.')
    assert ei.value.status in (403, 404)
    assert _row(world, tid)['status'] == 'Pending Manager Approval'


def test_manager_access_is_explicit_department_or_facility(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)                                          # department: Central Sterile Services
    in_dept = _user(con, 'department_manager', dept=DEPT)
    in_list = _user(con, 'department_manager', depts=[DEPT, OTHER_DEPT])
    other = _user(con, 'department_manager', dept=OTHER_DEPT)
    facility = _user(con, 'department_manager', facility=True)

    assert W._has_facility_access(facility) is True
    assert W._has_facility_access(in_dept) is False and W._has_facility_access(in_list) is False
    for u in (in_dept, in_list, facility):
        assert [r['id'] for r in W.list_incidents(con, u)] == [tid]
    assert W.list_incidents(con, other) == []
    with pytest.raises(W.WorkflowError) as ei:
        W.get_visible_row(con, other, tid)
    assert ei.value.status == 404


def test_unassigned_manager_still_sees_explicitly_shared_incident(world):
    from app import workflow as W
    con = world['con']
    tid = _new_incident(world)
    unassigned = _user(con, 'department_manager')
    W.share_incident(con, world['qo'], tid, target_user_id=unassigned['id'], note='Please review this one.')
    assert [r['id'] for r in W.list_incidents(con, unassigned)] == [tid]
