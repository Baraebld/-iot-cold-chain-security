"""Resource sampler for the Pi (Task 3.6): CPU %, RSS memory per service, SoC temperature and throttling.

    ~/coldchain/venv/bin/python -m raspberry_pi.tools.measure_resources --out ~/coldchain/data/edge/res.csv \
        [--interval 1] [--duration 600] [--units mosquitto coldchain-ingest coldchain-detect]

One CSV row per unit per sample (long format) plus one `system` row:
    utc, unit, pid, cpu_pct, rss_mb, threads, sys_cpu_pct, sys_mem_used_mb, load1, soc_temp_c, throttled
cpu_pct is % of ONE core (process + all its threads, from /proc/<pid>/stat utime+stime) over the last interval;
sys_cpu_pct is the whole machine (all 4 cores = 100 %). soc_temp_c / throttled come from `vcgencmd`
(fallback: /sys/class/thermal/thermal_zone0/temp, throttled empty). A unit that restarts gets its new MainPID.
Reads only /proc, systemctl show and vcgencmd: no root needed, nothing is changed. Stops on SIGTERM/SIGINT or after
--duration seconds; the file is flushed every sample.
"""

from __future__ import annotations

import argparse
import csv
import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

UNITS = ("mosquitto", "coldchain-ingest", "coldchain-detect")
FIELDS = ["utc", "unit", "pid", "cpu_pct", "rss_mb", "threads", "sys_cpu_pct", "sys_mem_used_mb", "load1",
          "soc_temp_c", "throttled"]
TICK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def main_pid(unit: str) -> int | None:
    try:
        out = subprocess.run(["systemctl", "show", "-p", "MainPID", "--value", unit], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        pid = int(out or 0)
        return pid or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def proc_times(pid: int) -> int | None:
    """utime + stime in clock ticks (all threads of the process)."""
    try:
        s = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    rest = s[s.rindex(")") + 2:].split()   # fields after "(comm)"; utime/stime are fields 14/15 -> index 11/12
    return int(rest[11]) + int(rest[12])


def proc_status(pid: int) -> tuple[float | None, int | None]:
    rss = thr = None
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                rss = int(line.split()[1]) / 1024
            elif line.startswith("Threads:"):
                thr = int(line.split()[1])
    except OSError:
        pass
    return rss, thr


def cpu_total() -> tuple[int, int]:
    v = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    return sum(v), idle


def mem_used_mb() -> float:
    info = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, v = line.split(":", 1)
        info[k] = int(v.split()[0])
    return (info["MemTotal"] - info["MemAvailable"]) / 1024


def vcgencmd(*args: str) -> str | None:
    try:
        r = subprocess.run(["vcgencmd", *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def soc_temp() -> float | None:
    out = vcgencmd("measure_temp")              # temp=48.3'C
    if out and "=" in out:
        try:
            return float(out.split("=", 1)[1].split("'")[0])
        except ValueError:
            pass
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        return None


def throttled() -> str:
    out = vcgencmd("get_throttled")             # throttled=0x0
    return out.split("=", 1)[1] if out and "=" in out else ""


class Sampler:
    def __init__(self, units: tuple[str, ...]) -> None:
        self.units = units
        self.prev: dict[str, tuple[int, int, float]] = {}   # unit -> (pid, ticks, monotonic)
        self.prev_sys = cpu_total()

    def sample(self) -> list[dict[str, Any]]:
        now, stamp = time.monotonic(), utc()
        tot, idle = cpu_total()
        dt, di = tot - self.prev_sys[0], idle - self.prev_sys[1]
        self.prev_sys = (tot, idle)
        common = {"utc": stamp, "sys_cpu_pct": round(100 * (dt - di) / dt, 2) if dt > 0 else "",
                  "sys_mem_used_mb": round(mem_used_mb(), 1), "load1": os.getloadavg()[0],
                  "soc_temp_c": soc_temp(), "throttled": throttled()}
        rows = []
        for u in self.units:
            pid = main_pid(u)
            row: dict[str, Any] = {**common, "unit": u, "pid": pid or "", "cpu_pct": "", "rss_mb": "", "threads": ""}
            if pid:
                ticks = proc_times(pid)
                rss, thr = proc_status(pid)
                p = self.prev.get(u)
                if ticks is not None and p and p[0] == pid and now > p[2]:
                    row["cpu_pct"] = round(100 * (ticks - p[1]) / TICK / (now - p[2]), 2)
                if ticks is not None:
                    self.prev[u] = (pid, ticks, now)
                row.update(rss_mb=round(rss, 2) if rss is not None else "", threads=thr or "")
            rows.append(row)
        rows.append({**common, "unit": "system", "pid": "", "cpu_pct": "", "rss_mb": "", "threads": ""})
        return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--duration", type=float, default=0.0, help="seconds (0 = until SIGTERM/SIGINT)")
    ap.add_argument("--units", nargs="+", default=list(UNITS))
    a = ap.parse_args(argv)
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))
    out = Path(a.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    s = Sampler(tuple(a.units))
    t0 = time.monotonic()
    nxt = t0 + a.interval
    n = 0
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        while not stop["flag"] and not (a.duration and time.monotonic() - t0 >= a.duration):
            time.sleep(max(0.0, nxt - time.monotonic()))
            nxt += a.interval
            w.writerows(s.sample())
            fh.flush()
            n += 1
    print(f"{n} samples -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
