"""Read-only queries on the Pi SQLite DB (~/coldchain/data/coldchain.db) for the dashboard.

The DB is opened with mode=ro: the dashboard can never write to it. Every series is returned against the Pi
receive time (UTC), which is the only clock that the simulated streams and the physical ESP8266 + DHT11 share.
SIMULATED (primary, controller, energy) and PHYSICAL (reference) values are kept in separate series.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from pathlib import Path
from typing import Any

# alert types that are status messages, not security findings (same split as pc/analysis/evaluate.py)
NOT_SECURITY = ("heartbeat", "reference_available", "reference_time_unsynced", "detector_health")
REFERENCE_SILENT_S = 45.0       # same limit as the detector's reference_unavailable check (detection.yaml)
LIVE_ROW_LIMIT = 200_000        # live window: only the newest rows are scanned (rowid range, no full-table scan)
MAX_POINTS = 900                # per series sent to the browser
SERVICES = ("mosquitto", "coldchain-ingest", "coldchain-detect")
ALERT_COLS = ("id", "alert_id", "receive_time", "run_id", "experiment_id", "sim_time_s", "detector", "type",
              "severity", "reason", "evidence")


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def downsample(points: list[tuple[str, float]], max_points: int = MAX_POINTS) -> list[tuple[str, float]]:
    """Keep the min and max of each bucket (in time order), so spikes and spoof steps stay visible."""
    if len(points) <= max_points:
        return points
    size = -(-len(points) // (max_points // 2))
    out: list[tuple[str, float]] = []
    for i in range(0, len(points), size):
        b = points[i:i + size]
        lo = min(range(len(b)), key=lambda k: b[k][1])
        hi = max(range(len(b)), key=lambda k: b[k][1])
        out.extend(b[k] for k in sorted({lo, hi}))
    return out


def changes(points: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
    """Step series (0/1 states): only the points where the value changes, plus the last point. Exact."""
    out: list[tuple[str, Any]] = []
    for p in points:
        if not out or p[1] != out[-1][1]:
            out.append(p)
    if points and out[-1] is not points[-1]:
        out.append(points[-1])
    return out


def first_id_at(c: sqlite3.Connection, table: str, frm: str) -> int:
    """Smallest id whose receive_time >= frm, by bisection on the rowid (~20 primary-key lookups, no scan).

    Rows are inserted by the ingest service in arrival order, so receive_time grows with id (ms ties and the odd
    out-of-order row only shift the start by a few rows; the BETWEEN filter of the caller stays exact)."""
    # two queries on purpose: "SELECT min(id), max(id)" in one statement defeats SQLite's min/max optimisation and
    # scans a whole index (~100 ms on the 0.5 GB lab DB); separately each is one b-tree lookup
    lo_ = c.execute(f"SELECT min(id) FROM {table}").fetchone()[0]
    hi_ = c.execute(f"SELECT max(id) FROM {table}").fetchone()[0]
    if lo_ is None or hi_ is None:
        return 0
    lo, hi = int(lo_), int(hi_) + 1
    while lo < hi:
        mid = (lo + hi) // 2
        r = c.execute(f"SELECT receive_time FROM {table} WHERE id >= ? ORDER BY id LIMIT 1", (mid,)).fetchone()
        if r is None or r[0] >= frm:
            hi = mid
        else:
            lo = mid + 1
    return lo


class Data:
    def __init__(self, db: Path, now: Callable[[], datetime] | None = None) -> None:
        self.db = Path(db)
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(f"file:{self.db.as_posix()}?mode=ro", uri=True, timeout=5.0)
        c.row_factory = sqlite3.Row
        return c

    def cached(self, key: str, ttl: float, fn: Any) -> Any:
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                return hit[1]
        val = fn()
        with self._lock:
            self._cache[key] = (time.monotonic(), val)
        return val

    # ------------------------------------------------------------------ status
    def services(self) -> dict[str, str]:
        def query() -> dict[str, str]:
            out = {}
            for s in SERVICES:
                try:
                    r = subprocess.run(["systemctl", "is-active", s], capture_output=True, text=True, timeout=3)
                    out[s] = r.stdout.strip() or "unknown"
                except (OSError, subprocess.SubprocessError):
                    out[s] = "unknown"
            return out
        return self.cached("services", 10.0, query)

    def status(self) -> dict[str, Any]:
        now = self.now()
        with self.connect() as c:
            ref = c.execute("SELECT receive_time, temperature_c, humidity_pct, sensor_status, time_synced, "
                            "consecutive_read_failures, device_id FROM reference_temperature ORDER BY id DESC LIMIT 1"
                            ).fetchone()
            prim = c.execute("SELECT receive_time, run_id, temperature_c, sim_time_s FROM primary_temperature "
                             "ORDER BY id DESC LIMIT 1").fetchone()
            ctrl = c.execute("SELECT receive_time, compressor_reported, defrost_reported FROM controller_telemetry "
                             "ORDER BY id DESC LIMIT 1").fetchone()
            en = c.execute("SELECT receive_time, power_w, energy_wh_cumulative FROM energy ORDER BY id DESC LIMIT 1"
                           ).fetchone()
            since = utc_iso(now - timedelta(hours=1))
            ph = ",".join("?" * len(NOT_SECURITY))
            n_alerts = c.execute(f"SELECT count(*) FROM alerts WHERE id > (SELECT coalesce(max(id), 0) - 5000 "
                                 f"FROM alerts) AND receive_time >= ? AND type NOT IN ({ph})",
                                 (since, *NOT_SECURITY)).fetchone()[0]

        def age(row: sqlite3.Row | None) -> float | None:
            return round((now - parse_iso(row["receive_time"])).total_seconds(), 1) if row else None

        reference: dict[str, Any] = {"state": "none"}
        if ref:
            a = age(ref)
            state = ref["sensor_status"] or "unknown"
            if a is not None and a > REFERENCE_SILENT_S:
                state = "offline"            # no message from the NodeMCU for longer than the detector's limit
            reference = {**dict(ref), "age_s": a, "state": state}
        return {
            "server_time": utc_iso(now),
            "reference": reference,
            "primary": {**dict(prim), "age_s": age(prim)} if prim else None,
            "controller": {**dict(ctrl), "age_s": age(ctrl)} if ctrl else None,
            "energy": {**dict(en), "age_s": age(en)} if en else None,
            "security_alerts_last_hour": n_alerts,
            "services": self.services(),
        }

    # ------------------------------------------------------------------ runs / facets
    def runs(self) -> list[dict[str, Any]]:
        def query() -> list[dict[str, Any]]:
            with self.connect() as c:
                rows = c.execute("SELECT run_id, count(*) AS n, min(receive_time) AS first, max(receive_time) AS last,"
                                 " max(id) AS last_id FROM primary_temperature WHERE run_id IS NOT NULL "
                                 "GROUP BY run_id ORDER BY last_id DESC").fetchall()
            return [{k: r[k] for k in ("run_id", "n", "first", "last")} for r in rows]
        return self.cached("runs", 30.0, query)

    def facets(self) -> dict[str, list[str]]:
        def query() -> dict[str, list[str]]:
            with self.connect() as c:
                col = lambda name: [r[0] for r in c.execute(  # noqa: E731
                    f"SELECT DISTINCT {name} FROM alerts WHERE {name} IS NOT NULL ORDER BY 1")]
                return {"type": col("type"), "detector": col("detector"), "severity": col("severity"),
                        "experiment_id": col("experiment_id"), "run_id": col("run_id")}
        return self.cached("facets", 30.0, query)

    # ------------------------------------------------------------------ series
    def window(self, run: str | None, minutes: float) -> tuple[str, str, str | None]:
        """(from, to, run_id or None). Live = the last `minutes` of Pi receive time across all runs."""
        if run:
            r = next((x for x in self.runs() if x["run_id"] == run), None)
            if r is None:                      # not in the (cached) list yet: ask the DB directly
                with self.connect() as c:
                    row = c.execute("SELECT min(receive_time), max(receive_time) FROM primary_temperature "
                                    "WHERE run_id = ?", (run,)).fetchone()
                if not row or row[0] is None:
                    raise KeyError(run)
                return row[0], row[1], run
            return r["first"], r["last"], run
        now = self.now()
        return utc_iso(now - timedelta(minutes=minutes)), utc_iso(now), None

    def _rows(self, c: sqlite3.Connection, table: str, cols: str, frm: str, to: str, run: str | None) -> list[Any]:
        if run is not None:
            return c.execute(f"SELECT receive_time, {cols} FROM {table} WHERE run_id = ? "
                             "ORDER BY receive_time, id", (run,)).fetchall()
        start = first_id_at(c, table, frm)
        return c.execute(f"SELECT receive_time, {cols} FROM {table} WHERE id >= ? AND id > (SELECT coalesce(max(id), 0)"
                         f" - ? FROM {table}) AND receive_time BETWEEN ? AND ? ORDER BY receive_time, id",
                         (start, LIVE_ROW_LIMIT, frm, to)).fetchall()

    def series(self, run: str | None = None, minutes: float = 30.0) -> dict[str, Any]:
        # short live windows are recomputed on (almost) every 5 s poll; long windows and whole runs cost up to ~2 CPU-s
        # on the Pi 5 (12 h of speedup-1000 data), so they are cached for 30 s (several browser tabs share it)
        ttl = 3.0 if run is None and minutes <= 60 else 30.0
        return self.cached(f"series:{run}:{minutes}", ttl, lambda: self._series(run, minutes))

    def _series(self, run: str | None, minutes: float) -> dict[str, Any]:
        frm, to, run_id = self.window(run, minutes)
        with self.connect() as c:
            prim = self._rows(c, "primary_temperature", "temperature_c, run_id", frm, to, run_id)
            ctrl = self._rows(c, "controller_telemetry", "compressor_reported, defrost_reported", frm, to, run_id)
            en = self._rows(c, "energy", "power_w, energy_wh_cumulative", frm, to, run_id)
            # the physical reference has no simulator run_id: it is selected by the same receive-time window
            ref = c.execute("SELECT receive_time, temperature_c, humidity_pct, sensor_status FROM reference_temperature"
                            " WHERE receive_time BETWEEN ? AND ? ORDER BY id", (frm, to)).fetchall()
            ph = ",".join("?" * len(NOT_SECURITY))
            if run_id is not None:
                al = c.execute(f"SELECT receive_time, type, severity, detector FROM alerts WHERE (run_id = ? OR "
                               f"experiment_id = ?) AND type NOT IN ({ph}) ORDER BY id",
                               (run_id, run_id, *NOT_SECURITY)).fetchall()
            else:
                al = c.execute(f"SELECT receive_time, type, severity, detector FROM alerts WHERE receive_time "
                               f"BETWEEN ? AND ? AND type NOT IN ({ph}) ORDER BY id",
                               (frm, to, *NOT_SECURITY)).fetchall()
        num = lambda rows, k: [(r[0], r[k]) for r in rows if r[k] is not None]  # noqa: E731
        ref_ok = [r for r in ref if r["sensor_status"] == "ok"]
        return {
            "from": frm, "to": to, "run_id": run_id, "live": run_id is None,
            "runs_in_window": sorted({r[2] for r in prim if r[2]}) if run_id is None else [run_id],
            "primary_temperature_c": downsample(num(prim, 1)),
            "reference_temperature_c": downsample(num(ref_ok, 1)),
            "reference_humidity_pct": downsample(num(ref_ok, 2)),
            "reference_status": changes([(r[0], r[3]) for r in ref]),
            "compressor_reported": changes(num(ctrl, 1)),
            "defrost_reported": changes(num(ctrl, 2)),
            "power_w": downsample(num(en, 1)),
            "energy_wh_cumulative": downsample(num(en, 2)),
            "alerts": [dict(r) for r in al][-500:],
            "counts": {"primary": len(prim), "reference": len(ref), "controller": len(ctrl), "energy": len(en)},
            # live windows read at most the newest LIVE_ROW_LIMIT rows per stream: say so instead of cutting silently
            "truncated": run_id is None and max(len(prim), len(ctrl), len(en)) >= LIVE_ROW_LIMIT,
        }

    # ------------------------------------------------------------------ alerts
    def alerts(self, run: str = "", type_: str = "", detector: str = "", severity: str = "",
               security_only: bool = True, since_id: int = 0, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        where, args = ["id > ?"], [since_id]
        if run:
            where.append("(run_id = ? OR experiment_id = ?)")
            args += [run, run]
        for col, val in (("type", type_), ("detector", detector), ("severity", severity)):
            if val:
                where.append(f"{col} = ?")
                args.append(val)
        if security_only:
            where.append(f"type NOT IN ({','.join('?' * len(NOT_SECURITY))})")
            args += list(NOT_SECURITY)
        w = " AND ".join(where)
        limit = max(1, min(int(limit), 500))
        with self.connect() as c:
            total = c.execute(f"SELECT count(*) FROM alerts WHERE {w}", args).fetchone()[0]
            rows = c.execute(f"SELECT {', '.join(ALERT_COLS)} FROM alerts WHERE {w} ORDER BY id DESC LIMIT ? OFFSET ?",
                             [*args, limit, max(0, int(offset))]).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["evidence"] = json.loads(d["evidence"]) if d["evidence"] else None
            except (TypeError, ValueError):
                pass
            out.append(d)
        return {"total": total, "rows": out}
