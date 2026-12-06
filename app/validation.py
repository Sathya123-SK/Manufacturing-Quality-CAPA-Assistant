"""Input validation helpers, including a privacy guard against identifiable patient data."""
import re
from datetime import date, datetime

from . import config as C

EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$')


class ValidationError(ValueError):
    pass


def clean_text(value, field, min_len=0, max_len=2000, required=True) -> str:
    text = '' if value is None else str(value)
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text).strip()
    if not text and not required:
        return ''
    if len(text) < min_len or (required and not text):
        raise ValidationError(f'{field} must contain at least {max(min_len, 1)} characters.')
    if len(text) > max_len:
        raise ValidationError(f'{field} must be at most {max_len} characters.')
    return text


def valid_email(value) -> str:
    email = str(value or '').strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ValidationError('Enter a valid email address.')
    return email


def valid_date(value, field, allow_future=False, required=True):
    text = str(value or '').strip()
    if not text:
        if required:
            raise ValidationError(f'{field} is required.')
        return ''
    try:
        d = datetime.strptime(text[:10], '%Y-%m-%d').date()
    except ValueError:
        raise ValidationError(f'{field} must be a date in YYYY-MM-DD format.')
    if not allow_future and d > date.today():
        raise ValidationError(f'{field} cannot be in the future.')
    if d.year < 2000:
        raise ValidationError(f'{field} is not a plausible date.')
    return d.isoformat()


def valid_category(value) -> str:
    if value not in C.CATEGORIES:
        raise ValidationError('Unknown incident category.')
    return value


# --- privacy guard ----------------------------------------------------------------
# Heuristic only: it catches common identifier formats; it cannot guarantee anonymity.
_PII_PATTERNS = [
    ('an email address', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')),
    ('a phone number', re.compile(r'(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)|\b\d{3}[\s-]\d{3}[\s-]\d{4}\b')),
    ('a 12-digit national ID number', re.compile(r'(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)')),
    ('a medical record / patient number (MRN, UHID, IP/OP no.)',
     re.compile(r'\b(mrn|uhid|ip\s?no|op\s?no|patient\s?(id|no|number))\b\s*[:#.\-]?\s*[A-Za-z0-9/-]{3,}', re.I)),
    ('a patient name label', re.compile(r'\b(patient\s+name|name\s+of\s+(the\s+)?patient)\s*[:\-]', re.I)),
    ('a date of birth', re.compile(r'\b(dob|date\s+of\s+birth)\b\s*[:\-]?\s*\d', re.I)),
]


def check_privacy(*texts):
    """Raise ValidationError if free text looks like it contains personal identifiers."""
    for t in texts:
        if not t:
            continue
        for label, rx in _PII_PATTERNS:
            if rx.search(t):
                raise ValidationError(
                    f'The text appears to contain {label}. Do not enter patient or staff identifiers; '
                    'describe the operational issue only (use bed, room or department instead).')


_CLINICAL_RX = re.compile(r'\b(diagnos\w*|prescri\w*|dosage|dose of|treatment plan|what (medicine|drug) should)\b', re.I)


def clinical_scope_warning(text) -> str:
    if _CLINICAL_RX.search(text or ''):
        return ('This system records non-clinical operational incidents. It does not provide diagnosis, treatment or '
                'prescribing guidance. Clinical questions must go through the clinical governance process.')
    return ''
