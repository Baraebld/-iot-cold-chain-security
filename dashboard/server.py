"""Lab dashboard HTTP server (Task 3.8). Python standard library only.

    ~/coldchain/venv/bin/python -m dashboard.server [--host 192.168.50.10] [--port 8080]
        [--db ~/coldchain/data/coldchain.db] [--auth-env ~/coldchain/config/dashboard.env]

Serves dashboard/static/ and a small read-only JSON API. Every page and API call except /login and /static/*
needs a session from the login form. It binds to ONE address, which must be on the lab link (192.168.50.0/24)
or loopback (tests). The wildcard address and the ICS subnet 192.168.137.0/24 are refused.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import mimetypes
import sys
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from dashboard.auth import Auth
from dashboard.data import Data

STATIC = Path(__file__).resolve().parent / "static"
ALLOWED_NETS = [ipaddress.ip_network("192.168.50.0/24"), ipaddress.ip_network("127.0.0.0/8")]
COOKIE = "cc_session"
MAX_BODY = 4096
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                               "connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # same-origin, not no-referrer: with no-referrer Chromium sends "Origin: null" on form POSTs (login refused)
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def check_bind(host: str) -> None:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise SystemExit(f"--host must be an IP address, got {host!r}") from None
    if not any(ip in n for n in ALLOWED_NETS):
        raise SystemExit(f"refusing to bind to {host}: only the lab link 192.168.50.0/24 (or loopback) is allowed")


class Handler(BaseHTTPRequestHandler):
    server_version = "coldchain-dashboard"
    sys_version = ""
    auth: Auth
    data: Data

    # ------------------------------------------------------------------ plumbing
    def log_message(self, fmt: str, *args: Any) -> None:     # journald; never logs bodies (passwords)
        sys.stderr.write(f"{self.client_address[0]} {fmt % args}\n")

    def send(self, status: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for k, v in {**SECURITY_HEADERS, **(extra or {})}.items():
            self.send_header(k, v)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, obj: Any, status: int = 200) -> None:
        self.send(status, json.dumps(obj, separators=(",", ":")).encode("utf-8"), "application/json; charset=utf-8")

    def redirect(self, to: str, extra: dict[str, str] | None = None) -> None:
        self.send(HTTPStatus.SEE_OTHER, b"", "text/plain", {"Location": to, **(extra or {})})

    def token(self) -> str | None:
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return c[COOKIE].value if COOKIE in c else None

    def same_origin(self) -> bool:
        """POSTs must come from our own page (no cross-site form posts)."""
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        return origin is None or origin in (f"http://{host}",)

    def file(self, name: str) -> None:
        p = (STATIC / name).resolve()
        if STATIC not in p.parents or not p.is_file():
            self.send(404, b"not found", "text/plain")
            return
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self.send(200, p.read_bytes(), ctype)

    # ------------------------------------------------------------------ routes
    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        if url.path.startswith("/static/"):
            return self.file(url.path[len("/static/"):])
        if url.path == "/login":
            return self.file("login.html")
        logged_in = self.auth.check(self.token())
        if url.path == "/":
            return self.file("index.html") if logged_in else self.redirect("/login")
        if not url.path.startswith("/api/"):
            return self.send(404, b"not found", "text/plain")
        if not logged_in:
            return self.json({"error": "login required"}, 401)
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/status":
                return self.json(self.data.status())
            if url.path == "/api/runs":
                return self.json({"runs": self.data.runs(), "facets": self.data.facets()})
            if url.path == "/api/series":
                minutes = min(max(float(q.get("minutes", 30)), 1.0), 24 * 60.0)
                return self.json(self.data.series(q.get("run") or None, minutes))
            if url.path == "/api/alerts":
                return self.json(self.data.alerts(
                    run=q.get("run", ""), type_=q.get("type", ""), detector=q.get("detector", ""),
                    severity=q.get("severity", ""), security_only=q.get("all") != "1",
                    since_id=int(q.get("since_id", 0)), limit=int(q.get("limit", 50)),
                    offset=int(q.get("offset", 0))))
        except KeyError as e:
            return self.json({"error": f"unknown run {e}"}, 404)
        except ValueError:
            return self.json({"error": "bad parameter"}, 400)
        return self.json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        if not self.same_origin():
            return self.send(403, b"cross-origin request refused", "text/plain")
        if url.path == "/logout":
            self.auth.logout(self.token())
            return self.redirect("/login", {"Set-Cookie": f"{COOKIE}=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict"})
        if url.path != "/login":
            return self.send(404, b"not found", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self.send(413, b"too large", "text/plain")
        form = {k: v[-1] for k, v in parse_qs(self.rfile.read(n).decode("utf-8", "replace")).items()}
        client = self.client_address[0]
        if self.auth.locked(client):
            return self.redirect("/login?e=locked")
        tok = self.auth.login(client, form.get("username", ""), form.get("password", ""))
        if tok is None:
            return self.redirect("/login?e=" + ("locked" if self.auth.locked(client) else "1"))
        # HTTP only (lab link, no TLS): HttpOnly + SameSite=Strict, no Secure flag (documented limitation)
        return self.redirect("/", {"Set-Cookie": f"{COOKIE}={tok}; Path=/; HttpOnly; SameSite=Strict"})


def make_server(host: str, port: int, auth: Auth, data: Data) -> ThreadingHTTPServer:
    check_bind(host)
    handler = type("BoundHandler", (Handler,), {"auth": auth, "data": data})
    srv = ThreadingHTTPServer((host, port), handler)
    srv.daemon_threads = True
    return srv


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="192.168.50.10")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--db", default=str(Path.home() / "coldchain/data/coldchain.db"))
    ap.add_argument("--auth-env", default=str(Path.home() / "coldchain/config/dashboard.env"))
    a = ap.parse_args(argv)
    if not Path(a.db).exists():
        raise SystemExit(f"database not found: {a.db}")
    srv = make_server(a.host, a.port, Auth.from_env_file(Path(a.auth_env)), Data(Path(a.db)))
    print(f"dashboard on http://{a.host}:{a.port}/ (db {a.db}, read-only)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
