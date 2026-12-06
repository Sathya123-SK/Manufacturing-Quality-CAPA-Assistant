"""CAPA lifecycle: incident intake -> investigation -> approval -> actions -> verification -> closure.

All business rules and state checks live here (not in the UI). Every function takes an open
sqlite connection and the authenticated user, enforces role + state, writes an activity record,
and raises WorkflowError(message, http_status) on violations.
"""
import json
import uuid
from datetime import date, datetime, timedelta

from . import config as C
from . import finance, ml
from .db import log_activity, now
from .validation import (ValidationError, check_privacy, clean_text, clinical_scope_warning, valid_category,
                         valid_date)

EDITABLE = (C.S_INVESTIGATING, C.S_REJECTED)
ACTION_STATUSES = ('Assigned', 'In Progress', 'Completed')
ACTION_KINDS = ('corrective', 'preventive')


class WorkflowError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


def _need(user, *roles):
    if user['role'] not in roles:
        raise WorkflowError('You do not have permission to perform this action.', 403)


def _state(row, *allowed, hint=''):
    if row['status'] not in allowed:
        raise WorkflowError(f'This action is not available while the incident is "{row["status"]}".' + (' ' + hint if hint else ''), 409)


def _val(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (ValidationError, finance.FinanceInputError) as exc:
        raise WorkflowError(str(exc), 400)


# ------------------------------------------------------------------ access helpers
def get_row(con, tid):
    row = con.execute('SELECT * FROM tickets WHERE id=?', (tid,)).fetchone()
    if not row:
        raise WorkflowError('Incident not found.', 404)
    return row


SCOPE_SQL = '(created_by=? OR id IN (SELECT ticket_id FROM actions WHERE owner_id=?))'


def can_view(con, user, row) -> bool:
    """Full-visibility roles see everything; others see incidents they reported or own an action in."""
    if user['role'] in C.FULL_VISIBILITY_ROLES or row['created_by'] == user['id']:
        return True
    return con.execute('SELECT 1 FROM actions WHERE ticket_id=? AND owner_id=?', (row['id'], user['id'])).fetchone() is not None


def get_visible_row(con, user, tid):
    row = get_row(con, tid)
    if not can_view(con, user, row):
        raise WorkflowError('Incident not found.', 404)  # do not reveal existence
    return row


def estimate_from_row(row) -> dict:
    return finance.estimate(row['quantity_affected'], row['rework_cost_per_unit'],
                            row['downtime_hours'], row['downtime_cost_per_hour'])


def _loads(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def category_label(key):
    return C.CATEGORIES.get(key, key)


def summary(row) -> dict:
    est = estimate_from_row(row)
    return {
        'id': row['id'], 'title': row['title'] or row['product'] or 'Untitled', 'created_at': row['created_at'],
        'updated_at': row['updated_at'], 'reporter': row['reporter'], 'department': row['department'] or '',
        'location': row['location'] or '', 'occurred_on': row['occurred_on'] or '',
        'category': row['category'], 'category_label': category_label(row['category']),
        'category_confirmed': bool(row['category_confirmed']), 'low_confidence': bool(row['low_confidence']),
        'confidence': row['confidence'], 'severity': row['severity'], 'status': row['status'],
        'reopen_count': row['reopen_count'] or 0, 'estimated_total': est['total'] if est['provided'] else None,
        'legacy': bool(row['legacy_defect']), 'has_image': bool(row['image_path']),
    }


def _case_corpus(con, exclude=None):
    """Investigated incidents of this facility become retrievable history."""
    rows = con.execute("SELECT * FROM tickets WHERE root_cause IS NOT NULL AND TRIM(root_cause)!='' AND status IN (?,?,?,?,?) AND id!=?",
                       (C.S_APPROVED, C.S_AWAIT_VERIFY, C.S_PENDING_CLOSURE, C.S_CLOSED, C.S_PENDING_APPROVAL, exclude or '')).fetchall()
    cases = []
    for r in rows:
        acts = con.execute('SELECT kind, description FROM actions WHERE ticket_id=? ORDER BY created_at', (r['id'],)).fetchall()
        cases.append({'id': r['id'], 'source': 'Facility record', 'category': r['category'],
                      'title': r['title'] or '', 'description': r['description'] or '',
                      'root_cause': r['root_cause'], 'severity': r['severity'],
                      'corrective': '; '.join(a['description'] for a in acts if a['kind'] == 'corrective'),
                      'preventive': '; '.join(a['description'] for a in acts if a['kind'] == 'preventive')})
    return cases


# ------------------------------------------------------------------ intake
def create_incident(con, user, data: dict, image_name: str = '') -> dict:
    _need(user, *C.REPORTER_ROLES)
    title = _val(clean_text, data.get('title'), 'Title', 5, 120)
    description = _val(clean_text, data.get('description'), 'Description', 20, 3000)
    location = _val(clean_text, data.get('location'), 'Location', 0, 120, required=False)
    department = str(data.get('department') or '').strip()
    if department not in C.DEPARTMENTS:
        raise WorkflowError('Select a valid department.', 400)
    occurred_on = _val(valid_date, data.get('occurred_on'), 'Date of occurrence')
    _val(check_privacy, title, description, location)
    est = _val(finance.estimate, data.get('quantity_affected'), data.get('rework_cost_per_unit'),
               data.get('downtime_hours'), data.get('downtime_cost_per_hour'))
    inp = est['inputs']

    analysis = ml.analyse(f'{title}. {description}', inp['quantity_affected'], extra_cases=_case_corpus(con))
    cls, sev = analysis['classification'], analysis['severity']
    tid = 'HQ-' + uuid.uuid4().hex[:7].upper()
    ts = now()
    con.execute('''INSERT INTO tickets (id,created_at,updated_at,reporter,product,description,title,department,location,occurred_on,
        defect,category,category_confirmed,confidence,low_confidence,classification_json,severity,severity_reasons,image_path,
        similar_cases,recommendations,status,estimated_cost,created_by,source_type,quantity_affected,rework_cost_per_unit,
        downtime_hours,downtime_cost_per_hour,estimated_rework_cost,estimated_downtime_cost,financial_estimate_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (tid, ts, ts, user['name'], title, description, title, department, location, occurred_on,
         cls['category'], cls['category'], cls['confidence'], int(cls['low_confidence']), json.dumps(cls),
         sev['level'], json.dumps(sev), image_name,
         json.dumps(analysis['similar_cases']), json.dumps(analysis['recommendations']), C.S_SUBMITTED,
         est['total'], user['id'], 'staff_report' if user['role'] != 'safety_auditor' else 'audit_finding',
         inp['quantity_affected'], inp['rework_cost_per_unit'], inp['downtime_hours'], inp['downtime_cost_per_hour'],
         est['rework_cost'], est['downtime_cost'], json.dumps(est)))
    log_activity(con, tid, user, 'Incident submitted',
                 f'Predicted category: {cls["label"]} ({cls["confidence"]:.0%}{", low confidence" if cls["low_confidence"] else ""}); '
                 f'severity {sev["level"]}.')
    con.commit()
    result = {'id': tid, 'status': C.S_SUBMITTED, 'classification': cls, 'severity': sev,
              'similar_cases': analysis['similar_cases'], 'recommendations': analysis['recommendations'],
              'financial_estimate': est}
    warn = clinical_scope_warning(title + ' ' + description)
    if warn:
        result['scope_warning'] = warn
    return result


def provide_info(con, user, tid, note):
    row = get_visible_row(con, user, tid)
    if row['created_by'] != user['id']:
        raise WorkflowError('Only the reporter can provide additional information.', 403)
    _state(row, C.S_MORE_INFO)
    note = _val(clean_text, note, 'Additional information', 5, 2000)
    _val(check_privacy, note)
    desc = f"{row['description']}\n\n[Additional information from reporter, {date.today().isoformat()}]: {note}"
    con.execute('UPDATE tickets SET description=?, status=?, updated_at=? WHERE id=?', (desc, C.S_SUBMITTED, now(), tid))
    log_activity(con, tid, user, 'Additional information provided', note)
    con.commit()


# ------------------------------------------------------------------ investigation
def request_info(con, user, tid, note):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, C.S_SUBMITTED, C.S_INVESTIGATING)
    note = _val(clean_text, note, 'Request', 5, 1000)
    con.execute('UPDATE tickets SET status=?, info_request=?, updated_at=? WHERE id=?', (C.S_MORE_INFO, note, now(), tid))
    log_activity(con, tid, user, 'More information requested', note)
    con.commit()


def start_investigation(con, user, tid):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, C.S_SUBMITTED, C.S_REOPENED)
    con.execute('UPDATE tickets SET status=?, investigator_id=?, investigator_name=?, updated_at=? WHERE id=?',
                (C.S_INVESTIGATING, user['id'], user['name'], now(), tid))
    log_activity(con, tid, user, 'Investigation started', f'Investigator: {user["name"]}')
    con.commit()


def save_investigation(con, user, tid, data: dict):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, *EDITABLE)
    root_cause = _val(clean_text, data.get('root_cause', row['root_cause']), 'Root cause', 0, 2000, required=False)
    findings = _val(clean_text, data.get('findings', row['findings']), 'Findings', 0, 3000, required=False)
    containment = _val(clean_text, data.get('containment', row['containment']), 'Containment', 0, 2000, required=False)
    _val(check_privacy, root_cause, findings, containment)
    category = row['category']
    confirmed = row['category_confirmed']
    changes = []
    if data.get('category'):
        category = _val(valid_category, data['category'])
        confirmed = 1
        if category != row['category']:
            changes.append(f'category {category_label(row["category"])} -> {category_label(category)}')
        elif not row['category_confirmed']:
            changes.append('category confirmed')
    fin_keys = ('quantity_affected', 'rework_cost_per_unit', 'downtime_hours', 'downtime_cost_per_hour')
    fin_in = {k: (data[k] if k in data else row[k]) for k in fin_keys}
    est = _val(finance.estimate, **fin_in)
    old = estimate_from_row(row)
    if est['total'] != old['total'] or est['inputs'] != old['inputs']:
        changes.append(f'financial estimate ₹{old["total"]:,.2f} -> ₹{est["total"]:,.2f}')
    # severity: recompute from the (possibly new) category, honour a justified override
    auto = ml.assess_severity(f"{row['title']}. {row['description']}", category, est['inputs']['quantity_affected'])
    severity, overridden = row['severity'], row['severity_overridden']
    requested = data.get('severity')
    if requested and requested != auto['level']:
        if requested not in C.SEVERITIES:
            raise WorkflowError('Unknown severity.', 400)
        just = _val(clean_text, data.get('severity_justification'), 'Severity justification', 10, 500)
        severity, overridden = requested, 1
        changes.append(f'severity overridden to {requested} (rule result {auto["level"]}): {just}')
    elif not overridden or requested == auto['level']:
        severity, overridden = auto['level'], 0
    if severity != row['severity'] and not any(c.startswith('severity') for c in changes):
        changes.append(f'severity {row["severity"]} -> {severity}')
    con.execute('''UPDATE tickets SET root_cause=?, findings=?, containment=?, category=?, category_confirmed=?, severity=?,
        severity_overridden=?, severity_reasons=?, quantity_affected=?, rework_cost_per_unit=?, downtime_hours=?,
        downtime_cost_per_hour=?, estimated_rework_cost=?, estimated_downtime_cost=?, estimated_cost=?,
        financial_estimate_json=?, updated_at=? WHERE id=?''',
        (root_cause, findings, containment, category, confirmed, severity, overridden, json.dumps(auto),
         est['inputs']['quantity_affected'], est['inputs']['rework_cost_per_unit'], est['inputs']['downtime_hours'],
         est['inputs']['downtime_cost_per_hour'], est['rework_cost'], est['downtime_cost'], est['total'],
         json.dumps(est), now(), tid))
    log_activity(con, tid, user, 'Investigation updated', '; '.join(changes) if changes else 'Investigation notes saved.')
    con.commit()


def add_action(con, user, tid, data: dict):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, *EDITABLE)
    kind = data.get('kind')
    if kind not in ACTION_KINDS:
        raise WorkflowError('Action type must be corrective or preventive.', 400)
    desc = _val(clean_text, data.get('description'), 'Action description', 5, 500)
    _val(check_privacy, desc)
    owner = con.execute('SELECT id,name,role FROM users WHERE id=? AND active=1', (data.get('owner_id'),)).fetchone()
    if not owner or owner['role'] == 'admin':
        raise WorkflowError('Select an active user as the action owner.', 400)
    due = _val(valid_date, data.get('due_date'), 'Due date', allow_future=True)
    if date.fromisoformat(due) < date.today():
        raise WorkflowError('Due date cannot be in the past.', 400)
    if date.fromisoformat(due) > date.today() + timedelta(days=730):
        raise WorkflowError('Due date is more than two years away.', 400)
    aid = 'ACT-' + uuid.uuid4().hex[:8].upper()
    con.execute('INSERT INTO actions (id,ticket_id,kind,description,owner_id,owner_name,due_date,status,cycle,created_at,created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (aid, tid, kind, desc, owner['id'], owner['name'], due, 'Assigned', row['reopen_count'] or 0, now(), user['id']))
    con.execute('UPDATE tickets SET updated_at=? WHERE id=?', (now(), tid))
    log_activity(con, tid, user, f'{kind.title()} action assigned', f'{desc} — owner {owner["name"]}, due {due}')
    con.commit()
    return {'id': aid}


def delete_action(con, user, tid, aid):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, *EDITABLE)
    act = con.execute('SELECT * FROM actions WHERE id=? AND ticket_id=?', (aid, tid)).fetchone()
    if not act:
        raise WorkflowError('Action not found.', 404)
    if act['cycle'] != (row['reopen_count'] or 0):
        raise WorkflowError('Actions from an earlier investigation cycle are part of the record and cannot be removed.', 409)
    con.execute('DELETE FROM actions WHERE id=?', (aid,))
    log_activity(con, tid, user, 'Action removed', act['description'])
    con.commit()


def _current_actions(con, row):
    return con.execute('SELECT * FROM actions WHERE ticket_id=? AND cycle=?', (row['id'], row['reopen_count'] or 0)).fetchall()


def submit_for_approval(con, user, tid):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, *EDITABLE)
    problems = []
    if len((row['root_cause'] or '').strip()) < 10:
        problems.append('record the root cause (at least 10 characters)')
    if not row['category_confirmed']:
        problems.append('confirm the incident category')
    acts = _current_actions(con, row)
    if not any(a['kind'] == 'corrective' for a in acts):
        problems.append('assign at least one corrective action')
    if not any(a['kind'] == 'preventive' for a in acts):
        problems.append('assign at least one preventive action')
    if problems:
        raise WorkflowError('Before submitting for approval: ' + '; '.join(problems) + '.', 400)
    est = estimate_from_row(row)
    con.execute('UPDATE tickets SET status=?, updated_at=? WHERE id=?', (C.S_PENDING_APPROVAL, now(), tid))
    log_activity(con, tid, user, 'Submitted for manager approval',
                 f'{len(acts)} actions; estimated impact ₹{est["total"]:,.2f}' if est['provided'] else f'{len(acts)} actions; no financial estimate entered')
    con.commit()


# ------------------------------------------------------------------ approval
def manager_decision(con, user, tid, decision, note):
    _need(user, 'department_manager')
    row = get_row(con, tid)
    _state(row, C.S_PENDING_APPROVAL)
    if decision not in ('approve', 'reject'):
        raise WorkflowError('Decision must be approve or reject.', 400)
    note = _val(clean_text, note, 'Decision note', 10 if decision == 'reject' else 0, 1000, required=(decision == 'reject'))
    status = C.S_APPROVED if decision == 'approve' else C.S_REJECTED
    con.execute('UPDATE tickets SET status=?, manager_note=?, updated_at=? WHERE id=?', (status, note, now(), tid))
    log_activity(con, tid, user, 'Manager approved plan' if decision == 'approve' else 'Manager rejected plan', note)
    con.commit()
    return status


# ------------------------------------------------------------------ implementation tracking
def update_action(con, user, tid, aid, status, note=''):
    row = get_visible_row(con, user, tid)
    act = con.execute('SELECT * FROM actions WHERE id=? AND ticket_id=?', (aid, tid)).fetchone()
    if not act:
        raise WorkflowError('Action not found.', 404)
    if not (user['role'] == 'quality_officer' or act['owner_id'] == user['id']):
        raise WorkflowError('Only the action owner or a Quality Officer can update this action.', 403)
    _state(row, C.S_APPROVED, hint='Actions are tracked after manager approval.')
    if act['cycle'] != (row['reopen_count'] or 0):
        raise WorkflowError('This action belongs to an earlier investigation cycle.', 409)
    if status not in ACTION_STATUSES:
        raise WorkflowError('Invalid action status.', 400)
    if act['status'] == 'Completed':
        raise WorkflowError('A completed action cannot be changed.', 409)
    if status == act['status']:
        raise WorkflowError(f'The action is already "{status}".', 409)
    if status == 'Assigned':
        raise WorkflowError('An action cannot be moved back to Assigned.', 409)
    note = _val(clean_text, note, 'Completion note', 5 if status == 'Completed' else 0, 1000, required=(status == 'Completed'))
    _val(check_privacy, note)
    con.execute('UPDATE actions SET status=?, completion_note=COALESCE(NULLIF(?, \'\'), completion_note), completed_at=? WHERE id=?',
                (status, note, now() if status == 'Completed' else None, aid))
    log_activity(con, tid, user, f'Action {status.lower()}', f'{act["description"]}' + (f' — {note}' if note else ''))
    remaining = con.execute("SELECT COUNT(*) FROM actions WHERE ticket_id=? AND cycle=? AND status!='Completed'",
                            (tid, row['reopen_count'] or 0)).fetchone()[0]
    new_status = row['status']
    if remaining == 0:
        new_status = C.S_AWAIT_VERIFY
        con.execute('UPDATE tickets SET status=? WHERE id=?', (new_status, tid))
        log_activity(con, tid, None, 'All actions completed', 'Incident is awaiting effectiveness verification.')
    con.execute('UPDATE tickets SET updated_at=? WHERE id=?', (now(), tid))
    con.commit()
    return new_status


# ------------------------------------------------------------------ verification & closure
def record_verification(con, user, tid, outcome, note, evidence=''):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, C.S_AWAIT_VERIFY)
    if outcome not in ('Effective', 'Ineffective'):
        raise WorkflowError('Outcome must be Effective or Ineffective.', 400)
    note = _val(clean_text, note, 'Verification note', 10, 2000)
    evidence = _val(clean_text, evidence, 'Evidence reference', 0, 1000, required=False)
    _val(check_privacy, note, evidence)
    vid = 'VER-' + uuid.uuid4().hex[:8].upper()
    cycle = row['reopen_count'] or 0
    if outcome == 'Effective':
        con.execute('INSERT INTO verifications (id,ticket_id,cycle,outcome,note,evidence,verifier_id,verifier_name,created_at) VALUES (?,?,?,?,?,?,?,?,?)',
                    (vid, tid, cycle, outcome, note, evidence, user['id'], user['name'], now()))
        con.execute('UPDATE tickets SET status=?, updated_at=? WHERE id=?', (C.S_PENDING_CLOSURE, now(), tid))
        log_activity(con, tid, user, 'Verified effective', note)
        status = C.S_PENDING_CLOSURE
    else:
        con.execute('INSERT INTO verifications (id,ticket_id,cycle,outcome,note,evidence,verifier_id,verifier_name,created_at,decision,decided_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    (vid, tid, cycle, outcome, note, evidence, user['id'], user['name'], now(), 'Incident reopened', now()))
        con.execute('UPDATE tickets SET status=?, reopen_count=?, updated_at=? WHERE id=?', (C.S_REOPENED, cycle + 1, now(), tid))
        log_activity(con, tid, user, 'Verified ineffective — incident reopened', note)
        status = C.S_REOPENED
    con.commit()
    return status


def closure_decision(con, user, tid, decision, note):
    _need(user, 'department_manager')
    row = get_row(con, tid)
    _state(row, C.S_PENDING_CLOSURE)
    if decision not in ('accept', 'return'):
        raise WorkflowError('Decision must be accept or return.', 400)
    note = _val(clean_text, note, 'Decision note', 10 if decision == 'return' else 0, 1000, required=(decision == 'return'))
    ver = con.execute('SELECT id FROM verifications WHERE ticket_id=? AND decision IS NULL ORDER BY created_at DESC LIMIT 1', (tid,)).fetchone()
    label = 'Accepted' if decision == 'accept' else 'Returned for further verification'
    if ver:
        con.execute('UPDATE verifications SET decision=?, decided_by=?, decided_at=?, decision_note=? WHERE id=?',
                    (label, user['name'], now(), note, ver['id']))
    if decision == 'accept':
        con.execute('UPDATE tickets SET status=?, closed_at=?, updated_at=? WHERE id=?', (C.S_CLOSED, now(), now(), tid))
        log_activity(con, tid, user, 'Verification accepted — incident closed', note)
        status = C.S_CLOSED
    else:
        con.execute('UPDATE tickets SET status=?, updated_at=? WHERE id=?', (C.S_AWAIT_VERIFY, now(), tid))
        log_activity(con, tid, user, 'Verification returned by manager', note)
        status = C.S_AWAIT_VERIFY
    con.commit()
    return status


# ------------------------------------------------------------------ reads
def available_actions(user, row, actions) -> list:
    st, role, out = row['status'], user['role'], []
    uid = user['id']
    if role == 'hospital_staff' or role == 'safety_auditor' or role == 'quality_officer':
        if row['created_by'] == uid and st == C.S_MORE_INFO:
            out.append('provide_info')
    if role == 'quality_officer':
        if st in (C.S_SUBMITTED, C.S_REOPENED):
            out.append('start_investigation')
        if st in (C.S_SUBMITTED, C.S_INVESTIGATING):
            out.append('request_info')
        if st in EDITABLE:
            out += ['edit_investigation', 'add_action', 'submit_for_approval']
        if st == C.S_AWAIT_VERIFY:
            out.append('record_verification')
    if role == 'department_manager':
        if st == C.S_PENDING_APPROVAL:
            out.append('manager_decision')
        if st == C.S_PENDING_CLOSURE:
            out.append('closure_decision')
    if st == C.S_APPROVED and (role == 'quality_officer' or any(a['owner_id'] == uid for a in actions)):
        out.append('update_action')
    return out


def detail(con, user, tid) -> dict:
    row = get_visible_row(con, user, tid)
    d = summary(row)
    est = estimate_from_row(row)
    actions = [dict(a) for a in con.execute('SELECT * FROM actions WHERE ticket_id=? ORDER BY cycle, created_at', (tid,))]
    cur = row['reopen_count'] or 0
    uid = user['id']
    for a in actions:
        a['current_cycle'] = a['cycle'] == cur
        a['overdue'] = a['status'] != 'Completed' and a['due_date'] < date.today().isoformat()
        a['can_update'] = (row['status'] == C.S_APPROVED and a['current_cycle'] and a['status'] != 'Completed' and
                           (user['role'] == 'quality_officer' or a['owner_id'] == uid))
    cls = _loads(row['classification_json'], {})
    d.update({
        'description': row['description'], 'predicted_category': row['defect'], 'classification': cls,
        'severity_reasons': _loads(row['severity_reasons'], {}), 'severity_overridden': bool(row['severity_overridden']),
        'investigator': row['investigator_name'] or '', 'root_cause': row['root_cause'] or '',
        'findings': row['findings'] or '', 'containment': row['containment'] or '',
        'manager_note': row['manager_note'] or '', 'info_request': row['info_request'] or '',
        'estimate': est, 'actions': actions, 'legacy_defect': row['legacy_defect'] or '',
        'image_url': f'/api/incidents/{tid}/image' if row['image_path'] else '',
        'verifications': [dict(v) for v in con.execute('SELECT * FROM verifications WHERE ticket_id=? ORDER BY created_at', (tid,))],
        'activity': [dict(a) for a in con.execute('SELECT at,actor_name,actor_role,event,detail FROM activity WHERE ticket_id=? ORDER BY id', (tid,))],
        'available_actions': available_actions(user, row, actions),
        'is_owner_view': row['created_by'] == uid,
    })
    if user['role'] in ('quality_officer', 'department_manager', 'admin'):
        text = f"{row['title']}. {row['description']}"
        similar = ml.retrieve_similar(text, _case_corpus(con, exclude=tid), exclude_id=tid)
        d['similar_cases'] = similar
        d['recommendations'] = ml.recommend(row['category'], similar, bool(row['low_confidence']) and not row['category_confirmed'])
    return d


def list_incidents(con, user, status='', severity='', category='', q='', limit=200) -> list:
    sql, args = 'SELECT * FROM tickets WHERE 1=1', []
    if user['role'] not in C.FULL_VISIBILITY_ROLES:
        sql += ' AND ' + SCOPE_SQL
        args += [user['id'], user['id']]
    if status:
        sql += ' AND status=?'
        args.append(status)
    if severity:
        sql += ' AND severity=?'
        args.append(severity)
    if category:
        sql += ' AND category=?'
        args.append(category)
    if q:
        like = '%' + q.replace('%', '').replace('_', '')[:80] + '%'
        sql += ' AND (id LIKE ? OR title LIKE ? OR description LIKE ? OR department LIKE ?)'
        args += [like, like, like, like]
    sql += ' ORDER BY created_at DESC LIMIT ?'
    args.append(max(1, min(int(limit), 500)))
    return [summary(r) for r in con.execute(sql, args)]


def my_actions(con, user) -> list:
    rows = con.execute('''SELECT a.*, t.title, t.status AS incident_status, t.severity, t.reopen_count FROM actions a
        JOIN tickets t ON t.id=a.ticket_id WHERE a.owner_id=? ORDER BY a.due_date''', (user['id'],)).fetchall()
    today = date.today().isoformat()
    return [{'id': r['id'], 'incident_id': r['ticket_id'], 'incident_title': r['title'], 'incident_status': r['incident_status'],
             'severity': r['severity'], 'kind': r['kind'], 'description': r['description'], 'due_date': r['due_date'],
             'status': r['status'], 'overdue': r['status'] != 'Completed' and r['due_date'] < today,
             'actionable': r['incident_status'] == C.S_APPROVED and r['cycle'] == (r['reopen_count'] or 0) and r['status'] != 'Completed'}
            for r in rows]


def dashboard(con, user) -> dict:
    where, args = '', []
    if user['role'] not in C.FULL_VISIBILITY_ROLES:
        where, args = 'WHERE ' + SCOPE_SQL, [user['id'], user['id']]
    rows = con.execute(f'SELECT * FROM tickets {where}', args).fetchall()
    ids = [r['id'] for r in rows]
    by_status = {s: 0 for s in C.STATUSES}
    by_sev = {s: 0 for s in C.SEVERITIES}
    by_cat = {k: 0 for k in C.CATEGORIES}
    total_cost = 0.0
    days, reopened, low_conf_open = [], 0, 0
    for r in rows:
        by_status[r['status']] = by_status.get(r['status'], 0) + 1
        by_sev[r['severity']] = by_sev.get(r['severity'], 0) + 1
        by_cat[r['category']] = by_cat.get(r['category'], 0) + 1
        est = estimate_from_row(r)
        total_cost += est['total']
        if r['reopen_count']:
            reopened += 1
        if r['low_confidence'] and not r['category_confirmed'] and r['status'] != C.S_CLOSED:
            low_conf_open += 1
        if r['status'] == C.S_CLOSED and r['closed_at'] and r['created_at']:
            try:
                days.append((datetime.fromisoformat(r['closed_at']) - datetime.fromisoformat(r['created_at'])).total_seconds() / 86400)
            except ValueError:
                pass
    # 6-month trend (calendar months, UTC)
    today = date.today()
    months = []
    y, m = today.year, today.month
    for _ in range(6):
        months.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    reported = {f'{y}-{m:02d}': 0 for y, m in months}
    closed = {k: 0 for k in reported}
    for r in rows:
        k = (r['created_at'] or '')[:7]
        if k in reported:
            reported[k] += 1
        k2 = (r['closed_at'] or '')[:7]
        if k2 in closed:
            closed[k2] += 1
    if ids:
        marks = ','.join('?' * len(ids))
        acts = con.execute(f'SELECT status, due_date, ticket_id FROM actions WHERE ticket_id IN ({marks})', ids).fetchall()
        vers = con.execute(f'SELECT outcome FROM verifications WHERE ticket_id IN ({marks})', ids).fetchall()
        recent = con.execute(f'SELECT ticket_id, at, actor_name, event FROM activity WHERE ticket_id IN ({marks}) ORDER BY id DESC LIMIT 8', ids).fetchall()
    else:
        acts, vers, recent = [], [], []
    open_acts = [a for a in acts if a['status'] != 'Completed']
    overdue = [a for a in open_acts if a['due_date'] < today.isoformat()]
    effective = sum(1 for v in vers if v['outcome'] == 'Effective')
    open_n = sum(1 for r in rows if r['status'] != C.S_CLOSED)
    return {
        'scope': 'all incidents' if not where else 'your incidents',
        'total': len(rows), 'open': open_n, 'closed': by_status[C.S_CLOSED],
        'pending_approval': by_status[C.S_PENDING_APPROVAL],
        'awaiting_verification': by_status[C.S_AWAIT_VERIFY] + by_status[C.S_PENDING_CLOSURE],
        'high_critical_open': sum(1 for r in rows if r['status'] != C.S_CLOSED and r['severity'] in ('High', 'Critical')),
        'open_actions': len(open_acts), 'overdue_actions': len(overdue),
        'reopened': reopened, 'low_confidence_unconfirmed': low_conf_open,
        'avg_days_to_close': round(sum(days) / len(days), 1) if days else None,
        'verification_effective_rate': round(effective / len(vers), 3) if vers else None,
        'verifications': len(vers),
        'total_estimated_impact': round(total_cost, 2),
        'by_status': by_status, 'by_severity': by_sev,
        'by_category': [{'key': k, 'label': C.CATEGORIES[k], 'count': v} for k, v in by_cat.items()],
        'monthly': [{'month': k, 'reported': reported[k], 'closed': closed[k]} for k in reported],
        'recent_activity': [dict(r) for r in recent],
    }


def audit_log(con, limit=200):
    return [dict(r) for r in con.execute('SELECT ticket_id,at,actor_name,actor_role,event,detail FROM activity ORDER BY id DESC LIMIT ?', (min(int(limit), 1000),))]
