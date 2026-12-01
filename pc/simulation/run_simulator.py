"""Run the SIMULATED refrigerator and publish its REPORTED telemetry over MQTT (Task 1.2).

Each simulation step:
  a) the TrueState (ground truth) is appended to <run_dir>/ground_truth.csv
  b) the reporting layer (pc/simulation/reporting.py) builds the REPORTED values
  c) the 3 telemetry topics are published as MQTT user `simulator`, QoS 1, and every
     published payload is logged locally to <run_dir>/published_messages.jsonl

Time: one step = dt_s simulated seconds; with --speedup S a step happens every dt_s/S wall
seconds. Message "timestamp" is always the WALL-CLOCK publish time; "sim_time_s" is
simulated time (see docs/mqtt_schema.md).

Run folder (default datasets/baseline/<run_id>/): ground_truth.csv, published_messages.jsonl,
run_metadata.json (git commit, seed, speedup, counts, ...), config/ (exact copies of the
YAML configs + resolved parameters). Secrets are never copied.

Usage (repo root, venv active):
    python -m pc.simulation.run_simulator --run-id demo-001 --duration 30m --speedup 10
    python -m pc.simulation.run_simulator --duration 24h --speedup 0 --no-mqtt   # offline, max speed
    python -m pc.simulation.run_simulator --mode reference-coupled --run-id coupled-001 --duration 2h

Modes: "standalone" (default, thermal model) and "reference-coupled" (Task 3.2): the TRUE temperature follows the
smoothed PHYSICAL ESP8266/DHT11 reading (pc/simulation/reference_coupling.py), real time only (speedup 1), MQTT user
simreader (read-only). The DHT11 values used are logged separately to <run_dir>/reference_coupling.csv.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import json
import logging
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, TextIO

from pc.simulation.mqtt_publisher import MqttTransport, TelemetryPublisher, Transport
from pc.simulation.params import DEFAULT_SIMULATION_CONFIG, SimulationParams, load_simulation_params
from pc.simulation.refrigerator import Refrigerator, TrueState
from pc.simulation.reporting import REPORTED_TOPICS, IdentityReporter, Reporter
from shared.config_loader import REPO_ROOT, AppConfig, ConfigError, load_config, load_credentials
from shared.timeutil import utc_now, utc_now_iso

log = logging.getLogger("run_simulator")

GROUND_TRUTH_FIELDS = ["wall_time"] + [f.name for f in dataclasses.fields(TrueState)]
_DURATION_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*$")
_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> float:
    """'1800' / '90s' / '30m' / '24h' / '7d' -> seconds."""
    m = _DURATION_RE.match(text)
    if not m:
        raise argparse.ArgumentTypeError(f"invalid duration {text!r} (use e.g. 1800, 30m, 24h, 7d)")
    seconds = float(m.group(1)) * _UNITS[m.group(2)]
    if seconds <= 0:
        raise argparse.ArgumentTypeError("duration must be > 0")
    return seconds


def git_info(repo: Path = REPO_ROOT) -> dict[str, Any]:
    def git(*args: str) -> str | None:
        try:
            return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=10,
                                  check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None

    commit = git("rev-parse", "HEAD")
    status = git("status", "--porcelain")
    return {
        "commit": commit or "no-commit",
        "dirty": bool(status) if status is not None else None,
        "branch": git("rev-parse", "--abbrev-ref", "HEAD") if commit else None,
        "source_sha256": source_fingerprint(repo),
    }


FINGERPRINT_GLOBS = ("pc/simulation/*.py", "shared/*.py", "shared/schemas/*.json", "shared/config/*.yaml")


def source_fingerprint(repo: Path = REPO_ROOT) -> str:
    """SHA-256 over the simulator/shared source files (path + content, line endings normalised).

    Identifies the exact code even without a git commit."""
    h = hashlib.sha256()
    files = sorted({p for g in FINGERPRINT_GLOBS for p in repo.glob(g) if p.is_file()})
    for p in files:
        h.update(p.relative_to(repo).as_posix().encode() + b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


class GroundTruthWriter:
    def __init__(self, path: Path) -> None:
        self._fh: TextIO = path.open("w", newline="", encoding="utf-8")
        self._w = csv.DictWriter(self._fh, fieldnames=GROUND_TRUTH_FIELDS)
        self._w.writeheader()
        self.rows = 0

    def write(self, state: TrueState, wall_time: str) -> None:
        row = {"wall_time": wall_time, **state.to_dict()}
        row["defrost_source"] = row["defrost_source"] or ""
        self._w.writerow(row)
        self._fh.flush()
        self.rows += 1

    def close(self) -> None:
        self._fh.close()


class NullTransport:
    """--no-mqtt: nothing is sent (messages are still built and logged locally)."""

    acked = 0
    unacked = 0

    def publish(self, topic: str, payload: str) -> int:
        return 0

    def close(self) -> None:
        pass


@dataclasses.dataclass
class RunResult:
    run_dir: Path
    steps: int
    published: dict[str, int]
    completed: bool


def prepare_run_dir(out_root: Path, run_id: str, overwrite: bool) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", run_id):
        raise ConfigError(f"invalid run_id {run_id!r} (letters, digits, '_', '.', '-'; max 64)")
    run_dir = out_root / run_id
    if run_dir.exists() and any(run_dir.iterdir()):
        if not overwrite:
            raise ConfigError(f"run folder already exists: {run_dir} (use another --run-id or --overwrite)")
        shutil.rmtree(run_dir)
    (run_dir / "config").mkdir(parents=True, exist_ok=True)
    return run_dir


def run(
    params: SimulationParams,
    app: AppConfig,
    run_id: str,
    duration_s: float,
    speedup: float,
    run_dir: Path,
    transport: Transport,
    reporter: Reporter | None = None,
    stop_flag: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    fridge: Refrigerator | None = None,
    on_step: Callable[[TrueState, str], None] | None = None,
) -> RunResult:
    reporter = reporter or IdentityReporter()
    fridge = fridge or Refrigerator(params)
    publisher = TelemetryPublisher(transport, dict(app.topics), app.device_id, run_id)
    n_steps = int(round(duration_s / params.dt_s))
    wall_per_step = params.dt_s / speedup if speedup > 0 else 0.0
    gt = GroundTruthWriter(run_dir / "ground_truth.csv")
    published = {name: 0 for name in REPORTED_TOPICS}
    completed = False
    start = monotonic()
    log.info("run %s: %d steps of %.0f s (%.1f sim-h), speedup %g -> %.1f wall-min",
             run_id, n_steps, params.dt_s, n_steps * params.dt_s / 3600, speedup,
             n_steps * wall_per_step / 60)
    try:
        with (run_dir / "published_messages.jsonl").open("w", encoding="utf-8") as sent_log:
            for k in range(1, n_steps + 1):
                if stop_flag():
                    break
                state = fridge.step()
                wall = utc_now_iso()
                gt.write(state, wall)
                if on_step is not None:
                    on_step(state, wall)
                for name, values in reporter.report(state).items():
                    topic, payload, rc = publisher.publish(name, state.sim_time_s, values)
                    sent_log.write(json.dumps({"topic": topic, "publish_rc": rc, "payload": payload},
                                              separators=(",", ":")) + "\n")
                    published[name] = published.get(name, 0) + 1
                sent_log.flush()
                if k % max(1, n_steps // 10) == 0:
                    log.info("step %d/%d  sim %.0f min  T_true %.2f C  comp %d  defrost %d", k, n_steps,
                             state.sim_time_s / 60, state.true_temperature_c, state.compressor_actual,
                             state.defrost_actual)
                deadline = start + k * wall_per_step
                while not stop_flag():
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    sleep(min(0.2, remaining))
            else:
                completed = True
    finally:
        gt.close()
    return RunResult(run_dir, gt.rows, published, completed)


def write_metadata(run_dir: Path, meta: dict[str, Any]) -> None:
    (run_dir / "run_metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the SIMULATED refrigerator and publish telemetry (Task 1.2).")
    ap.add_argument("--run-id", default=None, help="run id (default sim-<UTC timestamp>)")
    ap.add_argument("--duration", type=parse_duration, default=parse_duration("1h"),
                    help="SIMULATED duration: seconds or with unit s/m/h/d (default 1h)")
    ap.add_argument("--speedup", type=float, default=None,
                    help="sim-seconds per wall-second (default from simulation.yaml; 0 = as fast as possible)")
    ap.add_argument("--seed", type=int, default=None, help="override simulation.seed")
    ap.add_argument("--config", default=None, help="simulation YAML (default shared/config/simulation.yaml)")
    ap.add_argument("--app-config", default=None, help="app YAML (default shared/config/default.yaml)")
    ap.add_argument("--secrets", default=None, help="secrets env file (default shared/config/secrets.env)")
    ap.add_argument("--out-root", default=str(REPO_ROOT / "datasets" / "baseline"), help="parent folder of the run folder")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing run folder")
    ap.add_argument("--no-mqtt", action="store_true", help="do not publish (ground truth + local message log only)")
    ap.add_argument("--mode", choices=["standalone", "reference-coupled"], default="standalone",
                    help="reference-coupled: TRUE temperature follows the physical DHT11 (Task 3.2); real time only")
    ap.add_argument("--coupling-window", type=float, default=60.0,
                    help="reference-coupled: moving-average window over DHT11 readings [s] (default 60)")
    ap.add_argument("--coupling-max-age", type=float, default=30.0,
                    help="reference-coupled: hold the last value if no valid reading for this long [s] (default 30)")
    ap.add_argument("--physical-setup", default=None,
                    help="reference-coupled: where the DHT11 is (e.g. 'room air, desk'); saved in run_metadata.json")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)
    coupled = args.mode == "reference-coupled"

    logging.basicConfig(level=args.log_level.upper(),
                        format="%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s: %(message)s",
                        datefmt="%Y-%m-%dT%H:%M:%S")
    logging.Formatter.converter = time.gmtime

    try:
        sim_cfg_path = Path(args.config) if args.config else DEFAULT_SIMULATION_CONFIG
        params = load_simulation_params(sim_cfg_path)
        if args.seed is not None:
            params = dataclasses.replace(params, seed=args.seed)
        speedup = params.speedup if args.speedup is None else args.speedup
        if speedup < 0:
            raise ConfigError("--speedup must be >= 0")
        if coupled and (speedup != 1 or args.no_mqtt):
            raise ConfigError("--mode reference-coupled needs real time (--speedup 1) and MQTT (no --no-mqtt)")
        if coupled and args.out_root == ap.get_default("out_root"):
            args.out_root = str(REPO_ROOT / "datasets" / "reference")
        params = dataclasses.replace(params, speedup=speedup)
        app = load_config(args.app_config)
        run_id = args.run_id or f"sim-{utc_now().strftime('%Y%m%dT%H%M%SZ')}"
        run_dir = prepare_run_dir(Path(args.out_root), run_id, args.overwrite)
        creds = None if args.no_mqtt else load_credentials("simulator", args.secrets)
        ref_creds = load_credentials("simreader", args.secrets) if coupled else None
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    shutil.copy2(sim_cfg_path, run_dir / "config" / "simulation.yaml")
    shutil.copy2(app.source_path, run_dir / "config" / "default.yaml")
    (run_dir / "config" / "params_resolved.json").write_text(json.dumps(params.to_dict(), indent=2) + "\n",
                                                             encoding="utf-8")
    meta: dict[str, Any] = {
        "run_id": run_id,
        "data_origin": "simulated",
        "description": ("Normal operation of the SIMULATED refrigerator; no attacks (Part 1)." if not coupled else
                        "REFERENCE-COUPLED run (Task 3.2): SIMULATED refrigerator whose true temperature follows the "
                        "smoothed PHYSICAL ESP8266/DHT11 reading; no attacks."),
        "mode": args.mode,
        "physical_setup": args.physical_setup if coupled else None,
        "reference_coupling": None if not coupled else {
            "source_topic": app.topics["reference"], "mqtt_user": "simreader",
            "device_ids": list(app.known_devices.get("reference", ())),
            "smoothing": "moving average of valid (status ok) DHT11 readings received in the last window_s",
            "window_s": args.coupling_window, "max_age_s": args.coupling_max_age,
            "stale_behaviour": "true temperature held at the last coupled value",
            "physical_data_file": "reference_coupling.csv (PHYSICAL DHT11 values, kept separate from ground truth)",
        },
        "attack": None,
        "started_utc": utc_now_iso(),
        "duration_sim_s": args.duration,
        "dt_s": params.dt_s,
        "speedup": speedup,
        "seed": params.seed,
        "reporter": IdentityReporter.name,
        "device_id": app.device_id,
        "mqtt": None if args.no_mqtt else {"host": app.broker.host, "port": app.broker.port, "qos": app.broker.qos,
                                           "user": "simulator", "topics": {k: app.topics[k] for k in REPORTED_TOPICS}},
        "timestamp_semantics": "payload 'timestamp' = UTC wall-clock publish time; 'sim_time_s' = simulated time",
        "git": git_info(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "argv": sys.argv[1:] if argv is None else argv,
        "files": ["ground_truth.csv", "published_messages.jsonl", "config/simulation.yaml",
                  "config/default.yaml", "config/params_resolved.json"],
    }
    write_metadata(run_dir, meta)

    stop = {"flag": False}

    def _stop(*_: Any) -> None:
        log.info("stop requested")
        stop["flag"] = True

    signal.signal(signal.SIGINT, _stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop)

    transport: Any
    if args.no_mqtt:
        transport = NullTransport()
    else:
        transport = MqttTransport(app.broker.host, app.broker.port, creds, client_id=f"coldchain-sim-{run_id}",
                                  qos=app.broker.qos, keepalive_s=app.broker.keepalive_s)
        if not transport.wait_connected(10):
            log.warning("not connected after 10 s; messages are queued until the broker is reachable")

    fridge: Refrigerator | None = None
    on_step: Callable[[TrueState, str], None] | None = None
    subscriber: Any = None
    coupling_fh: Any = None
    if coupled:
        from pc.simulation.reference_coupling import ReferenceCoupledRefrigerator, ReferenceSmoother
        from pc.simulation.reference_subscriber import ReferenceSubscriber
        from shared.message_schemas import MessageValidator

        smoother = ReferenceSmoother(args.coupling_window, args.coupling_max_age)
        subscriber = ReferenceSubscriber(app.broker.host, app.broker.port, ref_creds, app.topics["reference"],
                                         list(app.known_devices.get("reference", ())), smoother,
                                         client_id=f"coldchain-simreader-{run_id}", validator=MessageValidator(app))
        log.info("waiting up to 60 s for a valid DHT11 reading on %s ...", app.topics["reference"])
        if not subscriber.wait_first_reading(60):
            log.error("no valid reference reading within 60 s (is the ESP8266 publishing with status ok?)")
            subscriber.close()
            transport.close()
            return 2
        first = smoother.sample()
        fridge = ReferenceCoupledRefrigerator(params, smoother, initial_temperature_c=first.smoothed_c)
        coupling_fh = (run_dir / "reference_coupling.csv").open("w", newline="", encoding="utf-8")
        cw = csv.writer(coupling_fh)
        cw.writerow(["wall_time", "step", "sim_time_s", "coupling_status", "smoothed_reference_c", "n_in_window",
                     "latest_reference_c", "latest_age_s", "latest_receive_time", "latest_boot_id",
                     "latest_sequence", "latest_esp_timestamp", "true_temperature_c", "measured_temperature_c"])
        meta["files"].append("reference_coupling.csv")
        cfr = fridge

        def on_step(state: TrueState, wall: str) -> None:
            s = cfr.last_sample
            lt = s.latest if s else None
            cw.writerow([wall, state.step, state.sim_time_s, s.status if s else "", s.smoothed_c if s else "",
                         s.n_in_window if s else 0, lt.temperature_c if lt else "",
                         round(s.latest_age_s, 3) if s and s.latest_age_s is not None else "",
                         lt.receive_time if lt else "", lt.boot_id if lt else "", lt.sequence if lt else "",
                         (lt.timestamp or "") if lt else "", state.true_temperature_c, state.measured_temperature_c])
            coupling_fh.flush()

    result = run(params, app, run_id, args.duration, speedup, run_dir, transport, stop_flag=lambda: stop["flag"],
                 fridge=fridge, on_step=on_step)
    transport.close()
    if subscriber is not None:
        subscriber.close()
        coupling_fh.close()
        meta["reference_coupling"].update(readings_used=subscriber.smoother.received,
                                          readings_rejected=subscriber.smoother.rejected)

    meta.update(
        finished_utc=utc_now_iso(),
        completed=result.completed,
        steps=result.steps,
        published=result.published,
        acknowledged_total=getattr(transport, "acked", None),
        unacknowledged_total=getattr(transport, "unacked", None),
    )
    write_metadata(run_dir, meta)
    log.info("done: %s steps=%d published=%s acked=%s unacked=%s -> %s", "completed" if result.completed else "STOPPED EARLY",
             result.steps, result.published, meta["acknowledged_total"], meta["unacknowledged_total"], run_dir)
    return 0 if result.completed else 1


if __name__ == "__main__":
    sys.exit(main())
