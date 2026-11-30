"""Capture legitimate telemetry for the replay attack (Task 2.3, PROJECT_PLAN 2.3).

A capture is two files in datasets/attacks/captures/:
  <capture_id>.jsonl      one record per captured message, in original order:
                          index, topic, topic_name, payload_text (the EXACT bytes that were on the wire, UTF-8),
                          original_sequence, original_timestamp, original_sim_time_s,
                          original_receive_time (+ receive_clock: "pi" = Pi DB receive_time, "pc" = this PC)
  <capture_id>.meta.json  source, segment, counts, timing, sha256 of the .jsonl (checked on every load)

Sources:
  from-run  a recorded run's own message log (published_messages.jsonl or sent_messages.jsonl, legitimate
            simulator messages only), joined with the Pi receive times from its export
            (received_primary_temperature.csv) when present.
      python -m pc.attacks.capture from-run datasets/baseline/baseline-001 --from-sim-s 1800 --to-sim-s 14400 \
          --capture-id cap-baseline001-primary-0030-0400
  live      subscribe as MQTT user `admin` (operator account, read access to lab/#) and record what arrives.
            Stands in for a passive eavesdropper on the broker's traffic; the `attacker` account itself
            cannot subscribe (ACL).
      python -m pc.attacks.capture live --capture-id cap-live-001 --seconds 60

All captured values are SIMULATED telemetry.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import statistics
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shared.config_loader import DEFAULT_CONFIG_PATH, REPO_ROOT, load_config, load_credentials
from shared.timeutil import utc_now_iso

CAPTURE_DIR = REPO_ROOT / "datasets" / "attacks" / "captures"
CAPTURE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
TOPIC_NAME = "primary"
RECEIVED_FILE = {"primary": "received_primary_temperature.csv"}


def wire_text(payload: dict[str, Any]) -> str:
    """The exact serialization the simulator and the attack runner put on the wire."""
    return json.dumps(payload, separators=(",", ":"))


@dataclass(frozen=True)
class Capture:
    capture_id: str
    meta: dict[str, Any]
    records: tuple[dict[str, Any], ...]

    @property
    def payloads(self) -> list[dict[str, Any]]:
        return [json.loads(r["payload_text"]) for r in self.records]


def capture_paths(capture_id: str, directory: Path | None = None) -> tuple[Path, Path]:
    if not CAPTURE_ID_RE.fullmatch(capture_id):
        raise ValueError(f"invalid capture_id {capture_id!r} (letters, digits, _ . -)")
    d = directory or CAPTURE_DIR
    return d / f"{capture_id}.jsonl", d / f"{capture_id}.meta.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_capture(capture_id: str, directory: Path | None = None) -> Capture:
    data, meta_p = capture_paths(capture_id, directory)
    if not data.exists() or not meta_p.exists():
        raise FileNotFoundError(f"capture {capture_id!r} not found in {data.parent} (create it with pc.attacks.capture)")
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    digest = _sha256(data)
    if digest != meta.get("sha256"):
        raise ValueError(f"capture {capture_id!r} was modified: sha256 {digest} != {meta.get('sha256')} in meta")
    records = tuple(json.loads(line) for line in data.read_text(encoding="utf-8").splitlines() if line.strip())
    if len(records) != meta.get("count"):
        raise ValueError(f"capture {capture_id!r}: {len(records)} records, meta says {meta.get('count')}")
    return Capture(capture_id, meta, records)


def write_capture(capture_id: str, records: list[dict[str, Any]], source: dict[str, Any],
                  directory: Path | None = None, overwrite: bool = False) -> Capture:
    if not records:
        raise ValueError("nothing captured")
    data, meta_p = capture_paths(capture_id, directory)
    if (data.exists() or meta_p.exists()) and not overwrite:
        raise FileExistsError(f"capture {capture_id!r} exists (use --overwrite)")
    data.parent.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(records):
        r["index"] = i
    data.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records),
                    encoding="utf-8", newline="\n")
    sims = [r["original_sim_time_s"] for r in records if r.get("original_sim_time_s") is not None]
    diffs = [b - a for a, b in zip(sims, sims[1:])]
    interval = statistics.median(diffs) if diffs else None
    meta = {
        "capture_id": capture_id,
        "data_origin": "simulated",
        "created_utc": utc_now_iso(),
        "tool": "pc.attacks.capture",
        "source": source,
        "topic": records[0]["topic"],
        "topic_name": records[0]["topic_name"],
        "count": len(records),
        "first_original_sim_time_s": sims[0] if sims else None,
        "last_original_sim_time_s": sims[-1] if sims else None,
        "interval_sim_s": interval,
        "gaps": sum(1 for d in diffs if interval and d > 1.5 * interval),
        "first_original_timestamp": records[0].get("original_timestamp"),
        "last_original_timestamp": records[-1].get("original_timestamp"),
        "receive_clock": records[0].get("receive_clock"),
        "sha256": _sha256(data),
    }
    meta_p.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    return load_capture(capture_id, directory)


def _record(topic: str, topic_name: str, text: str, receive_time: str | None, clock: str | None) -> dict[str, Any]:
    p = json.loads(text)
    return {"index": None, "topic": topic, "topic_name": topic_name, "payload_text": text,
            "original_sequence": p.get("sequence"), "original_timestamp": p.get("timestamp"),
            "original_sim_time_s": p.get("sim_time_s"), "original_receive_time": receive_time, "receive_clock": clock}


def from_run(run_dir: Path, from_sim_s: float, to_sim_s: float, topic_name: str = TOPIC_NAME) -> tuple[
        list[dict[str, Any]], dict[str, Any]]:
    """Legitimate messages of `topic_name` with from_sim_s <= sim_time_s < to_sim_s, in publish order."""
    app = load_config(DEFAULT_CONFIG_PATH)
    topic = app.topics[topic_name]
    msgs = run_dir / "published_messages.jsonl"
    legit_only = False
    if not msgs.exists():
        msgs, legit_only = run_dir / "sent_messages.jsonl", True
    if not msgs.exists():
        raise FileNotFoundError(f"{run_dir} has neither published_messages.jsonl nor sent_messages.jsonl")
    received: dict[tuple[str, int], str] = {}
    rx = run_dir / RECEIVED_FILE[topic_name]
    if rx.exists():
        with rx.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                received.setdefault((row["run_id"], int(row["sequence"])), row["receive_time"])
    out = []
    with msgs.open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("topic") != topic or not r.get("payload") or r.get("published") is False:
                continue
            if legit_only and r.get("source") != "simulator":
                continue
            p = r["payload"]
            if not (from_sim_s <= p["sim_time_s"] < to_sim_s):
                continue
            rt = received.get((p["run_id"], p["sequence"]))
            out.append(_record(topic, topic_name, wire_text(p), rt, "pi" if rt else None))
    try:
        rel = run_dir.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        rel = str(run_dir)
    source = {"kind": "run", "run_dir": rel, "file": msgs.name,
              "run_id": json.loads(out[0]["payload_text"])["run_id"] if out else None,
              "sim_range_s": [from_sim_s, to_sim_s],
              "receive_times_from": RECEIVED_FILE[topic_name] if received else None,
              "legitimate_messages_only": True}
    return out, source


class LiveRecorder:
    """paho on_message target; kept separate so it can be unit-tested without a broker."""

    def __init__(self, topic: str, topic_name: str, max_messages: int | None = None) -> None:
        self.topic, self.topic_name, self.max = topic, topic_name, max_messages
        self.records: list[dict[str, Any]] = []
        self.skipped = 0
        self.done = threading.Event()

    def on_message(self, client: Any, userdata: Any, msg: Any) -> None:
        if self.done.is_set() or msg.topic != self.topic:
            return
        receive_time = utc_now_iso()
        try:
            text = msg.payload.decode("utf-8")
            if not isinstance(json.loads(text), dict):
                raise ValueError
        except (UnicodeDecodeError, ValueError):
            self.skipped += 1
            return
        self.records.append(_record(msg.topic, self.topic_name, text, receive_time, "pc"))
        if self.max and len(self.records) >= self.max:
            self.done.set()


def live(seconds: float, topic_name: str = TOPIC_NAME, max_messages: int | None = None,
         secrets: str | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import paho.mqtt.client as mqtt
    from paho.mqtt.enums import CallbackAPIVersion

    app = load_config(DEFAULT_CONFIG_PATH)
    topic = app.topics[topic_name]
    creds = load_credentials("admin", secrets)
    rec = LiveRecorder(topic, topic_name, max_messages)
    client = mqtt.Client(callback_api_version=CallbackAPIVersion.VERSION2, client_id=f"coldchain-capture-{int(time.time())}")
    client.username_pw_set(creds.username, creds.password)
    subscribed = threading.Event()
    client.on_connect = lambda c, u, f, rc, p: (c.subscribe(topic, qos=1), None)[1]
    client.on_subscribe = lambda c, u, mid, rcs, p: subscribed.set()
    client.on_message = rec.on_message
    client.connect(app.broker.host, app.broker.port, keepalive=30)
    client.loop_start()
    try:
        if not subscribed.wait(10):
            raise RuntimeError("could not subscribe (broker unreachable or ACL?)")
        started = utc_now_iso()
        rec.done.wait(seconds)
        finished = utc_now_iso()
    finally:
        client.loop_stop()
        client.disconnect()
    source = {"kind": "live", "broker": f"{app.broker.host}:{app.broker.port}", "mqtt_user_role": "admin",
              "topic": topic, "started_utc_pc": started, "finished_utc_pc": finished, "seconds": seconds,
              "max_messages": max_messages, "skipped_non_json": rec.skipped,
              "run_ids_seen": sorted({json.loads(r["payload_text"]).get("run_id") for r in rec.records}),
              "legitimate_messages_only": False,
              "note": "records whatever was published on the topic during the capture (normally the device only)"}
    return rec.records, source


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("from-run", help="capture from a recorded run")
    a.add_argument("run_dir")
    a.add_argument("--from-sim-s", type=float, required=True)
    a.add_argument("--to-sim-s", type=float, required=True)
    b = sub.add_parser("live", help="capture live as MQTT user admin")
    b.add_argument("--seconds", type=float, required=True)
    b.add_argument("--max-messages", type=int)
    b.add_argument("--secrets")
    for p in (a, b):
        p.add_argument("--capture-id", required=True)
        p.add_argument("--topic", default=TOPIC_NAME, choices=["primary"])
        p.add_argument("--out-dir", default=str(CAPTURE_DIR))
        p.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    capture_paths(args.capture_id)  # validate the id before doing any work
    if args.cmd == "from-run":
        records, source = from_run(Path(args.run_dir), args.from_sim_s, args.to_sim_s, args.topic)
    else:
        records, source = live(args.seconds, args.topic, args.max_messages, args.secrets)
    cap = write_capture(args.capture_id, records, source, Path(args.out_dir), args.overwrite)
    m = cap.meta
    print(f"capture {cap.capture_id}: {m['count']} messages, sim {m['first_original_sim_time_s']}.."
          f"{m['last_original_sim_time_s']} s, timestamps {m['first_original_timestamp']}..{m['last_original_timestamp']}, "
          f"gaps {m['gaps']}, sha256 {m['sha256'][:16]}... -> {Path(args.out_dir) / (cap.capture_id + '.jsonl')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
