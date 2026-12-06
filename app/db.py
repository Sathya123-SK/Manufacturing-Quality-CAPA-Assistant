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

SCHEMA_VERSION = 2
_init_lock = threading.Lock()
_initialised = set()

ROLE_MAP = {'quality_controller': 'quality_officer', 'manager': 'department_manager', 'financial_advisor': 'department_manager',
            'customer': 'hospital_staff', 'inspector': 'safety_auditor'}
STATUS_MAP = {'Submitted - Awaiting Quality Review': C.S_SUBMITTED,
              'Reviewed - Awaiting Manager Decision': C.S_PENDING_APPROVAL,
              'Approved - Action to Implement': C.S_APPROVED,
              'Rejected - Rework Required': C.S_REJECTED,
              'More Information Required': C.S_MORE_INFO}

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
    'reopen_count': 'INTEGER NOT NULL DEFAULT 0', 'updated_at': 'TEXT', 'closed_at': 'TEXT',
    'legacy_defect': 'TEXT', 'info_request': 'TEXT',
}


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


def init_db(path):
    legacy = C.ROOT / 'quality.db'
    if not path.exists() and legacy.exists() and path == C.ROOT / 'data' / 'capa.db':
        shutil.copy2(legacy, path)  # copy, never move: the original file stays untouched
    con = _connect(path)
    try:
        version = con.execute('PRAGMA user_version').fetchone()[0]
        has_data = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tickets'").fetchone() is not None
        if has_data and version < SCHEMA_VERSION:
            has_rows = con.execute('SELECT COUNT(*) FROM tickets').fetchone()[0] > 0
            bak = path.with_name(path.name + f'.pre-v{SCHEMA_VERSION}.bak')
            if has_rows and not bak.exists():
                con.commit()
                shutil.copy2(path, bak)
        con.execute('''CREATE TABLE IF NOT EXISTS tickets (
          id TEXT PRIMARY KEY, created_at TEXT, reporter TEXT, product TEXT, batch TEXT, machine TEXT,
          description TEXT, defect TEXT, confidence REAL, severity TEXT, image_path TEXT,
          similar_cases TEXT, recommendations TEXT, status TEXT, qc_note TEXT,
          estimated_cost REAL, finance_note TEXT, manager_note TEXT)''')
        con.execute('''CREATE TABLE IF NOT EXISTS users (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
          password_hash TEXT NOT NULL, role TEXT NOT NULL,
          active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)''')
        cols = {r['name'] for r in con.execute('PRAGMA table_info(tickets)')}
        for name, definition in TICKET_COLUMNS.items():
            if name not in cols:
                con.execute(f'ALTER TABLE tickets ADD COLUMN {name} {definition}')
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
        con.execute('CREATE INDEX IF NOT EXISTS idx_actions_ticket ON actions(ticket_id)')
        con.execute('CREATE INDEX IF NOT EXISTS idx_activity_ticket ON activity(ticket_id)')
        con.execute('CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status)')
        if version < SCHEMA_VERSION:
            _migrate_legacy(con)
            con.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
        con.commit()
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
