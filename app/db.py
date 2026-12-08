"""SQLite access, schema creation and safe, additive, idempotent migrations.

The legacy `tickets` table (manufacturing app) is kept and extended, never dropped, so existing
records survive. Legacy roles and statuses are mapped to the healthcare vocabulary exactly once
(PRAGMA user_version). A one-time file backup is written before the first migration of a
database that already holds data.
"""
import shutil
import sqlite3
import threading
from datetime import datetime, timezone

from . import config as C

SCHEMA_VERSION = 5
_init_lock = threading.Lock()
_initialised = set()

ROLE_MAP = {'quality_controller': 'quality_officer', 'manager': 'department_manager', 'financial_advisor': 'department_manager',
            'customer': 'hospital_staff', 'inspector': 'safety_auditor'}
STATUS_MAP = {'Submitted - Awaiting Quality Review': C.S_SUBMITTED,
              'Reviewed - Awaiting Manager Decision': C.S_PENDING_APPROVAL,
              'Approved - Action to Implement': C.S_APPROVED,
              'Rejected - Rework Required': C.S_REJECTED,
              'More Information Required': C.S_MORE_INFO}

USER_COLUMNS = {
    'recovery_q1': 'TEXT', 'recovery_a1_hash': 'TEXT', 'recovery_q2': 'TEXT', 'recovery_a2_hash': 'TEXT',
    'recovery_set_at': 'TEXT', 'recovery_failures': 'INTEGER NOT NULL DEFAULT 0', 'recovery_locked_until': 'TEXT',
    'token_version': 'INTEGER NOT NULL DEFAULT 0', 'must_change_password': 'INTEGER NOT NULL DEFAULT 0',
    'department': "TEXT NOT NULL DEFAULT ''", 'assigned_departments': "TEXT NOT NULL DEFAULT '[]'",
    'facility_access': 'INTEGER NOT NULL DEFAULT 0',
}

TICKET_COLUMNS = {  # added to legacy table if missing
    'created_by': 'TEXT', 'source_type': "TEXT NOT NULL DEFAULT 'staff_report'",
    'finance_requested': 'INTEGER NOT NULL DEFAULT 0', 'inspection_result': 'TEXT',
    'quantity_affected': 'REAL NOT NULL DEFAULT 0', 'rework_cost_per_unit': 'REAL NOT NULL DEFAULT 0',
    'downtime_hours': 'REAL NOT NULL DEFAULT 0', 'downtime_cost_per_hour': 'REAL NOT NULL DEFAULT 0',
    'estimated_rework_cost': 'REAL', 'estimated_downtime_cost': 'REAL', 'financial_estimate_json': 'TEXT',
    'equipment_line': 'TEXT',
    # healthcare additions
    'title': 'TEXT', 'department': 'TEXT', 'location': 'TEXT', 'occurred_on': 'TEXT',
    'category': "TEXT NOT NULL DEFAULT 'other'", 'category_confirmed': 'INTEGER NOT NULL DEFAULT 0',
    'low_confidence': 'INTEGER NOT NULL DEFAULT 0', 'classification_json': 'TEXT',
    'severity_reasons': 'TEXT', 'severity_overridden': 'INTEGER NOT NULL DEFAULT 0',
    'investigator_id': 'TEXT', 'investigator_name': 'TEXT',
    'root_cause': 'TEXT', 'findings': 'TEXT', 'containment': 'TEXT',
    'contributing_factors': 'TEXT', 'investigation_conclusion': 'TEXT',
    'correction_note': 'TEXT', 'investigation_accepted': 'INTEGER NOT NULL DEFAULT 0',
    'investigation_submitted_at': 'TEXT',
    'reopen_count': 'INTEGER NOT NULL DEFAULT 0', 'updated_at': 'TEXT', 'closed_at': 'TEXT',
    'legacy_defect': 'TEXT', 'info_request': 'TEXT',
    'cancel_reason': 'TEXT', 'cancelled_by': 'TEXT', 'cancelled_at': 'TEXT',
    'resolution_note': 'TEXT', 'resolved_by': 'TEXT', 'resolved_at': 'TEXT',
}

ACTION_COLUMNS = {
    'progress_note': 'TEXT',
    'updated_at': 'TEXT',
    'overdue_logged_at': 'TEXT',
    'escalated_at': 'TEXT',
}

VERIFICATION_COLUMNS = {
    'plan_id': 'TEXT',
    'criteria_results': 'TEXT',
    'due_date': 'TEXT',
}

VERIFICATION_PLAN_COLUMNS = {}



def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _connect(path):
    con = sqlite3.connect(path, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    return con


def db() -> sqlite3.Connection:
    path = C.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = str(path)
    if key not in _initialised:
        with _init_lock:
            if key not in _initialised:
                init_db(path)
                _initialised.add(key)
    return _connect(path)


def reset_init_cache():
    _initialised.clear()


def _count(con, table):
    try:
        return con.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def _apply_schema(con):
    """Create / upgrade every table. Additive and idempotent."""
    version = con.execute('PRAGMA user_version').fetchone()[0]
    con.execute('''CREATE TABLE IF NOT EXISTS tickets (
      id TEXT PRIMARY KEY, created_at TEXT, reporter TEXT, product TEXT, batch TEXT, machine TEXT,
      description TEXT, defect TEXT, confidence REAL, severity TEXT, image_path TEXT,
      similar_cases TEXT, recommendations TEXT, status TEXT, qc_note TEXT,
      estimated_cost REAL, finance_note TEXT, manager_note TEXT)''')
    con.execute('''CREATE TABLE IF NOT EXISTS users (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL, role TEXT NOT NULL,
      active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)''')
    con.execute('''CREATE TABLE IF NOT EXISTS actions (
      id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES tickets(id), kind TEXT NOT NULL,
      description TEXT NOT NULL, owner_id TEXT, owner_name TEXT, due_date TEXT,
      status TEXT NOT NULL DEFAULT 'Assigned', cycle INTEGER NOT NULL DEFAULT 0,
      completion_note TEXT, created_at TEXT NOT NULL, created_by TEXT, completed_at TEXT)''')
    con.execute('''CREATE TABLE IF NOT EXISTS activity (
      id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT NOT NULL, at TEXT NOT NULL,
      actor_id TEXT, actor_name TEXT, actor_role TEXT, event TEXT NOT NULL, detail TEXT)''')
    con.execute('''CREATE TABLE IF NOT EXISTS verifications (
      id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES tickets(id), cycle INTEGER NOT NULL DEFAULT 0,
      outcome TEXT NOT NULL, note TEXT, evidence TEXT, verifier_id TEXT, verifier_name TEXT,
      created_at TEXT NOT NULL, decision TEXT, decided_by TEXT, decided_at TEXT, decision_note TEXT)''')
    for table, cols in (('tickets', TICKET_COLUMNS), ('users', USER_COLUMNS), ('actions', ACTION_COLUMNS),
                        ('verifications', VERIFICATION_COLUMNS)):
        have = {r['name'] for r in con.execute(f'PRAGMA table_info({table})')}
        for name, definition in cols.items():
            if name not in have:
                con.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
    con.execute('''CREATE TABLE IF NOT EXISTS evidence (
      id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES tickets(id), action_id TEXT,
      stage TEXT NOT NULL, file_path TEXT NOT NULL, original_name TEXT, caption TEXT,
      uploaded_by TEXT, uploaded_by_name TEXT, created_at TEXT NOT NULL)''')
    con.execute('''CREATE TABLE IF NOT EXISTS incident_shares (
      id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES tickets(id), user_id TEXT,
      department TEXT, shared_by TEXT, shared_by_name TEXT, note TEXT, created_at TEXT NOT NULL)''')
    con.execute('''CREATE TABLE IF NOT EXISTS verification_plans (
      id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES tickets(id), cycle INTEGER NOT NULL DEFAULT 0,
      criteria TEXT NOT NULL DEFAULT '[]', due_date TEXT, status TEXT NOT NULL DEFAULT 'Open',
      created_by TEXT, created_by_name TEXT, created_at TEXT NOT NULL,
      completed_at TEXT, auto_created INTEGER NOT NULL DEFAULT 0, overdue_logged_at TEXT)''')
    con.execute('CREATE INDEX IF NOT EXISTS idx_actions_ticket ON actions(ticket_id)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_activity_ticket ON activity(ticket_id)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_evidence_ticket ON evidence(ticket_id)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_shares_ticket ON incident_shares(ticket_id)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_shares_user ON incident_shares(user_id)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_verification_plans_ticket ON verification_plans(ticket_id)')
    if version < 2:
        _migrate_legacy(con)
    if version < SCHEMA_VERSION:
        con.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
    con.commit()


def _dry_run(path):
    """Run the migration on a throw-away COPY first; refuse to touch the real file if anything is lost."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        copy = shutil.copy2(path, f'{tmp}/copy.db')
        con = _connect(copy)
        try:
            before = {t: _count(con, t) for t in ('users', 'tickets', 'actions', 'activity', 'verifications')}
            # verification_plans is new in v5 and intentionally excluded from the before/after row-count
            # guard: it does not exist in older databases, so it would always show 0 -> N and falsely
            # look like "rows appeared from nowhere" instead of "a new empty table was added".
            _apply_schema(con)
            after = {t: _count(con, t) for t in before}
            ok = con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        finally:
            con.close()
    if not ok or before != after:
        raise RuntimeError(f'Migration dry run on a copy failed (before={before}, after={after}); original untouched.')


def init_db(path):
    legacy = C.ROOT / 'quality.db'
    if not path.exists() and legacy.exists() and path == C.ROOT / 'data' / 'capa.db':
        shutil.copy2(legacy, path)  # copy, never move: the original file stays untouched
    if path.exists() and path.stat().st_size > 0:
        con = _connect(path)
        try:
            version = con.execute('PRAGMA user_version').fetchone()[0]
            has_data = _count(con, 'tickets') + _count(con, 'users') > 0
        finally:
            con.close()
        if version < SCHEMA_VERSION and has_data:
            bak = path.with_name(path.name + f'.pre-v{SCHEMA_VERSION}.bak')
            if not bak.exists():
                shutil.copy2(path, bak)          # 1. backup
            _dry_run(path)                       # 2. rehearse on a copy
    con = _connect(path)                         # 3. real migration
    try:
        _apply_schema(con)
    finally:
        con.close()


def _migrate_legacy(con):
    for old, new in ROLE_MAP.items():
        con.execute('UPDATE users SET role=? WHERE role=?', (new, old))
    for old, new in STATUS_MAP.items():
        con.execute('UPDATE tickets SET status=? WHERE status=?', (new, old))
    # Legacy manufacturing rows: keep the old defect label, map to the neutral healthcare category.
    legacy_rows = con.execute("SELECT id, defect FROM tickets WHERE legacy_defect IS NULL AND defect IN "
                              "('Crack','Dimensional','Surface','Electrical','Contamination')").fetchall()
    for r in legacy_rows:
        con.execute("UPDATE tickets SET legacy_defect=?, category='other', title=COALESCE(title, product) WHERE id=?",
                    (r['defect'], r['id']))
    con.execute("UPDATE tickets SET title=COALESCE(title, product, 'Legacy record') WHERE title IS NULL")
    con.execute("UPDATE tickets SET updated_at=COALESCE(updated_at, created_at) WHERE updated_at IS NULL")
    con.execute("UPDATE tickets SET source_type='legacy_manufacturing' WHERE source_type IN ('customer_complaint','inspection_defect','quality_team_entry')")


def log_activity(con, ticket_id, user, event, detail=''):
    con.execute('INSERT INTO activity (ticket_id,at,actor_id,actor_name,actor_role,event,detail) VALUES (?,?,?,?,?,?,?)',
                (ticket_id, now(), user.get('id') if user else None, user.get('name') if user else 'System',
                 user.get('role') if user else 'system', event, detail))
