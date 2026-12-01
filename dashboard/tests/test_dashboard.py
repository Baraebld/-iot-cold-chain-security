"""Task 3.8 dashboard: auth, read-only data layer, HTTP server (login, API, headers, bind check)."""

from __future__ import annotations

import http.client
import json
import sqlite3
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

from dashboard import auth as A
from dashboard import server as S
from dashboard.data import Data, changes, downsample, utc_iso
from raspberry_pi.mqtt.storage import MessageStore

NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
FAST_ITER = 1000            # tests: cheap hash


def ts(sec_before_now: float) -> str:
    return utc_iso(NOW - timedelta(seconds=sec_before_now))


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    p = tmp_path / "coldchain.db"
    st = MessageStore(p)
    for i in range(120):                                           # 10 wall-min of a simulated run, every 5 s
        t = ts(600 - 5 * i)
        common = {"device_id": "fridge01", "run_id": "run-a", "sequence": i, "timestamp": t, "sim_time_s": i * 10.0}
        st.insert_valid("primary", "lab/fridge01/sensors/primary", t, {**common, "temperature_c": 4.0 + (i % 10) / 10})
        st.insert_valid("controller", "lab/fridge01/controller/state", t,
                        {**common, "compressor_reported": i % 20 < 10, "defrost_reported": False})
        st.insert_valid("energy", "lab/fridge01/energy", t, {**common, "power_w": 90.0 if i % 20 < 10 else 2.0,
                                                             "energy_wh_cumulative": 0.1 * i})
    for i in range(20):                                            # physical reference, last ~100 s
        t = ts(100 - 5 * i)
        st.insert_valid("reference", "lab/fridge01/sensors/reference", t, {
            "device_id": "fridge01-esp8266-ref", "sequence": i, "timestamp": t, "time_synced": True,
            "temperature_c": None if i == 3 else 5.0, "humidity_pct": None if i == 3 else 40.0,
            "sensor_status": "invalid" if i == 3 else "ok"})
    for i, (typ, sev, run) in enumerate([("heartbeat", "info", "run-a"), ("state_consistency", "high", "run-a"),
                                         ("stale_timestamp", "high", "run-b"), ("reference_unavailable", "medium", None)]):
        t = ts(300 - i)
        st.insert_valid("alerts", "lab/fridge01/security/alerts", t, {
            "alert_id": f"a{i}", "type": typ, "severity": sev, "detector": typ, "reason": f"<b>{typ}</b>",
            "run_id": run, "experiment_id": run, "timestamp": t, "emitted_time": t, "evidence": {"k": i}})
    st.close()
    return p


def make_data(db: Path) -> Data:
    d = Data(db, now=lambda: NOW)
    d._cache["services"] = (1e18, {"mosquitto": "active"})       # no systemctl in tests
    return d


# ---------------------------------------------------------------------------- auth
def test_hash_and_verify() -> None:
    h = A.hash_password("s3cret", iterations=FAST_ITER)
    assert h.startswith("pbkdf2_sha256$1000$") and "s3cret" not in h
    assert A.verify_password("s3cret", h) and not A.verify_password("wrong", h)
    assert not A.verify_password("s3cret", "garbage") and not A.verify_password("s3cret", "md5$1$a$b")


def test_login_sessions_and_lockout() -> None:
    clock = {"t": 0.0}
    a = A.Auth("lab", A.hash_password("pw", iterations=FAST_ITER), clock=lambda: clock["t"])
    tok = a.login("10.0.0.1", "lab", "pw")
    assert tok and a.check(tok) and not a.check("nope") and not a.check(None)
    clock["t"] += A.SESSION_IDLE_S + 1
    assert not a.check(tok)                                         # idle timeout
    for _ in range(A.FAIL_LIMIT):
        assert a.login("10.0.0.2", "lab", "bad") is None
    assert a.locked("10.0.0.2") and a.login("10.0.0.2", "lab", "pw") is None   # locked even with the right password
    assert a.login("10.0.0.3", "LAB", "pw") is None                  # user name is checked too
    clock["t"] += A.FAIL_WINDOW_S + 1
    assert a.login("10.0.0.2", "lab", "pw")                          # lock expires


def test_hash_from_env_never_prints_password(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = tmp_path / "secrets.env"
    env.write_text("DASHBOARD_USERNAME=lab\nDASHBOARD_PASSWORD=very-secret-pw\n", encoding="utf-8")
    assert A.main(["hash-from-env", str(env)]) == 0
    out = capsys.readouterr().out
    assert "very-secret-pw" not in out and "DASHBOARD_PASSWORD_HASH=pbkdf2_sha256$" in out
    line = [x for x in out.splitlines() if x.startswith("DASHBOARD_PASSWORD_HASH=")][0]
    assert A.verify_password("very-secret-pw", line.split("=", 1)[1])
    env.write_text("DASHBOARD_USERNAME=lab\nDASHBOARD_PASSWORD=change-me\n", encoding="utf-8")
    assert A.main(["hash-from-env", str(env)]) == 1


# ---------------------------------------------------------------------------- data
def test_downsample_keeps_extremes_and_changes_is_exact() -> None:
    pts = [(f"t{i:05d}", float(i % 100)) for i in range(10000)]
    pts[5000] = ("t05000", 999.0)
    d = downsample(pts, 400)
    assert len(d) <= 400 and ("t05000", 999.0) in d and [p[0] for p in d] == sorted(p[0] for p in d)
    assert changes([("a", 0), ("b", 0), ("c", 1), ("d", 1), ("e", 0), ("f", 0)]) == [("a", 0), ("c", 1), ("e", 0), ("f", 0)]


def test_db_is_opened_read_only(db: Path) -> None:
    with make_data(db).connect() as c, pytest.raises(sqlite3.OperationalError):
        c.execute("DELETE FROM alerts")


def test_status_and_series(db: Path) -> None:
    d = make_data(db)
    st = d.status()
    assert st["reference"]["state"] == "ok" and st["reference"]["temperature_c"] == 5.0
    assert st["primary"]["run_id"] == "run-a" and st["security_alerts_last_hour"] == 3
    live = d.series(None, 5)                                      # last 5 min: 60 primary rows
    assert live["live"] and live["counts"]["primary"] == 60 and live["runs_in_window"] == ["run-a"]
    assert live["truncated"] is False
    assert len(live["reference_temperature_c"]) == 19             # the invalid read is not plotted ...
    assert ("invalid" in [s for _, s in live["reference_status"]])  # ... but its status is kept
    assert {a["type"] for a in live["alerts"]} == {"state_consistency", "stale_timestamp", "reference_unavailable"}
    run = d.series("run-a")
    assert run["counts"]["primary"] == 120 and run["run_id"] == "run-a"
    assert {a["type"] for a in run["alerts"]} == {"state_consistency"}
    assert len(run["compressor_reported"]) == 13                  # 12 changes + the last point
    with pytest.raises(KeyError):
        d.series("no-such-run")


def test_live_window_cap_is_reported(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import dashboard.data as D
    monkeypatch.setattr(D, "LIVE_ROW_LIMIT", 50)
    s = make_data(db).series(None, 30)
    assert s["truncated"] is True and s["counts"]["primary"] == 50


def test_first_id_at_bisection(db: Path) -> None:
    import dashboard.data as D
    with make_data(db).connect() as c:
        for k in (0, 1, 37, 119):
            frm = c.execute("SELECT receive_time FROM primary_temperature WHERE id = ?", (k + 1,)).fetchone()[0]
            assert D.first_id_at(c, "primary_temperature", frm) == k + 1
        assert D.first_id_at(c, "primary_temperature", "2099-01-01T00:00:00.000Z") == 121


def test_reference_goes_offline_after_silence(db: Path) -> None:
    d = Data(db, now=lambda: NOW + timedelta(seconds=60))
    d._cache["services"] = (1e18, {})
    assert d.status()["reference"]["state"] == "offline"


def test_alert_filters(db: Path) -> None:
    d = make_data(db)
    assert d.alerts()["total"] == 3
    assert d.alerts(security_only=False)["total"] == 4
    r = d.alerts(run="run-b")
    assert r["total"] == 1 and r["rows"][0]["type"] == "stale_timestamp" and r["rows"][0]["evidence"] == {"k": 2}
    assert d.alerts(severity="medium")["rows"][0]["type"] == "reference_unavailable"
    assert d.alerts(limit=1)["rows"][0]["alert_id"] == "a3"        # newest first
    assert d.alerts(since_id=3)["total"] == 1
    assert set(d.facets()["experiment_id"]) == {"run-a", "run-b"}
    assert [r["run_id"] for r in d.runs()] == ["run-a"]


# ---------------------------------------------------------------------------- server
def test_bind_check() -> None:
    S.check_bind("192.168.50.10")
    S.check_bind("127.0.0.1")
    for bad in ("0.0.0.0", "192.168.137.10", "192.168.60.1", "localhost"):
        with pytest.raises(SystemExit):
            S.check_bind(bad)


@pytest.fixture()
def srv(db: Path) -> Iterator[tuple[str, int]]:
    a = A.Auth("lab", A.hash_password("pw", iterations=FAST_ITER))
    server = S.make_server("127.0.0.1", 0, a, make_data(db))
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    yield server.server_address[0], server.server_address[1]
    server.shutdown()
    server.server_close()


def req(addr: tuple[str, int], method: str, path: str, body: str | None = None,
        headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    c = http.client.HTTPConnection(*addr, timeout=5)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    out = (r.status, {k.lower(): v for k, v in r.getheaders()}, r.read())
    c.close()
    return out


def login(addr: tuple[str, int], pw: str = "pw") -> tuple[int, dict[str, str]]:
    st, hd, _ = req(addr, "POST", "/login", urlencode({"username": "lab", "password": pw}),
                    {"Content-Type": "application/x-www-form-urlencoded"})
    return st, hd


def test_requires_login(srv: tuple[str, int]) -> None:
    st, hd, _ = req(srv, "GET", "/")
    assert st == 303 and hd["location"] == "/login"
    assert req(srv, "GET", "/api/status")[0] == 401
    st, hd, body = req(srv, "GET", "/login")
    assert st == 200 and b"<form" in body and "default-src 'self'" in hd["content-security-policy"]
    assert req(srv, "GET", "/static/../server.py")[0] == 404        # no path traversal out of static/


def test_login_flow_and_api(srv: tuple[str, int]) -> None:
    st, hd = login(srv, "wrong")
    assert st == 303 and hd["location"] == "/login?e=1" and "set-cookie" not in hd
    st, hd = login(srv)
    assert st == 303 and hd["location"] == "/"
    cookie = hd["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    ck = {"Cookie": cookie.split(";")[0]}
    st, _, body = req(srv, "GET", "/", headers=ck)
    assert st == 200 and b'id="chart-temp"' in body
    js = json.loads(req(srv, "GET", "/api/status", headers=ck)[2])
    assert js["reference"]["state"] == "ok"
    js = json.loads(req(srv, "GET", "/api/series?run=run-a", headers=ck)[2])
    assert js["counts"]["primary"] == 120
    assert req(srv, "GET", "/api/series?run=nope", headers=ck)[0] == 404
    assert req(srv, "GET", "/api/alerts?limit=abc", headers=ck)[0] == 400
    js = json.loads(req(srv, "GET", "/api/alerts?run=run-a&all=1", headers=ck)[2])
    assert js["total"] == 2 and js["rows"][0]["reason"] == "<b>state_consistency</b>"   # raw text; the page escapes it
    js = json.loads(req(srv, "GET", "/api/runs", headers=ck)[2])
    assert js["runs"][0]["run_id"] == "run-a"
    # cross-site POST refused, own-origin logout works and kills the session
    assert req(srv, "POST", "/logout", "", {**ck, "Origin": "http://evil.example"})[0] == 403
    assert req(srv, "POST", "/logout", "", {**ck, "Origin": "null"})[0] == 403
    assert req(srv, "POST", "/logout", "", {**ck, "Origin": f"http://{srv[0]}:{srv[1]}"})[0] == 303
    assert req(srv, "GET", "/api/status", headers=ck)[0] == 401


def test_login_lockout_over_http(srv: tuple[str, int]) -> None:
    for _ in range(A.FAIL_LIMIT):
        login(srv, "wrong")
    st, hd = login(srv)
    assert st == 303 and hd["location"] == "/login?e=locked" and "set-cookie" not in hd


def test_static_assets_have_no_external_urls() -> None:
    for p in S.STATIC.iterdir():
        text = p.read_text(encoding="utf-8")
        assert "http://" not in text.replace("http://www.w3.org/2000/svg", "") and "https://" not in text, p.name
        assert "innerHTML" not in text, p.name
        assert "ESP32" not in text, p.name
    app: Any = (S.STATIC / "app.js").read_text(encoding="utf-8")
    assert "Primary (simulated)" in app and "Reference — ESP8266 + DHT11 (physical, ±2 °C)" in app
