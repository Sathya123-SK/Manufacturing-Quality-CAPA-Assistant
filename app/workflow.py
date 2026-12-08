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
AUDITOR_EDITABLE = (C.S_INVESTIGATING, C.S_CORRECTION_REQUIRED)
ACTION_STATUSES = ('Assigned', 'In Progress', 'Completed')
ACTION_KINDS = ('corrective', 'preventive')
VERIFICATION_PLAN_STATES = (C.S_APPROVED, C.S_AWAIT_VERIFY)
MAX_PLAN_CRITERIA = 10
OVERDUE_ESCALATE_AFTER_DAYS = 7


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


def _user_departments(user) -> list:
    depts = []
    raw = user.get('assigned_departments')
    if isinstance(raw, list):
        depts.extend(raw)
    elif isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                depts.extend(parsed)
        except ValueError:
            pass
    if user.get('department'):
        depts.append(user['department'])
    seen = []
    for d in depts:
        if d in C.DEPARTMENTS and d not in seen:
            seen.append(d)
    return seen


def _has_facility_access(user) -> bool:
    role = user['role']
    if role in C.FULL_VISIBILITY_ROLES:
        return True
    if role == 'department_manager':
        # Facility-wide only when explicitly granted. A manager with no assigned department gets no
        # default facility access (they only see incidents they created, investigate, own actions on, or are shared).
        return bool(user.get('facility_access'))
    if role == 'safety_auditor':
        return bool(user.get('facility_access'))
    return False


def _scope_clause(user) -> tuple:
    if _has_facility_access(user):
        return '1=1', []
    uid = user['id']
    parts = [
        'created_by=?',
        'investigator_id=?',
        'id IN (SELECT ticket_id FROM actions WHERE owner_id=?)',
        'id IN (SELECT ticket_id FROM incident_shares WHERE user_id=?)',
    ]
    args = [uid, uid, uid, uid]
    if user.get('department'):
        parts.append('id IN (SELECT ticket_id FROM incident_shares WHERE department=?)')
        args.append(user['department'])
    if user['role'] in C.DEPARTMENT_SCOPED_ROLES:
        depts = _user_departments(user)
        if depts:
            marks = ','.join('?' * len(depts))
            parts.append(f'department IN ({marks})')
            args.extend(depts)
    return '(' + ' OR '.join(parts) + ')', args


def can_view(con, user, row) -> bool:
    """Role, department, facility, assignment and share aware visibility check."""
    if _has_facility_access(user) or row['created_by'] == user['id'] or row['investigator_id'] == user['id']:
        return True
    if user['role'] in C.DEPARTMENT_SCOPED_ROLES and row['department'] in _user_departments(user):
        return True
    if con.execute('SELECT 1 FROM actions WHERE ticket_id=? AND owner_id=?', (row['id'], user['id'])).fetchone():
        return True
    if user.get('department'):
        if con.execute('SELECT 1 FROM incident_shares WHERE ticket_id=? AND (user_id=? OR department=?)',
                       (row['id'], user['id'], user['department'])).fetchone():
            return True
    elif con.execute('SELECT 1 FROM incident_shares WHERE ticket_id=? AND user_id=?', (row['id'], user['id'])).fetchone():
        return True
    return False


def _can_investigate(user, row) -> bool:
    if user['role'] == 'quality_officer':
        return True
    if user['role'] == 'safety_auditor':
        return (row['investigator_id'] == user['id'] or row['created_by'] == user['id'] or
                bool(user.get('facility_access')) or row['department'] in _user_departments(user))
    return False


def can_edit_incident(user, row) -> bool:
    st = row['status']
    if st in (C.S_CLOSED, C.S_CANCELLED, C.S_RESOLVED):
        return False
    role = user['role']
    if role in ('admin', 'quality_officer'):
        return True
    if role == 'safety_auditor':
        return _can_investigate(user, row) and st in (C.S_SUBMITTED, C.S_MORE_INFO, C.S_INVESTIGATING, C.S_CORRECTION_REQUIRED, C.S_REOPENED)
    if role == 'hospital_staff':
        return row['created_by'] == user['id'] and st in (C.S_SUBMITTED, C.S_MORE_INFO)
    return False


def can_cancel_incident(user, row) -> bool:
    st = row['status']
    if st in (C.S_CLOSED, C.S_CANCELLED):
        return False
    if user['role'] in ('admin', 'quality_officer'):
        return True
    if user['role'] == 'department_manager':
        return _has_facility_access(user) or row['department'] in _user_departments(user)
    if user['role'] in ('hospital_staff', 'safety_auditor'):
        return row['created_by'] == user['id'] and st in (C.S_SUBMITTED, C.S_MORE_INFO)
    return False


def get_visible_row(con, user, tid):
    row = get_row(con, tid)
    if not can_view(con, user, row):
        raise WorkflowError('Incident not found.', 404)  # do not reveal existence
    return row


def estimate_from_row(row) -> dict:
    """Single source of truth for an incident's estimate (detail, manager review, list and dashboard all use this).

    New incidents are recomputed from the four persisted inputs. Historical records migrated from the earlier app may only
    carry a stored total without a breakdown; that total is kept and flagged `legacy_total_only` instead of being dropped."""
    est = finance.estimate(row['quantity_affected'], row['rework_cost_per_unit'],
                           row['downtime_hours'], row['downtime_cost_per_hour'])
    stored = row['estimated_cost'] or 0
    est['legacy_total_only'] = False
    if not est['provided'] and stored > 0:
        est.update(total=float(stored), provided=True, legacy_total_only=True, rework_cost=None, downtime_cost=None)
    return est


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
    """Investigated incidents of this facility become retrievable history.

    Historical filtering (Phase 3): only incidents whose CAPA plan actually reached manager
    approval are used, never a plan still awaiting that decision or one that was rejected. 'Pending
    Manager Approval' is excluded (the plan hasn't been approved yet, so it is not yet a validated
    example). Only the CURRENT cycle's actions are pulled for each case: for an incident that was
    reopened after an ineffective verification and later closed, this is the cycle whose own
    verification was Effective, not an earlier, superseded cycle."""
    rows = con.execute("SELECT * FROM tickets WHERE root_cause IS NOT NULL AND TRIM(root_cause)!='' AND status IN (?,?,?,?) AND id!=?",
                       (C.S_APPROVED, C.S_AWAIT_VERIFY, C.S_PENDING_CLOSURE, C.S_CLOSED, exclude or '')).fetchall()
    cases = []
    for r in rows:
        acts = con.execute('SELECT kind, description FROM actions WHERE ticket_id=? AND cycle=? ORDER BY created_at',
                           (r['id'], r['reopen_count'] or 0)).fetchall()
        cases.append({'id': r['id'], 'source': 'Facility record', 'category': r['category'],
                      'title': r['title'] or '', 'description': r['description'] or '',
                      'root_cause': r['root_cause'], 'severity': r['severity'],
                      'corrective': '; '.join(a['description'] for a in acts if a['kind'] == 'corrective'),
                      'preventive': '; '.join(a['description'] for a in acts if a['kind'] == 'preventive')})
    return cases


# ------------------------------------------------------------------ intake & preview
def preview_analysis(con, data: dict) -> dict:
    title = _val(clean_text, data.get('title'), 'Title', 5, 120)
    description = _val(clean_text, data.get('description'), 'Description', 20, 3000)
    location = _val(clean_text, data.get('location'), 'Location', 0, 120, required=False)
    _val(check_privacy, title, description, location)
    est = _val(finance.estimate, data.get('quantity_affected'), data.get('rework_cost_per_unit'),
               data.get('downtime_hours'), data.get('downtime_cost_per_hour'))
    analysis = ml.analyse(f'{title}. {description}', est['inputs']['quantity_affected'], extra_cases=_case_corpus(con))
    if data.get('category'):
        cat = _val(valid_category, data['category'])
        analysis['selected_category'] = cat
        analysis['severity'] = ml.assess_severity(f'{title}. {description}', cat, est['inputs']['quantity_affected'])
    out = {'classification': analysis['classification'], 'severity': analysis['severity'],
           'similar_cases': analysis['similar_cases'], 'recommendations': analysis['recommendations'],
           'financial_estimate': est}
    warn = clinical_scope_warning(title + ' ' + description)
    if warn:
        out['scope_warning'] = warn
    return out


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
    category = cls['category']
    category_confirmed = 0
    if data.get('category'):
        category = _val(valid_category, data['category'])
        sev = ml.assess_severity(f'{title}. {description}', category, inp['quantity_affected'])
        if user['role'] == 'quality_officer':
            category_confirmed = 1

    severity = sev['level']
    severity_overridden = 0
    if data.get('severity'):
        req_sev = str(data['severity']).strip()
        if req_sev not in C.SEVERITIES:
            raise WorkflowError('Unknown severity.', 400)
        if req_sev != sev['level']:
            severity = req_sev
            severity_overridden = 1

    tid = 'HQ-' + uuid.uuid4().hex[:7].upper()
    ts = now()
    con.execute('''INSERT INTO tickets (id,created_at,updated_at,reporter,product,description,title,department,location,occurred_on,
        defect,category,category_confirmed,confidence,low_confidence,classification_json,severity,severity_overridden,severity_reasons,image_path,
        similar_cases,recommendations,status,estimated_cost,created_by,source_type,quantity_affected,rework_cost_per_unit,
        downtime_hours,downtime_cost_per_hour,estimated_rework_cost,estimated_downtime_cost,financial_estimate_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (tid, ts, ts, user['name'], title, description, title, department, location, occurred_on,
         cls['category'], category, category_confirmed, cls['confidence'], int(cls['low_confidence']), json.dumps(cls),
         severity, severity_overridden, json.dumps(sev), image_name,
         json.dumps(analysis['similar_cases']), json.dumps(analysis['recommendations']), C.S_SUBMITTED,
         est['total'], user['id'], 'staff_report' if user['role'] != 'safety_auditor' else 'audit_finding',
         inp['quantity_affected'], inp['rework_cost_per_unit'], inp['downtime_hours'], inp['downtime_cost_per_hour'],
         est['rework_cost'], est['downtime_cost'], json.dumps(est)))
    detail_parts = [
        f'Predicted category: {cls["label"]} ({cls["confidence"]:.0%}{", low confidence" if cls["low_confidence"] else ""})',
        f'severity {severity}',
    ]
    if category != cls['category']:
        detail_parts.append(f'reporter selected category: {category_label(category)}')
    if severity_overridden:
        detail_parts.append(f'reporter selected severity {severity} (rule result {sev["level"]})')
    log_activity(con, tid, user, 'Incident submitted', '; '.join(detail_parts) + '.')
    con.commit()
    result = {'id': tid, 'status': C.S_SUBMITTED, 'category': category, 'category_label': category_label(category),
              'classification': cls, 'severity': {**sev, 'level': severity, 'overridden': bool(severity_overridden)},
              'similar_cases': analysis['similar_cases'], 'recommendations': analysis['recommendations'],
              'financial_estimate': est}
    warn = clinical_scope_warning(title + ' ' + description)
    if warn:
        result['scope_warning'] = warn
    return result


def edit_incident(con, user, tid, data: dict, image_name: str = '') -> dict:
    row = get_visible_row(con, user, tid)
    if not can_edit_incident(user, row):
        raise WorkflowError('You cannot edit this incident in its current state.', 403 if user['role'] in C.ROLES else 409)
    title = _val(clean_text, data.get('title', row['title']), 'Title', 5, 120)
    description = _val(clean_text, data.get('description', row['description']), 'Description', 20, 3000)
    location = _val(clean_text, data.get('location', row['location'] or ''), 'Location', 0, 120, required=False)
    department = str(data.get('department') if data.get('department') not in (None, '') else row['department'] or '').strip()
    if department not in C.DEPARTMENTS:
        raise WorkflowError('Select a valid department.', 400)
    occurred_on = _val(valid_date, data.get('occurred_on') if data.get('occurred_on') not in (None, '') else row['occurred_on'], 'Date of occurrence')
    _val(check_privacy, title, description, location)

    category = row['category']
    confirmed = row['category_confirmed']
    if data.get('category'):
        new_cat = _val(valid_category, data['category'])
        if new_cat != row['category']:
            category = new_cat
            if user['role'] == 'quality_officer':
                confirmed = 1

    fin_keys = ('quantity_affected', 'rework_cost_per_unit', 'downtime_hours', 'downtime_cost_per_hour')
    fin_in = {k: (data[k] if k in data and data[k] not in (None, '') else (0 if k in data else row[k])) for k in fin_keys}
    est = _val(finance.estimate, **fin_in)
    old_est = estimate_from_row(row)

    changes = []
    if title != (row['title'] or ''):
        changes.append(f'title "{row["title"]}" -> "{title}"')
    if description != (row['description'] or ''):
        changes.append('description updated')
    if department != (row['department'] or ''):
        changes.append(f'department {row["department"]} -> {department}')
    if location != (row['location'] or ''):
        changes.append(f'location "{row["location"] or "none"}" -> "{location or "none"}"')
    if occurred_on != (row['occurred_on'] or ''):
        changes.append(f'occurred_on {row["occurred_on"]} -> {occurred_on}')
    if category != row['category']:
        changes.append(f'category {category_label(row["category"])} -> {category_label(category)}')
    if est['total'] != old_est['total'] or est['inputs'] != old_est['inputs']:
        changes.append(f'financial estimate ₹{old_est["total"]:,.2f} -> ₹{est["total"]:,.2f}')

    new_img = row['image_path'] or ''
    if image_name:
        if row['image_path']:
            ev_id = 'EVD-' + uuid.uuid4().hex[:8].upper()
            con.execute('''INSERT INTO evidence (id,ticket_id,stage,file_path,original_name,caption,uploaded_by,uploaded_by_name,created_at)
                           VALUES (?,?,?,?,?,?,?,?,?)''',
                        (ev_id, tid, 'incident_archive', row['image_path'], 'previous-evidence', 'Replaced primary incident image (archived)',
                         user['id'], user['name'], now()))
        new_img = image_name
        changes.append('evidence image updated')

    auto_sev = ml.assess_severity(f'{title}. {description}', category, est['inputs']['quantity_affected'])
    severity, overridden = row['severity'], row['severity_overridden']
    if not overridden:
        severity = auto_sev['level']
    if data.get('severity') and data['severity'] != severity:
        req_sev = str(data['severity']).strip()
        if req_sev not in C.SEVERITIES:
            raise WorkflowError('Unknown severity.', 400)
        if user['role'] in ('quality_officer', 'admin', 'safety_auditor'):
            just = _val(clean_text, data.get('severity_justification'), 'Severity justification', 10, 500)
            severity, overridden = req_sev, 1
            changes.append(f'severity changed to {req_sev}: {just}')

    con.execute('''UPDATE tickets SET title=?, product=?, description=?, department=?, location=?, occurred_on=?,
        category=?, category_confirmed=?, severity=?, severity_overridden=?, severity_reasons=?, image_path=?,
        quantity_affected=?, rework_cost_per_unit=?, downtime_hours=?, downtime_cost_per_hour=?,
        estimated_rework_cost=?, estimated_downtime_cost=?, estimated_cost=?, financial_estimate_json=?, updated_at=?
        WHERE id=?''',
        (title, title, description, department, location, occurred_on, category, confirmed, severity, overridden,
         json.dumps(auto_sev), new_img, est['inputs']['quantity_affected'], est['inputs']['rework_cost_per_unit'],
         est['inputs']['downtime_hours'], est['inputs']['downtime_cost_per_hour'], est['rework_cost'],
         est['downtime_cost'], est['total'], json.dumps(est), now(), tid))
    log_activity(con, tid, user, 'Incident edited', '; '.join(changes) if changes else 'Incident details reviewed and saved.')
    con.commit()
    return detail(con, user, tid)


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


def share_incident(con, user, tid, target_user_id='', target_department='', note=''):
    row = get_visible_row(con, user, tid)
    if user['role'] not in ('admin', 'quality_officer', 'department_manager', 'safety_auditor'):
        raise WorkflowError('You do not have permission to share incidents.', 403)
    if user['role'] == 'safety_auditor' and not _can_investigate(user, row):
        raise WorkflowError('You do not have permission to share this incident.', 403)
    if row['status'] == C.S_CANCELLED:
        raise WorkflowError('Cancelled incidents cannot be shared.', 409)
    note = _val(clean_text, note, 'Share note', 0, 500, required=False)
    _val(check_privacy, note)
    target_user_id = str(target_user_id or '').strip()
    target_department = str(target_department or '').strip()
    if not target_user_id and not target_department:
        raise WorkflowError('Select a user or department to share this incident with.', 400)
    desc_parts = []
    if target_user_id:
        u = con.execute('SELECT id,name,role FROM users WHERE id=? AND active=1', (target_user_id,)).fetchone()
        if not u:
            raise WorkflowError('Selected user was not found or is inactive.', 400)
        desc_parts.append(f'user {u["name"]}')
    else:
        u = None
    if target_department:
        if target_department not in C.DEPARTMENTS:
            raise WorkflowError('Select a valid department.', 400)
        desc_parts.append(f'department {target_department}')
    sid = 'SHR-' + uuid.uuid4().hex[:8].upper()
    con.execute('''INSERT INTO incident_shares (id,ticket_id,user_id,department,shared_by,shared_by_name,note,created_at)
                   VALUES (?,?,?,?,?,?,?,?)''',
                (sid, tid, u['id'] if u else None, target_department or None, user['id'], user['name'], note, now()))
    log_activity(con, tid, user, 'Incident shared', 'Shared with ' + ' and '.join(desc_parts) + (f' — {note}' if note else ''))
    con.commit()
    return {'id': sid}


def cancel_incident(con, user, tid, reason):
    row = get_visible_row(con, user, tid)
    if not can_cancel_incident(user, row):
        if row['status'] in (C.S_CLOSED, C.S_CANCELLED):
            raise WorkflowError(f'This incident is already "{row["status"]}".', 409)
        raise WorkflowError('You do not have permission to cancel this incident.', 403)
    reason = _val(clean_text, reason, 'Cancellation reason', 10, 1000)
    _val(check_privacy, reason)
    ts = now()
    con.execute('UPDATE tickets SET status=?, cancel_reason=?, cancelled_by=?, cancelled_at=?, updated_at=? WHERE id=?',
                (C.S_CANCELLED, reason, user['name'], ts, ts, tid))
    log_activity(con, tid, user, 'Incident cancelled', reason)
    con.commit()
    return C.S_CANCELLED


def _resolution_blockers(con, row) -> list:
    """Return the CAPA stages still missing before an incident may be marked Resolved (empty = may resolve)."""
    cycle = row['reopen_count'] or 0
    missing = []
    if not row['investigation_accepted']:
        missing.append('Quality Officer acceptance of the investigation')
    if row['status'] not in (C.S_APPROVED, C.S_AWAIT_VERIFY, C.S_PENDING_CLOSURE):
        missing.append('Manager approval of the CAPA plan')
    acts = con.execute('SELECT status FROM actions WHERE ticket_id=? AND cycle=?', (row['id'], cycle)).fetchall()
    if not acts or any(a['status'] != 'Completed' for a in acts):
        missing.append('implementation of all corrective and preventive actions')
    eff = con.execute("SELECT 1 FROM verifications WHERE ticket_id=? AND cycle=? AND outcome='Effective'",
                      (row['id'], cycle)).fetchone()
    if not eff:
        missing.append('an Effective effectiveness verification')
    if row['status'] != C.S_PENDING_CLOSURE and not missing:
        missing.append('progression through the CAPA workflow to Pending Closure Acceptance')
    return list(dict.fromkeys(missing))


def resolve_incident(con, user, tid, note):
    """Mark an incident Resolved. Only possible once the full CAPA lifecycle has been completed
    (investigation accepted, manager approval, actions implemented, effectiveness verified). It can never be
    used to skip those stages, whatever the caller's role."""
    _need(user, 'quality_officer', 'department_manager', 'admin')
    row = get_visible_row(con, user, tid)
    if row['status'] in (C.S_CLOSED, C.S_CANCELLED, C.S_RESOLVED):
        raise WorkflowError(f'This action is not available while the incident is "{row["status"]}".', 409)
    if user['role'] == 'department_manager' and not (_has_facility_access(user) or row['department'] in _user_departments(user)):
        raise WorkflowError('You do not have permission to resolve incidents outside your assigned departments.', 403)
    blockers = _resolution_blockers(con, row)
    if row['status'] != C.S_PENDING_CLOSURE or blockers:
        raise WorkflowError('This incident cannot be marked resolved yet. Still required: '
                            + '; '.join(blockers or ['progression to Pending Closure Acceptance']) + '.', 409)
    note = _val(clean_text, note, 'Resolution note', 10, 2000)
    _val(check_privacy, note)
    ts = now()
    con.execute('UPDATE tickets SET status=?, resolution_note=?, resolved_by=?, resolved_at=?, updated_at=? WHERE id=?',
                (C.S_RESOLVED, note, user['name'], ts, ts, tid))
    log_activity(con, tid, user, 'Incident marked resolved', note)
    con.commit()
    return C.S_RESOLVED


def reopen_incident(con, user, tid, reason):
    _need(user, 'quality_officer', 'admin')
    row = get_row(con, tid)
    _state(row, C.S_RESOLVED, C.S_PENDING_CLOSURE, C.S_AWAIT_VERIFY)
    reason = _val(clean_text, reason, 'Reopen reason', 10, 1000)
    _val(check_privacy, reason)
    cycle = (row['reopen_count'] or 0) + 1
    con.execute('''UPDATE tickets SET status=?, reopen_count=?, closed_at=NULL, investigation_accepted=0, updated_at=?
                   WHERE id=?''', (C.S_REOPENED, cycle, now(), tid))
    log_activity(con, tid, user, 'Incident reopened', reason)
    con.commit()
    return C.S_REOPENED


# ------------------------------------------------------------------ investigation
def assign_investigator(con, user, tid, investigator_id):
    _need(user, 'quality_officer', 'admin')
    row = get_row(con, tid)
    if row['status'] in (C.S_CLOSED, C.S_CANCELLED, C.S_RESOLVED):
        raise WorkflowError(f'Cannot assign investigator while the incident is "{row["status"]}".', 409)
    target = con.execute("SELECT id,name,role FROM users WHERE id=? AND active=1 AND role IN ('safety_auditor','quality_officer')",
                         (investigator_id,)).fetchone()
    if not target:
        raise WorkflowError('Select an active Safety Auditor or Quality Officer.', 400)
    con.execute('UPDATE tickets SET investigator_id=?, investigator_name=?, updated_at=? WHERE id=?',
                (target['id'], target['name'], now(), tid))
    log_activity(con, tid, user, 'Investigator assigned', f'{target["name"]} ({C.ROLES[target["role"]]})')
    con.commit()
    return {'investigator_id': target['id'], 'investigator_name': target['name']}


def request_info(con, user, tid, note):
    _need(user, 'quality_officer', 'safety_auditor')
    row = get_visible_row(con, user, tid)
    if user['role'] == 'safety_auditor' and not _can_investigate(user, row):
        raise WorkflowError('You do not have permission to request information on this incident.', 403)
    _state(row, C.S_SUBMITTED, C.S_INVESTIGATING, C.S_CORRECTION_REQUIRED)
    note = _val(clean_text, note, 'Request', 5, 1000)
    con.execute('UPDATE tickets SET status=?, info_request=?, updated_at=? WHERE id=?', (C.S_MORE_INFO, note, now(), tid))
    log_activity(con, tid, user, 'More information requested', note)
    con.commit()


def start_investigation(con, user, tid):
    _need(user, 'quality_officer', 'safety_auditor')
    row = get_visible_row(con, user, tid)
    if user['role'] == 'safety_auditor' and not _can_investigate(user, row):
        raise WorkflowError('You do not have permission to investigate this incident.', 403)
    _state(row, C.S_SUBMITTED, C.S_REOPENED, C.S_CORRECTION_REQUIRED)
    con.execute('UPDATE tickets SET status=?, investigator_id=?, investigator_name=?, investigation_accepted=0, updated_at=? WHERE id=?',
                (C.S_INVESTIGATING, user['id'], user['name'], now(), tid))
    log_activity(con, tid, user, 'Investigation started', f'Investigator: {user["name"]}')
    con.commit()


def save_investigation(con, user, tid, data: dict):
    _need(user, 'quality_officer', 'safety_auditor')
    row = get_visible_row(con, user, tid)
    if user['role'] == 'safety_auditor':
        if not _can_investigate(user, row):
            raise WorkflowError('You do not have permission to investigate this incident.', 403)
        _state(row, *AUDITOR_EDITABLE)
    else:
        _state(row, *EDITABLE, C.S_CORRECTION_REQUIRED)
    root_cause = _val(clean_text, data.get('root_cause', row['root_cause']), 'Root cause', 0, 2000, required=False)
    findings = _val(clean_text, data.get('findings', row['findings']), 'Investigation notes', 0, 3000, required=False)
    containment = _val(clean_text, data.get('containment', row['containment']), 'Immediate corrective action', 0, 2000, required=False)
    contributing_factors = _val(clean_text, data.get('contributing_factors', row['contributing_factors']), 'Contributing factors', 0, 2000, required=False)
    investigation_conclusion = _val(clean_text, data.get('investigation_conclusion', row['investigation_conclusion']), 'Investigation conclusion', 0, 2000, required=False)
    _val(check_privacy, root_cause, findings, containment, contributing_factors, investigation_conclusion)
    category = row['category']
    confirmed = row['category_confirmed']
    changes = []
    if root_cause != (row['root_cause'] or ''):
        changes.append('root cause updated')
    if findings != (row['findings'] or ''):
        changes.append('investigation notes updated')
    if containment != (row['containment'] or ''):
        changes.append('immediate corrective action updated')
    if contributing_factors != (row['contributing_factors'] or ''):
        changes.append('contributing factors updated')
    if investigation_conclusion != (row['investigation_conclusion'] or ''):
        changes.append('investigation conclusion updated')
    if data.get('category'):
        category = _val(valid_category, data['category'])
        if user['role'] == 'quality_officer':
            confirmed = 1
        if category != row['category']:
            changes.append(f'category {category_label(row["category"])} -> {category_label(category)}')
        elif user['role'] == 'quality_officer' and not row['category_confirmed']:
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
    inv_id = row['investigator_id'] or user['id']
    inv_name = row['investigator_name'] or user['name']
    con.execute('''UPDATE tickets SET investigator_id=?, investigator_name=?, root_cause=?, findings=?, containment=?,
        contributing_factors=?, investigation_conclusion=?, category=?, category_confirmed=?, severity=?,
        severity_overridden=?, severity_reasons=?, quantity_affected=?, rework_cost_per_unit=?, downtime_hours=?,
        downtime_cost_per_hour=?, estimated_rework_cost=?, estimated_downtime_cost=?, estimated_cost=?,
        financial_estimate_json=?, updated_at=? WHERE id=?''',
        (inv_id, inv_name, root_cause, findings, containment, contributing_factors, investigation_conclusion,
         category, confirmed, severity, overridden, json.dumps(auto),
         est['inputs']['quantity_affected'], est['inputs']['rework_cost_per_unit'], est['inputs']['downtime_hours'],
         est['inputs']['downtime_cost_per_hour'], est['rework_cost'], est['downtime_cost'], est['total'],
         json.dumps(est), now(), tid))
    log_activity(con, tid, user, 'Investigation updated', '; '.join(changes) if changes else 'Investigation notes saved.')
    con.commit()


def submit_for_quality_review(con, user, tid):
    _need(user, 'safety_auditor', 'quality_officer')
    row = get_visible_row(con, user, tid)
    if user['role'] == 'safety_auditor' and not _can_investigate(user, row):
        raise WorkflowError('You do not have permission to submit this investigation.', 403)
    _state(row, *AUDITOR_EDITABLE)
    problems = []
    if len((row['root_cause'] or '').strip()) < 10:
        problems.append('record the root cause (at least 10 characters)')
    if len((row['findings'] or '').strip()) < 10:
        problems.append('record investigation notes (at least 10 characters)')
    if len((row['investigation_conclusion'] or '').strip()) < 10:
        problems.append('record an investigation conclusion (at least 10 characters)')
    if problems:
        raise WorkflowError('Before submitting for Quality Review: ' + '; '.join(problems) + '.', 400)
    ts = now()
    con.execute('''UPDATE tickets SET status=?, investigation_submitted_at=?, correction_note='', updated_at=? WHERE id=?''',
                (C.S_PENDING_QUALITY_REVIEW, ts, ts, tid))
    log_activity(con, tid, user, 'Investigation submitted for Quality Review', row['investigation_conclusion'][:200])
    con.commit()
    return C.S_PENDING_QUALITY_REVIEW


def review_investigation(con, user, tid, decision, note=''):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, C.S_PENDING_QUALITY_REVIEW)
    if decision not in ('accept', 'return'):
        raise WorkflowError('Decision must be accept or return.', 400)
    note = _val(clean_text, note, 'Review note', 10 if decision == 'return' else 0, 1000, required=(decision == 'return'))
    _val(check_privacy, note)
    if decision == 'accept':
        con.execute('''UPDATE tickets SET status=?, investigation_accepted=1, category_confirmed=1, correction_note='', updated_at=?
                       WHERE id=?''', (C.S_INVESTIGATING, now(), tid))
        log_activity(con, tid, user, 'Investigation accepted by Quality Officer', note or 'Ready for CAPA action planning.')
        status = C.S_INVESTIGATING
    else:
        con.execute('''UPDATE tickets SET status=?, investigation_accepted=0, correction_note=?, updated_at=?
                       WHERE id=?''', (C.S_CORRECTION_REQUIRED, note, now(), tid))
        log_activity(con, tid, user, 'Investigation returned for correction', note)
        status = C.S_CORRECTION_REQUIRED
    con.commit()
    return status


def add_evidence(con, user, tid, stage, image_name, original_name='', caption='', action_id=None):
    row = get_visible_row(con, user, tid)
    if stage not in ('incident', 'investigation', 'action', 'verification'):
        raise WorkflowError('Invalid evidence stage.', 400)
    if stage == 'incident':
        if not can_edit_incident(user, row):
            raise WorkflowError('You do not have permission to attach incident evidence.', 403)
    elif stage == 'investigation':
        _need(user, 'quality_officer', 'safety_auditor')
        if user['role'] == 'safety_auditor':
            if not _can_investigate(user, row):
                raise WorkflowError('You do not have permission to upload investigation evidence.', 403)
            _state(row, *AUDITOR_EDITABLE)
        else:
            _state(row, *EDITABLE, C.S_CORRECTION_REQUIRED)
    elif stage == 'action':
        _state(row, C.S_APPROVED)
        act = con.execute('SELECT * FROM actions WHERE id=? AND ticket_id=?', (action_id, tid)).fetchone()
        if not act:
            raise WorkflowError('Action not found.', 404)
        if not (user['role'] == 'quality_officer' or act['owner_id'] == user['id']):
            raise WorkflowError('Only the action owner or Quality Officer can upload action evidence.', 403)
    elif stage == 'verification':
        _need(user, 'quality_officer')
        _state(row, C.S_AWAIT_VERIFY)

    caption = _val(clean_text, caption, 'Caption', 0, 300, required=False)
    _val(check_privacy, caption)
    eid = 'EVD-' + uuid.uuid4().hex[:8].upper()
    con.execute('''INSERT INTO evidence (id,ticket_id,action_id,stage,file_path,original_name,caption,uploaded_by,uploaded_by_name,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (eid, tid, action_id, stage, image_name, (original_name or '')[:120], caption, user['id'], user['name'], now()))
    con.execute('UPDATE tickets SET updated_at=? WHERE id=?', (now(), tid))
    log_activity(con, tid, user, f'{stage.title()} evidence uploaded', caption or original_name or 'Image uploaded')
    con.commit()
    return {'id': eid, 'url': f'/api/incidents/{tid}/evidence/{eid}'}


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
    if not row['investigation_accepted']:
        problems.append('have the investigation accepted by a Quality Officer (submit it for Quality Review first)')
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
    row = get_visible_row(con, user, tid)
    _state(row, C.S_PENDING_APPROVAL)
    if decision not in ('approve', 'reject'):
        raise WorkflowError('Decision must be approve or reject.', 400)
    note = _val(clean_text, note, 'Decision note', 10 if decision == 'reject' else 0, 1000, required=(decision == 'reject'))
    _val(check_privacy, note)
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
    if status == 'Assigned':
        raise WorkflowError('An action cannot be moved back to Assigned.', 409)
    raw_note = str(note or '').strip()
    if status == act['status'] and not (status == 'In Progress' and raw_note):
        raise WorkflowError(f'The action is already "{status}".', 409)
    note = _val(clean_text, note, 'Completion note' if status == 'Completed' else 'Progress note',
                5 if status == 'Completed' else (5 if status == act['status'] else 0), 1000,
                required=(status == 'Completed' or status == act['status']))
    _val(check_privacy, note)
    ts = now()
    if status == 'Completed':
        con.execute('''UPDATE actions SET status=?, completion_note=COALESCE(NULLIF(?, ''), completion_note),
                       completed_at=?, updated_at=? WHERE id=?''', (status, note, ts, ts, aid))
        log_activity(con, tid, user, 'Action completed', f'{act["description"]}' + (f' — {note}' if note else ''))
    elif status == act['status']:
        con.execute('UPDATE actions SET progress_note=?, updated_at=? WHERE id=?', (note, ts, aid))
        log_activity(con, tid, user, 'Action progress updated', f'{act["description"]} — {note}')
    else:
        con.execute('''UPDATE actions SET status=?, progress_note=COALESCE(NULLIF(?, ''), progress_note),
                       updated_at=? WHERE id=?''', (status, note, ts, aid))
        log_activity(con, tid, user, f'Action {status.lower()}', f'{act["description"]}' + (f' — {note}' if note else ''))
    remaining = con.execute("SELECT COUNT(*) FROM actions WHERE ticket_id=? AND cycle=? AND status!='Completed'",
                            (tid, row['reopen_count'] or 0)).fetchone()[0]
    new_status = row['status']
    if remaining == 0:
        new_status = C.S_AWAIT_VERIFY
        con.execute('UPDATE tickets SET status=? WHERE id=?', (new_status, tid))
        log_activity(con, tid, None, 'All actions completed', 'Incident is awaiting effectiveness verification.')
    con.execute('UPDATE tickets SET updated_at=? WHERE id=?', (ts, tid))
    con.commit()
    return new_status


# ------------------------------------------------------------------ verification plans (Phase 3)
def _active_quality_officers(con, exclude_id=None):
    rows = con.execute("SELECT id FROM users WHERE role='quality_officer' AND active=1").fetchall()
    return [r['id'] for r in rows if r['id'] != exclude_id]


def verification_suggestions(row) -> list:
    """Verification ideas from the rule-based recommendation engine for this incident's category,
    offered as a starting point when a Quality Officer drafts a verification plan's criteria."""
    from . import knowledge as K
    play = K.PLAYBOOKS.get(row['category'], {})
    return list(play.get('verification', []))


def get_open_verification_plan(con, tid, cycle):
    return con.execute("SELECT * FROM verification_plans WHERE ticket_id=? AND cycle=? AND status='Open' "
                       "ORDER BY created_at DESC LIMIT 1", (tid, cycle)).fetchone()


def _plan_view(con, tid):
    """All verification plans for this incident (every cycle), most recent first, each with a
    derived status of Open / Overdue / Completed for display."""
    rows = con.execute('SELECT * FROM verification_plans WHERE ticket_id=? ORDER BY created_at DESC', (tid,)).fetchall()
    today = date.today().isoformat()
    out = []
    for p in rows:
        d = dict(p)
        d['criteria'] = _loads(p['criteria'], [])
        if d['status'] == 'Open' and d['due_date'] and d['due_date'] < today:
            d['display_status'] = 'Overdue'
        else:
            d['display_status'] = d['status']
        out.append(d)
    return out


def create_verification_plan(con, user, tid, criteria, due_date):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, *VERIFICATION_PLAN_STATES,
          hint='A verification plan can be created once actions are approved and in progress.')
    cycle = row['reopen_count'] or 0
    if get_open_verification_plan(con, tid, cycle):
        raise WorkflowError('An open verification plan already exists for this investigation cycle.', 409)
    if not isinstance(criteria, list) or not criteria:
        raise WorkflowError('Add at least one measurable verification criterion.', 400)
    if len(criteria) > MAX_PLAN_CRITERIA:
        raise WorkflowError(f'Add at most {MAX_PLAN_CRITERIA} verification criteria.', 400)
    cleaned = []
    for i, c in enumerate(criteria, 1):
        text = _val(clean_text, c, f'Criterion {i}', 5, 300)
        _val(check_privacy, text)
        cleaned.append(text)
    due = _val(valid_date, due_date, 'Verification due date', allow_future=True)
    if date.fromisoformat(due) < date.today():
        raise WorkflowError('Verification due date cannot be in the past.', 400)
    pid = 'VPL-' + uuid.uuid4().hex[:8].upper()
    con.execute("INSERT INTO verification_plans (id,ticket_id,cycle,criteria,due_date,status,created_by,created_by_name,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (pid, tid, cycle, json.dumps(cleaned), due, 'Open', user['id'], user['name'], now()))
    con.execute('UPDATE tickets SET updated_at=? WHERE id=?', (now(), tid))
    log_activity(con, tid, user, 'Verification plan created', f'{len(cleaned)} criteria; due {due}')
    con.commit()
    return {'id': pid}


def scan_overdue(con):
    """Idempotent, in-app overdue detection and escalation (no e-mail/scheduler infrastructure
    exists, per the project rules). Each open action or verification plan past its due date gets
    exactly one 'overdue' audit event, and exactly one further 'escalated' event once it has been
    overdue for OVERDUE_ESCALATE_AFTER_DAYS days; both are marked on the row so they never repeat."""
    today = date.today().isoformat()
    ts = now()
    for a in con.execute("SELECT * FROM actions WHERE status!='Completed' AND due_date<? AND overdue_logged_at IS NULL", (today,)).fetchall():
        con.execute('UPDATE actions SET overdue_logged_at=? WHERE id=?', (ts, a['id']))
        log_activity(con, a['ticket_id'], None, 'Action overdue',
                     f'{a["description"]} — owner {a["owner_name"]}, was due {a["due_date"]}')
    cutoff = (date.today() - timedelta(days=OVERDUE_ESCALATE_AFTER_DAYS)).isoformat()
    for a in con.execute("SELECT * FROM actions WHERE status!='Completed' AND due_date<? AND escalated_at IS NULL", (cutoff,)).fetchall():
        con.execute('UPDATE actions SET escalated_at=? WHERE id=?', (ts, a['id']))
        log_activity(con, a['ticket_id'], None, 'Action escalated — severely overdue',
                     f'{a["description"]} — owner {a["owner_name"]}, overdue since {a["due_date"]}')
    for p in con.execute("SELECT * FROM verification_plans WHERE status='Open' AND due_date<? AND overdue_logged_at IS NULL", (today,)).fetchall():
        con.execute('UPDATE verification_plans SET overdue_logged_at=? WHERE id=?', (ts, p['id']))
        log_activity(con, p['ticket_id'], None, 'Verification plan overdue',
                     f'Verification plan due {p["due_date"]} has not been completed.')
    con.commit()


# ------------------------------------------------------------------ verification & closure
def record_verification(con, user, tid, outcome, note, evidence='', criteria_results=None):
    _need(user, 'quality_officer')
    row = get_row(con, tid)
    _state(row, C.S_AWAIT_VERIFY)
    if outcome not in ('Effective', 'Ineffective'):
        raise WorkflowError('Outcome must be Effective or Ineffective.', 400)
    note = _val(clean_text, note, 'Verification note', 10, 2000)
    evidence = _val(clean_text, evidence, 'Evidence reference', 0, 1000, required=False)
    _val(check_privacy, note, evidence)
    cycle = row['reopen_count'] or 0

    plan = get_open_verification_plan(con, tid, cycle)
    auto_plan = False
    if not plan:
        # No explicit plan was drafted ahead of time (e.g. a direct API call, or a facility that
        # has not yet adopted the planning step). Record the verification against an implicit,
        # auto-created plan with no criteria so every verification still traces to a plan row,
        # and so closure and history reporting have one consistent shape to read.
        auto_plan = True
        pid = 'VPL-' + uuid.uuid4().hex[:8].upper()
        con.execute("INSERT INTO verification_plans (id,ticket_id,cycle,criteria,due_date,status,created_by,created_by_name,created_at,auto_created) "
                    "VALUES (?,?,?,?,?,?,?,?,?,1)",
                    (pid, tid, cycle, '[]', None, 'Open', user['id'], user['name'], now()))
        plan = con.execute('SELECT * FROM verification_plans WHERE id=?', (pid,)).fetchone()
    else:
        auto_plan = bool(plan['auto_created'])

    criteria = _loads(plan['criteria'], [])
    results = {}
    if criteria:
        if not isinstance(criteria_results, dict):
            raise WorkflowError('Assess every criterion in the verification plan (met or not met) before recording an outcome.', 400)
        for i in range(len(criteria)):
            key = str(i)
            if key not in criteria_results:
                raise WorkflowError(f'Criterion {i + 1} ("{criteria[i]}") has not been assessed.', 400)
            results[key] = bool(criteria_results[key])
        if outcome == 'Effective' and not all(results.values()):
            raise WorkflowError('An outcome of Effective requires every plan criterion to be met. '
                                'Mark it Ineffective, or resolve the unmet criteria and update the plan.', 400)

    # Separation of duties (Phase 3, "where practical"): the person who drafted the plan should
    # not also be its sole verifier, unless no other active Quality Officer exists to do it.
    if not auto_plan and plan['created_by'] == user['id']:
        others = _active_quality_officers(con, exclude_id=user['id'])
        if others:
            raise WorkflowError('Separation of duties: this verification plan was created by you. '
                                'Ask another Quality Officer to record the outcome.', 409)
        log_activity(con, tid, user, 'Separation of duties not enforced',
                     'Sole active Quality Officer — the plan creator also recorded the verification.')

    con.execute("UPDATE verification_plans SET status='Completed', completed_at=? WHERE id=?", (now(), plan['id']))

    vid = 'VER-' + uuid.uuid4().hex[:8].upper()
    criteria_json = json.dumps(results) if criteria else None
    if outcome == 'Effective':
        con.execute('''INSERT INTO verifications (id,ticket_id,cycle,outcome,note,evidence,verifier_id,verifier_name,created_at,plan_id,criteria_results,due_date)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (vid, tid, cycle, outcome, note, evidence, user['id'], user['name'], now(), plan['id'], criteria_json, plan['due_date']))
        con.execute('UPDATE tickets SET status=?, updated_at=? WHERE id=?', (C.S_PENDING_CLOSURE, now(), tid))
        log_activity(con, tid, user, 'Verified effective', note)
        status = C.S_PENDING_CLOSURE
    else:
        con.execute('''INSERT INTO verifications (id,ticket_id,cycle,outcome,note,evidence,verifier_id,verifier_name,created_at,decision,decided_at,plan_id,criteria_results,due_date)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (vid, tid, cycle, outcome, note, evidence, user['id'], user['name'], now(), 'Incident reopened', now(),
                     plan['id'], criteria_json, plan['due_date']))
        con.execute('UPDATE tickets SET status=?, reopen_count=?, investigation_accepted=0, updated_at=? WHERE id=?',
                    (C.S_REOPENED, cycle + 1, now(), tid))
        log_activity(con, tid, user, 'Verified ineffective — incident reopened', note)
        status = C.S_REOPENED
    con.commit()
    return status


def closure_decision(con, user, tid, decision, note):
    _need(user, 'department_manager')
    row = get_visible_row(con, user, tid)
    _state(row, C.S_PENDING_CLOSURE)
    if decision not in ('accept', 'return'):
        raise WorkflowError('Decision must be accept or return.', 400)
    note = _val(clean_text, note, 'Decision note', 10 if decision == 'return' else 0, 1000, required=(decision == 'return'))
    _val(check_privacy, note)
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
def available_actions(user, row, actions, open_plan=None) -> list:
    st, role, out = row['status'], user['role'], []
    uid = user['id']
    if st in (C.S_CLOSED, C.S_CANCELLED):
        return out
    if can_edit_incident(user, row):
        out.append('edit_incident')
    if can_cancel_incident(user, row):
        out.append('cancel_incident')
    if role in ('quality_officer', 'department_manager', 'admin') and st == C.S_PENDING_CLOSURE:
        if role != 'department_manager' or _has_facility_access(user) or row['department'] in _user_departments(user):
            out.append('resolve_incident')
    if role in ('quality_officer', 'admin') and st in (C.S_RESOLVED, C.S_PENDING_CLOSURE, C.S_AWAIT_VERIFY):
        out.append('reopen_incident')
    if role in ('quality_officer', 'admin') and st != C.S_RESOLVED:
        out.append('assign_investigator')
    if role in ('quality_officer', 'department_manager', 'admin') or (role == 'safety_auditor' and _can_investigate(user, row)):
        out.append('share_incident')
    if role in ('hospital_staff', 'safety_auditor', 'quality_officer'):
        if row['created_by'] == uid and st == C.S_MORE_INFO:
            out.append('provide_info')
    if role == 'safety_auditor' and _can_investigate(user, row):
        if st in (C.S_SUBMITTED, C.S_REOPENED, C.S_CORRECTION_REQUIRED):
            out.append('start_investigation')
        if st in (C.S_SUBMITTED, C.S_INVESTIGATING, C.S_CORRECTION_REQUIRED):
            out.append('request_info')
        if st in AUDITOR_EDITABLE:
            out += ['edit_investigation', 'submit_for_quality_review', 'upload_evidence']
    if role == 'quality_officer':
        if st in (C.S_SUBMITTED, C.S_REOPENED, C.S_CORRECTION_REQUIRED):
            out.append('start_investigation')
        if st in (C.S_SUBMITTED, C.S_INVESTIGATING, C.S_CORRECTION_REQUIRED):
            out.append('request_info')
        if st == C.S_PENDING_QUALITY_REVIEW:
            out.append('review_investigation')
        if st in (*EDITABLE, C.S_CORRECTION_REQUIRED):
            out += ['edit_investigation', 'upload_evidence']
        if st in EDITABLE:
            out.append('add_action')
            if row['investigation_accepted']:
                out.append('submit_for_approval')
        if st in VERIFICATION_PLAN_STATES and not open_plan:
            out.append('create_verification_plan')
        if st == C.S_AWAIT_VERIFY:
            out += ['record_verification', 'upload_evidence']
    if role == 'department_manager':
        if st == C.S_PENDING_APPROVAL:
            out.append('manager_decision')
        if st == C.S_PENDING_CLOSURE:
            out.append('closure_decision')
    if st == C.S_APPROVED and (role == 'quality_officer' or any(a['owner_id'] == uid for a in actions)):
        out.append('update_action')
    return list(dict.fromkeys(out))


def detail(con, user, tid) -> dict:
    row = get_visible_row(con, user, tid)
    d = summary(row)
    est = estimate_from_row(row)
    actions = [dict(a) for a in con.execute('SELECT * FROM actions WHERE ticket_id=? ORDER BY cycle, created_at', (tid,))]
    cur = row['reopen_count'] or 0
    uid = user['id']
    ev_rows = [dict(e) for e in con.execute('SELECT * FROM evidence WHERE ticket_id=? ORDER BY created_at', (tid,))]
    for e in ev_rows:
        e['url'] = f'/api/incidents/{tid}/evidence/{e["id"]}'
    for a in actions:
        a['current_cycle'] = a['cycle'] == cur
        a['overdue'] = a['status'] != 'Completed' and a['due_date'] < date.today().isoformat()
        a['can_update'] = (row['status'] == C.S_APPROVED and a['current_cycle'] and a['status'] != 'Completed' and
                           (user['role'] == 'quality_officer' or a['owner_id'] == uid))
        a['evidence'] = [e for e in ev_rows if e['action_id'] == a['id']]
    cls = _loads(row['classification_json'], {})
    shares = [dict(s) for s in con.execute('''SELECT s.id,s.user_id,u.name AS user_name,s.department,s.shared_by_name,s.note,s.created_at
                                              FROM incident_shares s LEFT JOIN users u ON u.id=s.user_id
                                              WHERE s.ticket_id=? ORDER BY s.created_at''', (tid,))]
    d.update({
        'description': row['description'], 'predicted_category': row['defect'], 'classification': cls,
        'severity_reasons': _loads(row['severity_reasons'], {}), 'severity_overridden': bool(row['severity_overridden']),
        'investigator': row['investigator_name'] or '', 'investigator_id': row['investigator_id'] or '',
        'root_cause': row['root_cause'] or '', 'findings': row['findings'] or '', 'containment': row['containment'] or '',
        'contributing_factors': row['contributing_factors'] or '',
        'investigation_conclusion': row['investigation_conclusion'] or '',
        'correction_note': row['correction_note'] or '',
        'investigation_accepted': bool(row['investigation_accepted']),
        'investigation_submitted_at': row['investigation_submitted_at'] or '',
        'manager_note': row['manager_note'] or '', 'info_request': row['info_request'] or '',
        'cancel_reason': row['cancel_reason'] or '', 'cancelled_by': row['cancelled_by'] or '',
        'cancelled_at': row['cancelled_at'] or '',
        'resolution_note': row['resolution_note'] or '', 'resolved_by': row['resolved_by'] or '',
        'resolved_at': row['resolved_at'] or '',
        'estimate': est, 'actions': actions, 'evidence': ev_rows, 'shares': shares,
        'legacy_defect': row['legacy_defect'] or '',
        'image_url': f'/api/incidents/{tid}/image' if row['image_path'] else '',
        'verifications': [dict(v) for v in con.execute('SELECT * FROM verifications WHERE ticket_id=? ORDER BY created_at', (tid,))],
        'activity': [dict(a) for a in con.execute('SELECT at,actor_name,actor_role,event,detail FROM activity WHERE ticket_id=? ORDER BY id', (tid,))],
        'verification_plans': _plan_view(con, tid),
        'verification_suggestions': verification_suggestions(row),
        'available_actions': available_actions(user, row, actions, get_open_verification_plan(con, tid, cur)),
        'is_owner_view': row['created_by'] == uid,
    })
    if user['role'] in ('quality_officer', 'department_manager', 'admin') or (user['role'] == 'safety_auditor' and _can_investigate(user, row)):
        text = f"{row['title']}. {row['description']}"
        similar = ml.retrieve_similar(text, _case_corpus(con, exclude=tid), exclude_id=tid)
        d['similar_cases'] = similar
        d['recommendations'] = ml.recommend(row['category'], similar, bool(row['low_confidence']) and not row['category_confirmed'])
    return d


def list_incidents(con, user, status='', severity='', category='', department='', q='', limit=200) -> list:
    scan_overdue(con)
    clause, scope_args = _scope_clause(user)
    sql, args = f'SELECT * FROM tickets WHERE {clause}', list(scope_args)
    if status:
        sql += ' AND status=?'
        args.append(status)
    if severity:
        sql += ' AND severity=?'
        args.append(severity)
    if category:
        sql += ' AND category=?'
        args.append(category)
    if department:
        sql += ' AND department=?'
        args.append(department)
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
             'status': r['status'], 'progress_note': r['progress_note'] or '',
             'completion_note': r['completion_note'] or '',
             'overdue': r['status'] != 'Completed' and r['due_date'] < today,
             'actionable': r['incident_status'] == C.S_APPROVED and r['cycle'] == (r['reopen_count'] or 0) and r['status'] != 'Completed'}
            for r in rows]


def dashboard(con, user) -> dict:
    scan_overdue(con)
    clause, args = _scope_clause(user)
    where = '' if clause == '1=1' else f'WHERE {clause}'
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
        if r['low_confidence'] and not r['category_confirmed'] and r['status'] not in (C.S_CLOSED, C.S_CANCELLED, C.S_RESOLVED):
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
        plans = con.execute(f"SELECT due_date FROM verification_plans WHERE status='Open' AND ticket_id IN ({marks})", ids).fetchall()
    else:
        acts, vers, recent, plans = [], [], [], []
    open_acts = [a for a in acts if a['status'] != 'Completed']
    overdue = [a for a in open_acts if a['due_date'] < today.isoformat()]
    overdue_plans = [p for p in plans if p['due_date'] and p['due_date'] < today.isoformat()]
    effective = sum(1 for v in vers if v['outcome'] == 'Effective')
    open_n = sum(1 for r in rows if r['status'] not in (C.S_CLOSED, C.S_CANCELLED, C.S_RESOLVED))
    scope_label = 'all incidents' if not where else ('assigned scope' if user['role'] in C.DEPARTMENT_SCOPED_ROLES and (_user_departments(user)) else 'your incidents')
    return {
        'scope': scope_label,
        'total': len(rows), 'open': open_n, 'closed': by_status[C.S_CLOSED],
        'pending_approval': by_status[C.S_PENDING_APPROVAL],
        'awaiting_verification': by_status[C.S_AWAIT_VERIFY] + by_status[C.S_PENDING_CLOSURE],
        'high_critical_open': sum(1 for r in rows if r['status'] not in (C.S_CLOSED, C.S_CANCELLED, C.S_RESOLVED) and r['severity'] in ('High', 'Critical')),
        'open_actions': len(open_acts), 'overdue_actions': len(overdue),
        'open_verification_plans': len(plans), 'overdue_verification_plans': len(overdue_plans),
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
