"""Login for the dashboard: PBKDF2 password hash, in-memory sessions, failed-login throttling.

The Pi only stores the HASH (~/coldchain/config/dashboard.env, mode 600). The plain password stays in the PC's
gitignored shared/config/secrets.env (DASHBOARD_PASSWORD). Make the Pi line on the PC with
    python -m dashboard.auth hash-from-env shared/config/secrets.env
which prints DASHBOARD_USERNAME=... and DASHBOARD_PASSWORD_HASH=... (never the password itself).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ALGO = "pbkdf2_sha256"
ITERATIONS = 600_000            # OWASP 2023 recommendation for PBKDF2-HMAC-SHA256
SESSION_IDLE_S = 3600.0         # logged out after 1 h without a request
SESSION_MAX_S = 12 * 3600.0     # and at most 12 h after the login
FAIL_LIMIT = 5                  # failed logins per client address ...
FAIL_WINDOW_S = 300.0           # ... within 5 min -> locked for the rest of the window


def hash_password(password: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return f"{ALGO}${iterations}${b64(salt)}${b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, dk = stored.split("$")
        if algo != ALGO:
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt), int(it))
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


@dataclass
class Session:
    user: str
    created: float
    last: float


@dataclass
class Auth:
    username: str
    password_hash: str
    clock: Callable[[], float] = time.monotonic
    sessions: dict[str, Session] = field(default_factory=dict)
    failures: dict[str, list[float]] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_env_file(cls, path: Path) -> "Auth":
        env = read_env(path)
        user, h = env.get("DASHBOARD_USERNAME", ""), env.get("DASHBOARD_PASSWORD_HASH", "")
        if not user or not h.startswith(ALGO + "$"):
            raise SystemExit(f"{path}: DASHBOARD_USERNAME / DASHBOARD_PASSWORD_HASH missing (deploy_pi.sh --secrets)")
        return cls(user, h)

    def locked(self, client: str) -> bool:
        now = self.clock()
        with self.lock:
            recent = [t for t in self.failures.get(client, []) if now - t < FAIL_WINDOW_S]
            self.failures[client] = recent
            return len(recent) >= FAIL_LIMIT

    def login(self, client: str, user: str, password: str) -> str | None:
        """Session token, or None. Always runs the hash so a wrong user name takes as long as a wrong password."""
        if self.locked(client):
            return None
        ok_pw = verify_password(password, self.password_hash)
        ok = ok_pw and hmac.compare_digest(user.encode("utf-8"), self.username.encode("utf-8"))
        now = self.clock()
        with self.lock:
            if not ok:
                self.failures.setdefault(client, []).append(now)
                return None
            self.failures.pop(client, None)
            token = secrets.token_urlsafe(32)
            self.sessions[token] = Session(user, now, now)
            return token

    def check(self, token: str | None) -> bool:
        if not token:
            return False
        now = self.clock()
        with self.lock:
            s = self.sessions.get(token)
            if s is None:
                return False
            if now - s.last > SESSION_IDLE_S or now - s.created > SESSION_MAX_S:
                del self.sessions[token]
                return False
            s.last = now
            return True

    def logout(self, token: str | None) -> None:
        with self.lock:
            self.sessions.pop(token or "", None)


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "hash-from-env":
        env = read_env(Path(argv[1]))
        user, pw = env.get("DASHBOARD_USERNAME", ""), env.get("DASHBOARD_PASSWORD", "")
        if not user or not pw or pw == "change-me":
            print(f"{argv[1]}: set DASHBOARD_USERNAME and DASHBOARD_PASSWORD first", file=sys.stderr)
            return 1
        print(f"DASHBOARD_USERNAME={user}")
        print(f"DASHBOARD_PASSWORD_HASH={hash_password(pw)}")
        return 0
    print("usage: python -m dashboard.auth hash-from-env <secrets.env>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
