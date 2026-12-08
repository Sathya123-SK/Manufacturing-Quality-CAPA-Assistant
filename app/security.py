"""Password hashing, signed session cookies and login throttling."""
import hashlib
import hmac
import secrets
import threading
import time

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from . import config as C

PBKDF2_ROUNDS = 310_000
MIN_PASSWORD = 10


class AuthError(Exception):
    def __init__(self, message, status=401):
        super().__init__(message)
        self.message, self.status = message, status


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f'Password must contain at least {MIN_PASSWORD} characters.')
    if len(password) > 256:
        raise ValueError('Password is too long.')
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, PBKDF2_ROUNDS)
    return f'pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}'


def verify_password(password: str, encoded: str) -> bool:
    try:
        _, rounds, salt_hex, digest_hex = encoded.split('$')
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def _serializer():
    return URLSafeTimedSerializer(C.secret_key(), salt='capa-auth-v2')


def make_token(uid: str, version: int = 0) -> str:
    return _serializer().dumps({'uid': uid, 'v': int(version)})


def read_token(token: str):
    """Return (uid, token_version). Raises AuthError if invalid or expired."""
    try:
        data = _serializer().loads(token, max_age=C.SESSION_MAX_AGE)
        return data.get('uid'), int(data.get('v', 0))
    except SignatureExpired:
        raise AuthError('Your session expired. Please log in again.')
    except BadSignature:
        raise AuthError('Invalid session. Please log in again.')


def _challenge_serializer():
    return URLSafeTimedSerializer(C.secret_key(), salt='capa-signin-challenge-v1')


def make_challenge_token(uid: str, version: int, slot: int, qid: str) -> str:
    return _challenge_serializer().dumps({'uid': uid, 'v': int(version), 'slot': int(slot), 'qid': qid})


def read_challenge_token(token: str) -> dict:
    """Return challenge payload dict or raise AuthError if invalid/expired."""
    try:
        data = _challenge_serializer().loads(token, max_age=300)
        if not isinstance(data, dict) or not data.get('uid') or data.get('slot') not in (1, 2):
            raise AuthError('Invalid verification challenge. Please log in again.')
        return data
    except SignatureExpired:
        raise AuthError('Verification timed out. Please log in again.')
    except BadSignature:
        raise AuthError('Invalid verification challenge. Please log in again.')


class LoginThrottle:
    """In-memory brute-force guard: 5 failures per email+client within 5 minutes locks it for 5 minutes."""
    def __init__(self, limit=5, window=300):
        self.limit, self.window = limit, window
        self.fail = {}
        self.lock = threading.Lock()

    def _prune(self, key, now):
        self.fail[key] = [t for t in self.fail.get(key, []) if now - t < self.window]

    def blocked(self, key) -> bool:
        with self.lock:
            now = time.time()
            self._prune(key, now)
            return len(self.fail[key]) >= self.limit

    def record_failure(self, key):
        with self.lock:
            self.fail.setdefault(key, []).append(time.time())

    def clear(self, key):
        with self.lock:
            self.fail.pop(key, None)

    def count(self, key) -> int:
        with self.lock:
            self._prune(key, time.time())
            return len(self.fail.get(key, []))

    def reset_all(self):
        with self.lock:
            self.fail.clear()


throttle = LoginThrottle()
signin_verify_throttle = LoginThrottle(limit=C.RECOVERY_MAX_FAILURES, window=C.RECOVERY_LOCK_MINUTES * 60)
signin_ip_throttle = LoginThrottle(limit=30, window=C.RECOVERY_LOCK_MINUTES * 60)
recovery_email_throttle = LoginThrottle(limit=C.RECOVERY_MAX_FAILURES, window=C.RECOVERY_LOCK_MINUTES * 60)
recovery_ip_throttle = LoginThrottle(limit=30, window=C.RECOVERY_LOCK_MINUTES * 60)


# Apostrophe-like characters removed so "Mary\u2019s" == "Marys". Written as escapes on purpose: this table was once
# corrupted to literal "?" by a file transfer, which silently changed what recovery answers hash to.
# (U+00B4 is not listed: NFKC turns it into a space + combining accent before this table is applied.)
_APOSTROPHES = {ord(c): None for c in ("'", "\u2019", "\u2018", "\u02bc", "`")}


def normalise_answer(text: str) -> str:
    """Canonical form used for BOTH hashing and verification: NFKC, casefold, letters/digits only
    separated by single spaces ("St. Mary's  School" == "st marys school")."""
    import re
    import unicodedata
    t = unicodedata.normalize('NFKC', str(text or '')).casefold()
    t = t.translate(_APOSTROPHES)
    t = re.sub(r'[^\w]+|_+', ' ', t, flags=re.UNICODE)
    return ' '.join(t.split())


def hash_answer(answer: str) -> str:
    norm = normalise_answer(answer)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', norm.encode(), salt, PBKDF2_ROUNDS)
    return f'pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}'


def _legacy_normalise_answer(text: str) -> str:
    """Normalisation as it behaved while the apostrophe table was corrupted (typographic apostrophes became
    word separators). Used ONLY to verify hashes that may have been stored in that period; never for hashing."""
    import re
    import unicodedata
    t = unicodedata.normalize('NFKC', str(text or '')).casefold()
    t = t.translate({ord("'"): None, ord('`'): None})
    t = re.sub(r'[^\w]+|_+', ' ', t, flags=re.UNICODE)
    return ' '.join(t.split())


def verify_answer(answer: str, encoded: str) -> bool:
    if verify_password(normalise_answer(answer), encoded):
        return True
    legacy = _legacy_normalise_answer(answer)
    return legacy != normalise_answer(answer) and verify_password(legacy, encoded)


_DUMMY_HASH = None


def dummy_verify(answer: str = 'x') -> None:
    """Burn the same CPU as a real verification so unknown accounts are not distinguishable by timing."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_answer('placeholder answer')
    verify_answer(answer, _DUMMY_HASH)

