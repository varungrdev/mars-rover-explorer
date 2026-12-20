"""Login for a fixed set of users. There is deliberately no sign-up.

Credentials never live in the code (the repository is public). They come from the
AUTH_USERS environment variable as PBKDF2 hashes:

    AUTH_USERS="kavithalschool:pbkdf2_sha256$600000$<salt>$<hash>,admin:pbkdf2_sha256$..."

Generate the value with:  python scripts/hash_password.py
Only usernames listed in ALLOWED_USERS are ever accepted. If AUTH_USERS is missing,
nobody can log in (the app fails closed).

Sessions are HMAC-signed cookies. The signing key is derived from AUTH_USERS, so
changing any password logs everybody out.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

ALLOWED_USERS = ("kavithalschool", "admin")
COOKIE_NAME = "mre_session"
SESSION_SECONDS = 12 * 60 * 60
PBKDF2_ITERATIONS = 600_000
MAX_FAILURES = 5          # per username + client address...
LOCKOUT_SECONDS = 5 * 60  # ...before a temporary lockout


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64e(salt)}${_b64e(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iterations, salt, expected = encoded.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), _b64d(salt), int(iterations))
        return hmac.compare_digest(digest, _b64d(expected))
    except (ValueError, TypeError):
        return False


def load_dotenv(path: Path) -> None:
    """Minimal .env reader for local runs (KEY=VALUE lines); real env vars win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class Authenticator:
    def __init__(self, raw: str | None = None):
        raw = os.environ.get("AUTH_USERS", "") if raw is None else raw
        self.users: dict[str, str] = {}
        for entry in filter(None, (e.strip() for e in raw.split(","))):
            name, _, encoded = entry.partition(":")
            if name in ALLOWED_USERS and encoded:
                self.users[name] = encoded
            else:
                log.warning("Ignoring AUTH_USERS entry for user %r (not an allowed user)", name)
        if not self.users:
            log.warning("AUTH_USERS is not configured: nobody can log in")
        self._key = hashlib.sha256(b"mre-session-v1|" + raw.encode()).digest()
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        # used to spend the same time on unknown users as on real ones
        self._dummy = hash_password(secrets.token_hex(8))

    @property
    def configured(self) -> bool:
        return bool(self.users)

    # ---- passwords & lockout ----------------------------------------------

    def locked_out(self, key: str) -> bool:
        with self._lock:
            now = time.time()
            recent = [t for t in self._failures.get(key, []) if now - t < LOCKOUT_SECONDS]
            self._failures[key] = recent
            return len(recent) >= MAX_FAILURES

    def check(self, username: str, password: str, client: str = "") -> bool:
        key = f"{username}|{client}"
        encoded = self.users.get(username)
        ok = verify_password(password, encoded or self._dummy) and encoded is not None
        with self._lock:
            if ok:
                self._failures.pop(key, None)
            else:
                self._failures.setdefault(key, []).append(time.time())
        return ok

    # ---- session cookies --------------------------------------------------

    def _sign(self, payload: str) -> str:
        return _b64e(hmac.new(self._key, payload.encode(), hashlib.sha256).digest())

    def issue(self, username: str, now: float | None = None) -> str:
        expires = int((now or time.time()) + SESSION_SECONDS)
        payload = f"{username}|{expires}"
        return f"{_b64e(payload.encode())}.{self._sign(payload)}"

    def user_from_cookie(self, cookie: str | None, now: float | None = None) -> str | None:
        if not cookie or "." not in cookie or not self.configured:
            return None
        try:
            body, sig = cookie.split(".", 1)
            payload = _b64d(body).decode()
            if not hmac.compare_digest(sig, self._sign(payload)):
                return None
            username, expires = payload.rsplit("|", 1)
            if int(expires) < (now or time.time()) or username not in self.users:
                return None
            return username
        except (ValueError, UnicodeDecodeError):
            return None
