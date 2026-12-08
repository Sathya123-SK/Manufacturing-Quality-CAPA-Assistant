"""Healthcare Quality & Patient Safety CAPA Assistant — HTTP application (Starlette/ASGI).

Non-clinical operational incident management. Synthetic demonstration data only.
Run:  uvicorn app.main:app --reload
"""
import json
import logging
import os
import secrets
import sqlite3
import uuid
from datetime import timedelta
from pathlib import Path
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import config as C
from . import finance, images, ml, recovery, security, workflow
from .db import db, now
from .validation import ValidationError, clean_text, valid_email

log = logging.getLogger('capa')

# --------------------------------------------------------------------------- users
class UserError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


def _normalise_departments(department='', assigned_departments=None):
    dept = str(department or '').strip()
    if dept and dept not in C.DEPARTMENTS:
        raise UserError('Select a valid department.')
    depts = []
    if isinstance(assigned_departments, list):
        for d in assigned_departments:
            s = str(d or '').strip()
            if s:
                if s not in C.DEPARTMENTS:
                    raise UserError(f'Unknown department: {s}')
                if s not in depts:
                    depts.append(s)
    if dept and dept not in depts:
        depts.insert(0, dept)
    return dept, depts


def create_user(name, email, password, role, department='', assigned_departments=None, facility_access=False):
    """Create an account. Used by the API, bootstrap and create_admin.py. Raises UserError."""
    if role not in C.ROLES:
        raise UserError('Unknown role.')
    try:
        name = clean_text(name, 'Name', 2, 80)
        email = valid_email(email)
        pw_hash = security.hash_password(password)
    except (ValidationError, ValueError) as exc:
        raise UserError(str(exc))
    dept, depts = _normalise_departments(department, assigned_departments)
    fac = 1 if facility_access else 0
    con = db()
    try:
        uid = 'USR-' + uuid.uuid4().hex[:10].upper()
        con.execute('''INSERT INTO users (id,name,email,password_hash,role,department,assigned_departments,facility_access,created_at)
                       VALUES (?,?,?,?,?,?,?,?,?)''',
                    (uid, name, email, pw_hash, role, dept, json.dumps(depts), fac, now()))
        con.commit()
        return uid
    except sqlite3.IntegrityError:
        raise UserError('An account with this email already exists.', 409)
    finally:
        con.close()


def public_user(row):
    try:
        depts = json.loads(row['assigned_departments'] or '[]') if 'assigned_departments' in row.keys() else []
    except (ValueError, TypeError):
        depts = []
    dept = (row['department'] or '') if 'department' in row.keys() else ''
    fac = bool(row['facility_access']) if 'facility_access' in row.keys() else False
    return {'id': row['id'], 'name': row['name'], 'email': row['email'], 'role': row['role'],
            'role_label': C.ROLES.get(row['role'], row['role']),
            'department': dept, 'assigned_departments': depts, 'facility_access': fac,
            'must_change_password': bool(row['must_change_password']), 'token_version': row['token_version']}


# --------------------------------------------------------------------------- helpers
def jerr(message, status=400):
    return JSONResponse({'detail': message}, status_code=status)


async def read_json(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise workflow.WorkflowError('Request body must be valid JSON.', 400)
    if not isinstance(data, dict):
        raise workflow.WorkflowError('Request body must be a JSON object.', 400)
    return data


PASSWORD_CHANGE_OK = ('/api/auth/me', '/api/auth/logout', '/api/auth/change-password', '/api/meta')


def authenticate(request: Request, *roles):
    token = request.cookies.get(C.COOKIE_NAME)
    if not token:
        raise security.AuthError('Please log in to continue.')
    uid, version = security.read_token(token)
    con = db()
    try:
        row = con.execute('SELECT * FROM users WHERE id=? AND active=1', (uid,)).fetchone()
    finally:
        con.close()
    if not row:
        raise security.AuthError('Account is unavailable. Please contact an administrator.')
    if (row['token_version'] or 0) != version:
        raise security.AuthError('Your session is no longer valid. Please log in again.')
    user = public_user(row)
    if user['must_change_password'] and request.url.path not in PASSWORD_CHANGE_OK:
        raise security.AuthError('You must change your temporary password before continuing.', 403)
    if roles and user['role'] not in roles:
        raise security.AuthError('You do not have permission to perform this action.', 403)
    return user


def with_db(fn):
    """Run fn(con) with a connection that is always closed."""
    con = db()
    try:
        return fn(con)
    finally:
        con.close()


def set_session(response: Response, uid: str, version: int = 0):
    response.set_cookie(C.COOKIE_NAME, security.make_token(uid, version), max_age=C.SESSION_MAX_AGE, httponly=True,
                        secure=C.cookie_secure(), samesite='strict', path='/')


# --------------------------------------------------------------------------- public routes
async def home(request):
    return FileResponse(C.STATIC_DIR / 'index.html', headers={'Cache-Control': 'no-cache'})


async def health(request):
    return JSONResponse({'status': 'ok', 'app': 'Healthcare Quality & Patient Safety CAPA Assistant'})


async def meta(request):
    return JSONResponse({'roles': C.ROLES, 'self_signup_roles': list(C.SELF_SIGNUP_ROLES), 'categories': C.CATEGORIES,
                         'severities': C.SEVERITIES, 'statuses': C.STATUSES, 'departments': C.DEPARTMENTS,
                         'confidence_threshold': C.CONFIDENCE_THRESHOLD})


async def model_info(request):
    authenticate(request)
    return JSONResponse(await run_in_threadpool(ml.model_info, True))


async def estimate_preview(request):
    authenticate(request)
    data = await read_json(request)
    try:
        est = finance.estimate(data.get('quantity_affected'), data.get('rework_cost_per_unit'),
                               data.get('downtime_hours'), data.get('downtime_cost_per_hour'))
    except finance.FinanceInputError as exc:
        return jerr(str(exc))
    return JSONResponse(est)


# --------------------------------------------------------------------------- auth
async def signup(request):
    data = await read_json(request)
    role = data.get('account_type') or 'hospital_staff'
    if role not in C.SELF_SIGNUP_ROLES:
        return jerr('Only Hospital Staff and Safety Auditor accounts can be self-registered. '
                    'Other roles are assigned by an administrator.', 403)
    dept = str(data.get('department') or '').strip()
    try:
        uid = await run_in_threadpool(create_user, data.get('name'), data.get('email'),
                                      str(data.get('password') or ''), role, dept)
    except UserError as exc:
        return jerr(exc.message, exc.status)
    row = with_db(lambda con: con.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone())
    resp = JSONResponse({'user': _pub(row)}, status_code=201)
    set_session(resp, uid, row['token_version'] or 0)
    return resp


async def login(request):
    data = await read_json(request)
    email = str(data.get('email') or '').strip().lower()
    password = str(data.get('password') or '')
    key = f'{email}|{request.client.host if request.client else "?"}'
    if security.throttle.blocked(key):
        return jerr('Too many failed attempts. Try again in a few minutes.', 429)
    row = with_db(lambda con: con.execute('SELECT * FROM users WHERE email=? AND active=1', (email,)).fetchone())
    if row:
        ok = await run_in_threadpool(security.verify_password, password, row['password_hash'])
    else:
        await run_in_threadpool(security.dummy_verify, password)   # equalise timing for unknown accounts
        ok = False
    if not ok:
        security.throttle.record_failure(key)
        return jerr('Incorrect email or password.', 401)
    security.throttle.clear(key)
    resp = JSONResponse({'user': _pub(row)})
    set_session(resp, row['id'], row['token_version'] or 0)
    return resp


async def logout(request):
    resp = JSONResponse({'message': 'Logged out successfully.'})
    resp.delete_cookie(C.COOKIE_NAME, path='/')
    return resp


def _pub(row):
    u = public_user(row)
    u.pop('token_version', None)
    return u


async def me(request):
    u = authenticate(request)
    u.pop('token_version', None)
    return JSONResponse({'user': u})



# --------------------------------------------------------------------------- recovery & password
def _client(request):
    return request.client.host if request.client else '?'


async def recovery_options(request):
    return JSONResponse(recovery.options())


async def recovery_questions(request):
    data = await read_json(request)
    ip = _client(request)
    if security.recovery_ip_throttle.blocked(ip):
        return jerr(recovery.LOCKED, 429)
    security.recovery_ip_throttle.record_failure(ip)  # counts every lookup to slow enumeration
    qs = with_db(lambda con: recovery.get_questions(con, str(data.get('email') or '')))
    return JSONResponse({'questions': qs})


async def recovery_reset(request):
    data = await read_json(request)
    ip = _client(request)
    if security.recovery_ip_throttle.blocked(ip):
        return jerr(recovery.LOCKED, 429)
    security.recovery_ip_throttle.record_failure(ip)

    def run(con):
        recovery.reset_with_answers(con, str(data.get('email') or ''), data.get('answers'),
                                    str(data.get('new_password') or ''), str(data.get('confirm_password') or ''))
    try:
        await run_in_threadpool(with_db, run)
    except recovery.RecoveryError as exc:
        return jerr(exc.message, exc.status)
    return JSONResponse({'message': 'Password updated. Please log in with your new password.'})


async def recovery_status(request):
    user = authenticate(request)
    return JSONResponse(with_db(lambda con: recovery.status(con, user)))


async def recovery_setup(request):
    user = authenticate(request)
    data = await read_json(request)
    try:
        await run_in_threadpool(with_db, lambda con: recovery.setup(con, user, data.get('current_password'), data.get('questions')))
    except recovery.RecoveryError as exc:
        return jerr(exc.message, exc.status)
    return JSONResponse({'message': 'Recovery questions saved.'})


async def change_password(request):
    user = authenticate(request)
    data = await read_json(request)
    try:
        version = await run_in_threadpool(with_db, lambda con: recovery.change_password(
            con, user, data.get('current_password'), str(data.get('new_password') or ''), str(data.get('confirm_password') or '')))
    except recovery.RecoveryError as exc:
        return jerr(exc.message, exc.status)
    resp = JSONResponse({'message': 'Password changed. Other sessions have been signed out.'})
    set_session(resp, user['id'], version)  # keep THIS session alive with the new version
    return resp


async def admin_reset_password(request):
    admin = authenticate(request, 'admin')
    try:
        temp = await run_in_threadpool(with_db, lambda con: recovery.admin_reset(con, admin, request.path_params['uid']))
    except recovery.RecoveryError as exc:
        return jerr(exc.message, exc.status)
    return JSONResponse({'temporary_password': temp, 'note': 'Shown once. The user must change it at next login.'})

# --------------------------------------------------------------------------- admin
async def admin_users(request):
    authenticate(request, 'admin')
    if request.method == 'POST':
        data = await read_json(request)
        role = data.get('role')
        if role == 'admin' or role not in C.ROLES:
            return jerr('Choose a non-administrator role. Create administrators with create_admin.py.')
        try:
            uid = await run_in_threadpool(
                create_user, data.get('name'), data.get('email'), str(data.get('password') or ''),
                role, data.get('department', ''), data.get('assigned_departments'), bool(data.get('facility_access', False))
            )
        except UserError as exc:
            return jerr(exc.message, exc.status)
        return JSONResponse({'id': uid}, status_code=201)
    rows = with_db(lambda con: con.execute('SELECT id,name,email,role,active,department,assigned_departments,facility_access,recovery_q1,created_at FROM users ORDER BY created_at DESC').fetchall())
    out = []
    for r in rows:
        try:
            depts = json.loads(r['assigned_departments'] or '[]')
        except (ValueError, TypeError):
            depts = []
        out.append({
            'id': r['id'], 'name': r['name'], 'email': r['email'], 'role': r['role'],
            'role_label': C.ROLES.get(r['role'], r['role']), 'active': r['active'],
            'department': r['department'] or '', 'assigned_departments': depts,
            'facility_access': bool(r['facility_access']), 'recovery_configured': bool(r['recovery_q1']),
            'created_at': r['created_at'],
        })
    return JSONResponse(out)


async def admin_update_user(request):
    admin = authenticate(request, 'admin')
    uid = request.path_params['uid']
    data = await read_json(request)
    role, active = data.get('role'), data.get('active', True)
    if role not in C.ROLES or role == 'admin':
        return jerr('Invalid assignable role.')
    if not isinstance(active, bool):
        return jerr('Active must be true or false.')

    def run(con):
        target = con.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
        if not target:
            return jerr('User not found.', 404)
        if target['role'] == 'admin':
            return jerr('Administrator accounts cannot be changed here.', 400)
        try:
            dept, depts = _normalise_departments(
                data.get('department', target['department'] or ''),
                data.get('assigned_departments') if 'assigned_departments' in data else json.loads(target['assigned_departments'] or '[]'),
            )
        except UserError as exc:
            return jerr(exc.message, exc.status)
        fac = int(bool(data.get('facility_access'))) if 'facility_access' in data else (target['facility_access'] or 0)
        con.execute('UPDATE users SET role=?, active=?, department=?, assigned_departments=?, facility_access=? WHERE id=?',
                    (role, int(active), dept, json.dumps(depts), fac, uid))
        con.execute('INSERT INTO activity (ticket_id,at,actor_id,actor_name,actor_role,event,detail) VALUES (?,?,?,?,?,?,?)',
                    ('-', now(), admin['id'], admin['name'], 'admin', 'User account updated',
                     f'{target["email"]}: role {target["role"]} -> {role}, active {bool(target["active"])} -> {active}, dept={dept or "none"}, facility={bool(fac)}'))
        con.commit()
        return JSONResponse({'message': 'User account updated.'})
    return with_db(run)


async def admin_audit(request):
    authenticate(request, 'admin')
    return JSONResponse(with_db(lambda con: workflow.audit_log(con, 300)))


async def assignable_users(request):
    authenticate(request, 'quality_officer', 'department_manager', 'admin', 'safety_auditor')
    rows = with_db(lambda con: con.execute("SELECT id,name,role,department FROM users WHERE active=1 AND role!='admin' ORDER BY name").fetchall())
    return JSONResponse([{'id': r['id'], 'name': r['name'], 'role': r['role'], 'role_label': C.ROLES[r['role']],
                          'department': r['department'] or ''} for r in rows])


# --------------------------------------------------------------------------- incidents
async def _read_incident_payload(request: Request):
    ctype = request.headers.get('content-type', '')
    image_name = ''
    if ctype.startswith('application/json'):
        data = await read_json(request)
    else:
        form = await request.form()
        data = {k: v for k, v in form.items() if isinstance(v, str)}
        upload = form.get('image')
        if upload is not None and not isinstance(upload, str) and getattr(upload, 'filename', ''):
            content = await upload.read(C.MAX_IMAGE_BYTES + 1)
            try:
                image_name = await run_in_threadpool(images.store, content)
            except images.ImageError as exc:
                raise workflow.WorkflowError(str(exc), 400)
    return data, image_name


async def incident_preview(request):
    authenticate(request, *C.REPORTER_ROLES)
    data = await read_json(request)
    return JSONResponse(with_db(lambda con: workflow.preview_analysis(con, data)))


async def incidents(request):
    user = authenticate(request)
    if request.method == 'GET':
        qp = request.query_params
        rows = with_db(lambda con: workflow.list_incidents(con, user, qp.get('status', ''), qp.get('severity', ''),
                                                          qp.get('category', ''), qp.get('department', ''),
                                                          qp.get('q', '').strip(),
                                                          qp.get('limit', 200) if str(qp.get('limit', '200')).isdigit() else 200))
        return JSONResponse(rows)
    if user['role'] not in C.REPORTER_ROLES:
        return jerr('You do not have permission to perform this action.', 403)
    data, image_name = await _read_incident_payload(request)
    try:
        result = with_db(lambda con: workflow.create_incident(con, user, data, image_name))
    except workflow.WorkflowError:
        if image_name:
            (C.upload_dir() / image_name).unlink(missing_ok=True)
        raise
    return JSONResponse(result, status_code=201)


async def incident_detail(request):
    user = authenticate(request)
    tid = request.path_params['tid']
    if request.method == 'GET':
        return JSONResponse(with_db(lambda con: workflow.detail(con, user, tid)))
    data, image_name = await _read_incident_payload(request)
    try:
        result = with_db(lambda con: workflow.edit_incident(con, user, tid, data, image_name))
    except workflow.WorkflowError:
        if image_name:
            (C.upload_dir() / image_name).unlink(missing_ok=True)
        raise
    return JSONResponse(result)


async def incident_image(request):
    user = authenticate(request)
    tid = request.path_params['tid']

    def run(con):
        row = workflow.get_visible_row(con, user, tid)
        return row['image_path']
    stored = with_db(run)
    if not stored:
        return jerr('No image attached.', 404)
    name = Path(stored).name  # legacy rows stored '/uploads/<name>'
    path = (C.upload_dir() / name)
    if path.parent != C.upload_dir() or not path.is_file():
        return jerr('Image not found.', 404)
    return FileResponse(path, headers={'Cache-Control': 'private, max-age=300', 'Content-Disposition': 'inline'})


async def incident_evidence(request):
    user = authenticate(request)
    tid = request.path_params['tid']
    if request.method == 'GET':
        eid = request.path_params['eid']
        def run(con):
            workflow.get_visible_row(con, user, tid)
            return con.execute('SELECT file_path FROM evidence WHERE id=? AND ticket_id=?', (eid, tid)).fetchone()
        row = with_db(run)
        if not row or not row['file_path']:
            return jerr('Evidence not found.', 404)
        name = Path(row['file_path']).name
        path = C.upload_dir() / name
        if path.parent != C.upload_dir() or not path.is_file():
            return jerr('Evidence file not found.', 404)
        return FileResponse(path, headers={'Cache-Control': 'private, max-age=300', 'Content-Disposition': 'inline'})
    form = await request.form()
    stage = str(form.get('stage') or 'investigation').strip()
    caption = str(form.get('caption') or '')
    action_id = str(form.get('action_id') or '').strip() or None
    upload = form.get('image')
    if upload is None or isinstance(upload, str) or not getattr(upload, 'filename', ''):
        return jerr('Select an image file to upload.', 400)
    content = await upload.read(C.MAX_IMAGE_BYTES + 1)
    try:
        image_name = await run_in_threadpool(images.store, content)
    except images.ImageError as exc:
        return jerr(str(exc), 400)
    try:
        res = with_db(lambda con: workflow.add_evidence(con, user, tid, stage, image_name, getattr(upload, 'filename', ''), caption, action_id))
    except workflow.WorkflowError:
        (C.upload_dir() / image_name).unlink(missing_ok=True)
        raise
    return JSONResponse(res, status_code=201)


async def incident_action(request):
    """POST /api/incidents/{tid}/{op} — lifecycle operations."""
    tid, op = request.path_params['tid'], request.path_params['op']
    user = authenticate(request)
    data = await read_json(request)
    ops = {
        'provide-info': lambda con: workflow.provide_info(con, user, tid, data.get('note')),
        'request-info': lambda con: workflow.request_info(con, user, tid, data.get('note')),
        'assign-investigator': lambda con: workflow.assign_investigator(con, user, tid, data.get('investigator_id')),
        'start-investigation': lambda con: workflow.start_investigation(con, user, tid),
        'submit-for-quality-review': lambda con: workflow.submit_for_quality_review(con, user, tid),
        'review-investigation': lambda con: workflow.review_investigation(con, user, tid, data.get('decision'), data.get('note', '')),
        'submit-for-approval': lambda con: workflow.submit_for_approval(con, user, tid),
        'manager-decision': lambda con: workflow.manager_decision(con, user, tid, data.get('decision'), data.get('note')),
        'verification-plan': lambda con: workflow.create_verification_plan(con, user, tid, data.get('criteria', []), data.get('due_date')),
        'verification': lambda con: workflow.record_verification(con, user, tid, data.get('outcome'), data.get('note'), data.get('evidence', ''), data.get('criteria_results')),
        'closure-decision': lambda con: workflow.closure_decision(con, user, tid, data.get('decision'), data.get('note')),
        'share': lambda con: workflow.share_incident(con, user, tid, data.get('user_id', ''), data.get('department', ''), data.get('note', '')),
        'cancel': lambda con: workflow.cancel_incident(con, user, tid, data.get('reason')),
        'resolve': lambda con: workflow.resolve_incident(con, user, tid, data.get('note')),
        'reopen': lambda con: workflow.reopen_incident(con, user, tid, data.get('reason')),
        'actions': lambda con: workflow.add_action(con, user, tid, data),
    }
    if op not in ops:
        return jerr('Unknown operation.', 404)
    result = with_db(ops[op])
    out = {'ok': True}
    if isinstance(result, dict):
        out.update(result)
    elif isinstance(result, str):
        out['status'] = result
    return JSONResponse(out, status_code=201 if op in ('actions', 'verification-plan') else 200)


async def incident_investigation(request):
    user = authenticate(request)
    data = await read_json(request)
    with_db(lambda con: workflow.save_investigation(con, user, request.path_params['tid'], data))
    return JSONResponse({'ok': True})


async def incident_action_item(request):
    user = authenticate(request)
    tid, aid = request.path_params['tid'], request.path_params['aid']
    if request.method == 'DELETE':
        with_db(lambda con: workflow.delete_action(con, user, tid, aid))
        return JSONResponse({'ok': True})
    data = await read_json(request)
    status = with_db(lambda con: workflow.update_action(con, user, tid, aid, data.get('status'), data.get('note', '')))
    return JSONResponse({'ok': True, 'incident_status': status})


async def my_actions(request):
    user = authenticate(request)
    return JSONResponse(with_db(lambda con: workflow.my_actions(con, user)))


async def dashboard(request):
    user = authenticate(request)
    return JSONResponse(with_db(lambda con: workflow.dashboard(con, user)))


# --------------------------------------------------------------------------- middleware & errors
class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            try:
                if int(request.headers.get('content-length', '0')) > C.MAX_REQUEST_BYTES:
                    return jerr('Request is too large.', 413)
            except ValueError:
                return jerr('Invalid Content-Length.', 400)
            origin = request.headers.get('origin')
            if origin and origin.split('://', 1)[-1] != request.headers.get('host', ''):
                return jerr('Cross-origin request blocked.', 403)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; "
                                                       "script-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if request.url.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response


async def on_workflow_error(request, exc):
    return jerr(exc.message, exc.status)


async def on_auth_error(request, exc):
    return jerr(exc.message, exc.status)


async def on_unexpected(request, exc):
    log.exception('Unhandled error on %s', request.url.path)
    return jerr('An unexpected server error occurred.', 500)


@asynccontextmanager
async def lifespan(app):
    con = db()  # creates / migrates the schema
    try:
        email = os.getenv('CAPA_ADMIN_EMAIL', '').strip().lower()
        password = os.getenv('CAPA_ADMIN_PASSWORD', '')
        if email and password and not con.execute('SELECT 1 FROM users WHERE email=?', (email,)).fetchone():
            create_user('System Administrator', email, password, 'admin')
    finally:
        con.close()
    yield


routes = [
    Route('/', home),
    Route('/api/health', health),
    Route('/api/meta', meta),
    Route('/api/model', model_info),
    Route('/api/finance/estimate', estimate_preview, methods=['POST']),
    Route('/api/auth/signup', signup, methods=['POST']),
    Route('/api/auth/login', login, methods=['POST']),
    Route('/api/auth/logout', logout, methods=['POST']),
    Route('/api/auth/me', me),
    Route('/api/auth/recovery/options', recovery_options),
    Route('/api/auth/recovery/questions', recovery_questions, methods=['POST']),
    Route('/api/auth/recovery/reset', recovery_reset, methods=['POST']),
    Route('/api/auth/recovery/status', recovery_status),
    Route('/api/auth/recovery/setup', recovery_setup, methods=['POST']),
    Route('/api/auth/change-password', change_password, methods=['POST']),
    Route('/api/admin/users', admin_users, methods=['GET', 'POST']),
    Route('/api/admin/users/{uid}', admin_update_user, methods=['PATCH']),
    Route('/api/admin/users/{uid}/reset-password', admin_reset_password, methods=['POST']),
    Route('/api/admin/audit', admin_audit),
    Route('/api/users/assignable', assignable_users),
    Route('/api/dashboard', dashboard),
    Route('/api/actions/mine', my_actions),
    Route('/api/incidents', incidents, methods=['GET', 'POST']),
    Route('/api/incidents/preview', incident_preview, methods=['POST']),
    Route('/api/incidents/{tid}', incident_detail, methods=['GET', 'PUT', 'PATCH']),
    Route('/api/incidents/{tid}/image', incident_image),
    Route('/api/incidents/{tid}/evidence', incident_evidence, methods=['POST']),
    Route('/api/incidents/{tid}/evidence/{eid}', incident_evidence, methods=['GET']),
    Route('/api/incidents/{tid}/investigation', incident_investigation, methods=['PUT']),
    Route('/api/incidents/{tid}/actions/{aid}', incident_action_item, methods=['PATCH', 'DELETE']),
    Route('/api/incidents/{tid}/{op}', incident_action, methods=['POST']),
    Mount('/static', StaticFiles(directory=C.STATIC_DIR), name='static'),
]

app = Starlette(routes=routes, lifespan=lifespan,
                exception_handlers={workflow.WorkflowError: on_workflow_error, security.AuthError: on_auth_error,
                                    Exception: on_unexpected})
app.add_middleware(SecurityMiddleware)

