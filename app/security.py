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


def make_token(uid: str) -> str:
    return _serializer().dumps({'uid': uid})


def read_token(token: str) -> str:
    try:
        return _serializer().loads(token, max_age=C.SESSION_MAX_AGE).get('uid')
    except SignatureExpired:
        raise AuthError('Your session expired. Please log in again.')
    except BadSignature:
        raise AuthError('Invalid session. Please log in again.')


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

    def reset_all(self):
        with self.lock:
            self.fail.clear()


throttle = LoginThrottle()
