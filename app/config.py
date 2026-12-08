"""Configuration, constants and shared vocabularies.

Paths and secrets are read from the environment at call time so tests can point the
application at temporary locations without reloading modules.
"""
from pathlib import Path
import os
import secrets

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / 'app' / 'static'

COOKIE_NAME = 'capa_session'
SESSION_MAX_AGE = 60 * 60 * 8

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
MAX_REQUEST_BYTES = 8 * 1024 * 1024

ROLES = {
    'hospital_staff': 'Hospital Staff',
    'safety_auditor': 'Safety Auditor',
    'quality_officer': 'Quality Officer',
    'department_manager': 'Department Manager',
    'admin': 'Administrator',
}
# Roles that anybody may choose when self-registering. Privileged roles are admin-assigned.
SELF_SIGNUP_ROLES = ('hospital_staff', 'safety_auditor')
REPORTER_ROLES = ('hospital_staff', 'safety_auditor', 'quality_officer')
FULL_VISIBILITY_ROLES = ('quality_officer', 'admin')
DEPARTMENT_SCOPED_ROLES = ('safety_auditor', 'department_manager')

CATEGORIES = {
    'infection_control': 'Infection prevention and control observations',
    'equipment_safety': 'Medical equipment safety incidents',
    'medication_storage': 'Medication storage and handling deviations',
    'patient_identification': 'Patient identification process deviations',
    'sterilisation': 'Sterilisation process deviations',
    'documentation': 'Documentation and recordkeeping issues',
    'facility_hazard': 'Healthcare facility safety hazards',
    'administrative': 'Administrative quality deviations',
    'other': 'Other operational safety incidents',
}

SEVERITIES = ['Low', 'Medium', 'High', 'Critical']

# Workflow statuses
S_SUBMITTED = 'Submitted'
S_MORE_INFO = 'More Information Required'
S_INVESTIGATING = 'Under Investigation'
S_PENDING_QUALITY_REVIEW = 'Pending Quality Review'
S_CORRECTION_REQUIRED = 'Correction Required'
S_PENDING_APPROVAL = 'Pending Manager Approval'
S_REJECTED = 'Rejected - Revision Required'
S_APPROVED = 'Approved - Actions In Progress'
S_AWAIT_VERIFY = 'Awaiting Effectiveness Verification'
S_PENDING_CLOSURE = 'Pending Closure Acceptance'
S_RESOLVED = 'Resolved'
S_CLOSED = 'Closed'
S_REOPENED = 'Reopened - Investigation Required'
S_CANCELLED = 'Cancelled'
STATUSES = [
    S_SUBMITTED, S_MORE_INFO, S_INVESTIGATING, S_PENDING_QUALITY_REVIEW,
    S_CORRECTION_REQUIRED, S_PENDING_APPROVAL, S_REJECTED, S_APPROVED,
    S_AWAIT_VERIFY, S_PENDING_CLOSURE, S_RESOLVED, S_CLOSED, S_REOPENED, S_CANCELLED,
]
TERMINAL_STATUSES = (S_CLOSED, S_CANCELLED)
OPEN_STATUSES = [s for s in STATUSES if s not in (S_CLOSED, S_CANCELLED, S_RESOLVED)]

DEPARTMENTS = ['Emergency', 'Inpatient Ward', 'Intensive Care', 'Operating Theatre', 'Central Sterile Services',
               'Pharmacy', 'Laboratory', 'Radiology', 'Outpatient', 'Facilities and Engineering',
               'Administration', 'Other']

RECOVERY_QUESTIONS = {
    'first_school': 'What was the name of your first school?',
    'childhood_street': 'What was the name of the street you lived on as a child?',
    'first_manager': 'What was the surname of your first manager at work?',
    'favourite_teacher': 'What was the surname of your favourite teacher?',
    'first_phone': 'What was the make of your first mobile phone?',
    'childhood_friend': 'What was the first name of your closest childhood friend?',
    'first_city_job': 'In which city did you have your first job?',
    'grandparent_village': 'What is the native village or town of your maternal grandparent?',
    'first_pet': 'What was the name of your first pet?',
    'favourite_book': 'What was the title of the first book you remember loving?',
}
RECOVERY_MAX_FAILURES = 5          # wrong attempts per account before lockout
RECOVERY_LOCK_MINUTES = 15
MIN_ANSWER_LENGTH = 3

CONFIDENCE_THRESHOLD = 0.45  # below this the classification is flagged low-confidence (chosen from CV analysis, see docs)


def db_path() -> Path:
    env = os.getenv('CAPA_DB_PATH')
    if env:
        return Path(env)
    return ROOT / 'data' / 'capa.db'


def upload_dir() -> Path:
    env = os.getenv('CAPA_UPLOAD_DIR')
    p = Path(env) if env else ROOT / 'uploads'
    p.mkdir(parents=True, exist_ok=True)
    return p


def cookie_secure() -> bool:
    return os.getenv('CAPA_COOKIE_SECURE', '').strip().lower() in ('1', 'true', 'yes')


_secret_cache = {}


def secret_key() -> str:
    """Secret for signing session cookies.

    Taken from CAPA_SECRET_KEY. If unset, a random key is generated once and stored in
    data/.secret_key (git-ignored, mode 0600) so sessions survive restarts and no default
    secret ships with the code.
    """
    env = os.getenv('CAPA_SECRET_KEY', '').strip()
    if env and not env.startswith('replace-with'):
        return env
    path = db_path().parent / '.secret_key'
    if path in _secret_cache:
        return _secret_cache[path]
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        key = path.read_text().strip()
    else:
        key = secrets.token_urlsafe(48)
        path.write_text(key)
        try:
            path.chmod(0o600)
        except OSError:
            pass
    _secret_cache[path] = key
    return key
