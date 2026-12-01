"""Defense 1: sensor integrity (Task 3.3, PROJECT_PLAN.md 3.2, Pi part).

Four isolated detectors (each its own entry in raspberry_pi/config/detection.yaml, each with its own alert types):

  reference_check   reference_disagreement  primary vs the PHYSICAL ESP8266/DHT11 reference, both smoothed (rolling
                                            median over window_s), |diff| > tolerance_c in K of the last N comparisons
                    reference_unavailable   no reference message for > unavailable_after_s, or sensor_status
                                            disconnected / invalid: SENSOR AVAILABILITY (low severity). While active,
                                            the comparison is suspended (never becomes a spoofing alert)
                    reference_available     (info) the reference is usable again, with the outage duration
  timestamp_check   stale_timestamp         payload timestamp older than receive_time - max_past_skew_s or newer than
                                            receive_time + max_future_skew_s
                    reference_time_unsynced (info, once per device) the ESP8266 has no NTP time yet (timestamp null):
                                            its receive time is used instead
  sequence_check    sequence_anomaly        repeated / decreasing / jumping sequence per stream; a stream is
                                            (topic, device_id, run_id) for the simulator and (topic, device_id,
                                            boot_id) for the ESP8266, so a reboot (new boot_id) starts a new stream
  duplicate_check   duplicate_payload       a message identical to one seen before (values + timestamp + envelope);
                                            on the reference topic only (boot_id, sequence, timestamp) is used, never
                                            the temperature: the DHT11 repeats the same value all the time
                    replay_segment          heuristic: segment_length consecutive primary temperatures that exactly
                                            repeat a segment seen earlier (natural sensor noise makes this ~impossible)

Time: everything uses the Pi receive_time of the messages (deterministic: replay == live). The detect service adds a
`tick` message every few seconds (logged in the detect input log like every message) so that "no reference message
for 45 s" is noticed even when no other message arrives.
Alert rate: per key, at most one alert per realert_s of receive time while a condition lasts; the evidence counts the
suppressed occurrences. Bounded state everywhere.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import OrderedDict, deque
from collections.abc import Iterable
from datetime import datetime
from statistics import median
from typing import Any

from raspberry_pi.alerts.schema import AlertDraft
from raspberry_pi.detection.base import Detector
from raspberry_pi.mqtt.ingestion import IngestedMessage

MAX_KEYS = 1000
TICK = "tick"


def epoch(iso: str) -> float:
    """UTC ISO-8601 'Z' -> epoch seconds."""
    return datetime.fromisoformat(iso[:-1] + "+00:00" if iso.endswith("Z") else iso).timestamp()


class RateLimiter:
    """At most one alert per key every realert_s; counts what was suppressed in between."""

    def __init__(self, realert_s: float) -> None:
        self.realert_s = realert_s
        self.last: OrderedDict[Any, float] = OrderedDict()
        self.suppressed: dict[Any, int] = {}

    def allow(self, key: Any, t: float) -> tuple[bool, int]:
        last = self.last.get(key)
        if last is not None and t - last < self.realert_s:
            self.suppressed[key] = self.suppressed.get(key, 0) + 1
            return False, 0
        self.last[key] = t
        self.last.move_to_end(key)
        n = self.suppressed.pop(key, 0)
        if len(self.last) > MAX_KEYS:
            old, _ = self.last.popitem(last=False)
            self.suppressed.pop(old, None)
        return True, n


def _draft(msg: IngestedMessage, type_: str, severity: str, reason: str, evidence: dict[str, Any],
           refs: tuple[dict[str, Any], ...] | None = None) -> AlertDraft:
    return AlertDraft(type=type_, severity=severity, reason=reason, run_id=msg.run_id, timestamp=msg.receive_time,
                      evidence=evidence, triggering_messages=refs if refs is not None else (msg.ref(),),
                      sim_time_s=msg.sim_time_s)


# ----------------------------------------------------------------------------------------------------------- (a)+(e)
class ReferenceCheckDetector(Detector):
    name = "reference_check"
    version = "1"
    message_types = ("primary", "reference", TICK)

    def __init__(self, tolerance_c: float = 3.0, window_s: float = 60.0, max_ref_age_s: float = 30.0,
                 k: int = 4, n: int = 6, unavailable_after_s: float = 45.0, recover_ok_count: int = 2,
                 realert_s: float = 60.0, unavailable_realert_s: float = 600.0,
                 reference_device: str = "fridge01-esp8266-ref", agreement_source: str | None = None,
                 paired_run_id_pattern: str = ".*") -> None:
        if not (0 < k <= n) or tolerance_c <= 0 or window_s <= 0 or max_ref_age_s <= 0:
            raise ValueError("need 0 < k <= n, tolerance_c > 0, window_s > 0, max_ref_age_s > 0")
        super().__init__(tolerance_c=tolerance_c, window_s=window_s, max_ref_age_s=max_ref_age_s, k=k, n=n,
                         unavailable_after_s=unavailable_after_s, recover_ok_count=recover_ok_count,
                         realert_s=realert_s, unavailable_realert_s=unavailable_realert_s,
                         reference_device=reference_device, agreement_source=agreement_source,
                         paired_run_id_pattern=paired_run_id_pattern)
        # Task 3.6: primary runs that share the compartment with the reference (re.fullmatch on run_id). A real
        # installation uses ".*"; in the lab the DHT11 sits in room air, so only reference-coupled runs are paired.
        self.paired = re.compile(paired_run_id_pattern)
        self.skipped_unpaired = 0
        self.tol, self.window, self.max_age, self.k, self.n = tolerance_c, window_s, max_ref_age_s, k, n
        self.unavail_after, self.recover_ok = unavailable_after_s, recover_ok_count
        self.device = reference_device
        self.ref_ok: deque[tuple[float, float]] = deque()       # (receive epoch, temperature) of status-ok refs
        self.primary: deque[tuple[float, float]] = deque()      # (receive epoch, temperature)
        self.exceed: deque[bool] = deque(maxlen=n)
        self.last_ref_t: float | None = None                   # any reference message (armed after the first one)
        self.unavailable: dict[str, Any] | None = None          # active outage
        self.ok_streak = 0
        self.disagree_active = False
        self.rl = RateLimiter(realert_s)
        self.rl_unavail = RateLimiter(unavailable_realert_s)
        self.skipped_no_ref = 0
        self.skipped_unavailable = 0
        self.comparisons = 0

    # -- availability (e)
    def _start_outage(self, msg: IngestedMessage, t: float, cause: str, detail: dict[str, Any]) -> list[AlertDraft]:
        out: list[AlertDraft] = []
        if self.unavailable is None:
            self.unavailable = {"since": msg.receive_time, "since_t": t, "cause": cause}
            self.exceed.clear()
            self.disagree_active = False
        self.ok_streak = 0
        ok, supp = self.rl_unavail.allow("ref", t)
        if ok:
            dur = t - self.unavailable["since_t"]
            out.append(_draft(msg, "reference_unavailable", "low",
                              f"reference sensor unavailable ({cause}) for {dur:.0f} s: availability problem, "
                              "reference comparison suspended",
                              {"cause": cause, "since": self.unavailable["since"], "duration_s": round(dur, 1),
                               "suppressed_since_last_alert": supp, **detail}))
        return out

    def _availability(self, msg: IngestedMessage, t: float) -> list[AlertDraft]:
        out: list[AlertDraft] = []
        if msg.message_type == "reference" and msg.valid and msg.payload is not None:
            p = msg.payload
            if p.get("device_id") != self.device:
                return out
            self.last_ref_t = t
            status = p.get("sensor_status")
            if status in ("disconnected", "invalid"):
                out += self._start_outage(msg, t, f"sensor_status {status}",
                                          {"sensor_status": status, "boot_id": p.get("boot_id"),
                                           "consecutive_read_failures": p.get("consecutive_read_failures")})
            elif status == "ok":
                self.ok_streak += 1
                if self.unavailable is not None and self.ok_streak >= self.recover_ok:
                    dur = t - self.unavailable["since_t"]
                    out.append(_draft(msg, "reference_available", "info",
                                      f"reference sensor usable again after {dur:.0f} s ({self.unavailable['cause']})",
                                      {"cause": self.unavailable["cause"], "since": self.unavailable["since"],
                                       "outage_s": round(dur, 1), "ok_messages": self.ok_streak}))
                    self.unavailable = None
                    self.rl_unavail.last.clear()
            return out
        if self.last_ref_t is not None and t - self.last_ref_t > self.unavail_after:
            out += self._start_outage(msg, t, f"no reference message for > {self.unavail_after:g} s",
                                      {"last_reference_age_s": round(t - self.last_ref_t, 1)})
        return out

    # -- comparison (a)
    def _trim(self, buf: deque[tuple[float, float]], t: float) -> None:
        while buf and t - buf[0][0] > self.window:
            buf.popleft()

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        t = epoch(msg.receive_time)
        out = self._availability(msg, t)
        p = msg.payload
        if not msg.valid or p is None:
            return out
        if msg.message_type == "reference":
            if p.get("device_id") == self.device and p.get("sensor_status") == "ok":
                self.ref_ok.append((t, float(p["temperature_c"])))
            self._trim(self.ref_ok, t)
            return out
        if msg.message_type != "primary":
            return out
        if not self.paired.fullmatch(str(p.get("run_id", ""))):
            self.skipped_unpaired += 1   # not co-located with the reference: no comparison (see the config)
            return out
        temp = float(p["temperature_c"])
        self.primary.append((t, temp))
        self._trim(self.primary, t)
        self._trim(self.ref_ok, t)
        if self.unavailable is not None:
            self.skipped_unavailable += 1
            return out
        if not self.ref_ok or t - self.ref_ok[-1][0] > self.max_age:
            self.skipped_no_ref += 1   # no fresh ok reference: availability, not attack evidence
            return out
        self.comparisons += 1
        p_s = median(v for _, v in self.primary)
        r_s = median(v for _, v in self.ref_ok)
        diff = p_s - r_s
        self.exceed.append(abs(diff) > self.tol)
        hits = sum(self.exceed)
        if hits >= self.k:
            ok, supp = self.rl.allow("disagree", t)
            first = not self.disagree_active
            self.disagree_active = True
            if ok:
                out.append(_draft(msg, "reference_disagreement", "high",
                                  f"primary disagrees with the physical reference: smoothed {p_s:.2f} vs {r_s:.2f} C "
                                  f"(|diff| {abs(diff):.2f} > {self.tol:g} C in {hits} of the last {len(self.exceed)})",
                                  {"primary_raw_c": temp, "reference_raw_c": self.ref_ok[-1][1],
                                   "primary_smoothed_c": round(p_s, 3), "reference_smoothed_c": round(r_s, 3),
                                   "difference_c": round(diff, 3), "tolerance_c": self.tol, "window_s": self.window,
                                   "k": self.k, "n": self.n, "exceed_count": hits,
                                   "reference_age_s": round(t - self.ref_ok[-1][0], 2),
                                   "primary_samples": len(self.primary), "reference_samples": len(self.ref_ok),
                                   "episode_start": first, "suppressed_since_last_alert": supp}))
        elif hits == 0:
            self.disagree_active = False
        return out


# --------------------------------------------------------------------------------------------------------------- (b)
class TimestampCheckDetector(Detector):
    name = "timestamp_check"
    version = "1"
    message_types = ("primary", "controller", "energy", "reference")

    def __init__(self, max_past_skew_s: float = 30.0, max_future_skew_s: float = 10.0, realert_s: float = 60.0) -> None:
        if max_past_skew_s <= 0 or max_future_skew_s <= 0:
            raise ValueError("skews must be > 0")
        super().__init__(max_past_skew_s=max_past_skew_s, max_future_skew_s=max_future_skew_s, realert_s=realert_s)
        self.past, self.future = max_past_skew_s, max_future_skew_s
        self.rl = RateLimiter(realert_s)
        self.unsynced_seen: set[str] = set()

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        p = msg.payload
        if not msg.valid or p is None:
            return []
        dev = str(p.get("device_id"))
        ts = p.get("timestamp")
        if ts is None:
            if msg.message_type == "reference" and p.get("time_synced") is False and dev not in self.unsynced_seen:
                self.unsynced_seen.add(dev)
                return [_draft(msg, "reference_time_unsynced", "info",
                               f"{dev} has no NTP time yet (timestamp null); its messages are timed by the Pi "
                               "receive time (reported once)", {"device_id": dev, "boot_id": p.get("boot_id")})]
            return []
        t = epoch(msg.receive_time)
        skew = t - epoch(ts)   # > 0: timestamp in the past
        if -self.future <= skew <= self.past:
            return []
        kind = "old" if skew > 0 else "future"
        ok, supp = self.rl.allow((msg.topic, dev, msg.run_id, kind), t)
        if not ok:
            return []
        return [_draft(msg, "stale_timestamp", "high",
                       f"{msg.message_type} timestamp {ts} is {abs(skew):.1f} s "
                       f"{'older than' if kind == 'old' else 'ahead of'} the Pi receive time",
                       {"timestamp": ts, "receive_time": msg.receive_time, "skew_s": round(skew, 3), "direction": kind,
                        "max_past_skew_s": self.past, "max_future_skew_s": self.future, "device_id": dev,
                        "suppressed_since_last_alert": supp})]


# --------------------------------------------------------------------------------------------------------------- (c)
class _Stream:
    __slots__ = ("max_seq", "recent")

    def __init__(self, seq: int) -> None:
        self.max_seq = seq
        self.recent: OrderedDict[int, None] = OrderedDict({seq: None})


class SequenceCheckDetector(Detector):
    name = "sequence_check"
    version = "1"
    message_types = ("primary", "controller", "energy", "reference")

    def __init__(self, max_gap: int = 2, recent_window: int = 2000, realert_s: float = 60.0) -> None:
        if max_gap < 0 or recent_window < 1:
            raise ValueError("max_gap >= 0, recent_window >= 1")
        super().__init__(max_gap=max_gap, recent_window=recent_window, realert_s=realert_s)
        self.max_gap, self.recent_n = max_gap, recent_window
        self.streams: OrderedDict[tuple[Any, ...], _Stream] = OrderedDict()
        self.rl = RateLimiter(realert_s)

    @staticmethod
    def stream_key(msg: IngestedMessage) -> tuple[Any, ...]:
        p = msg.payload or {}
        epoch_id = p.get("boot_id") if msg.message_type == "reference" else msg.run_id
        return (msg.topic, p.get("device_id"), epoch_id)

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        seq = msg.sequence
        if not msg.valid or seq is None:
            return []
        key = self.stream_key(msg)
        s = self.streams.get(key)
        if s is None:   # first message of a stream (new run_id / new ESP8266 boot_id): nothing to compare
            self.streams[key] = _Stream(seq)
            if len(self.streams) > MAX_KEYS:
                self.streams.popitem(last=False)
            return []
        self.streams.move_to_end(key)
        kind = None
        if seq in s.recent:
            kind = "repeated"
        elif seq < s.max_seq:
            kind = "decreasing"
        elif seq > s.max_seq + 1 + self.max_gap:
            kind = "jump"
        prev = s.max_seq
        s.max_seq = max(s.max_seq, seq)
        s.recent[seq] = None
        if len(s.recent) > self.recent_n:
            s.recent.popitem(last=False)
        if kind is None:
            return []
        ok, supp = self.rl.allow((key, kind), epoch(msg.receive_time))
        if not ok:
            return []
        return [_draft(msg, "sequence_anomaly", "medium",
                       f"{kind} sequence on {msg.message_type} ({key[1]}, {'boot' if msg.message_type == 'reference' else 'run'} "
                       f"{key[2]}): got {seq} after max {prev}",
                       {"kind": kind, "sequence": seq, "previous_max": prev, "max_gap": self.max_gap,
                        "stream": {"topic": key[0], "device_id": key[1], "run_or_boot_id": key[2]},
                        "suppressed_since_last_alert": supp})]


# --------------------------------------------------------------------------------------------------------------- (d)
class DuplicateCheckDetector(Detector):
    name = "duplicate_check"
    version = "1"
    message_types = ("primary", "controller", "energy", "reference")

    def __init__(self, window_messages: int = 50000, segment_length: int = 6, segment_history: int = 50000,
                 segment_topics: tuple[str, ...] | list[str] = ("primary",), realert_s: float = 60.0) -> None:
        if window_messages < 1 or segment_length < 2 or segment_history < 1:
            raise ValueError("window_messages >= 1, segment_length >= 2, segment_history >= 1")
        super().__init__(window_messages=window_messages, segment_length=segment_length,
                         segment_history=segment_history, segment_topics=list(segment_topics), realert_s=realert_s)
        self.window_n, self.seg_len, self.seg_hist = window_messages, segment_length, segment_history
        self.seg_types = tuple(segment_topics)
        self.seen: OrderedDict[str, str] = OrderedDict()          # fingerprint -> receive_time first seen
        self.streams: OrderedDict[tuple[Any, ...], deque[float]] = OrderedDict()
        self.segments: OrderedDict[str, str] = OrderedDict()      # segment hash -> receive_time first seen
        self.rl = RateLimiter(realert_s)

    @staticmethod
    def fingerprint(msg: IngestedMessage) -> str:
        p = msg.payload or {}
        if msg.message_type == "reference":
            # NEVER the temperature: the DHT11 repeats the same value; identity = boot + sequence + timestamp
            ident: Any = [p.get("device_id"), p.get("boot_id"), p.get("sequence"), p.get("timestamp")]
        else:
            ident = p   # values + timestamp + envelope
        raw = json.dumps([msg.topic, ident], sort_keys=True, separators=(",", ":"))
        return hashlib.sha1(raw.encode()).hexdigest()[:20]

    def _remember(self, d: OrderedDict[str, str], k: str, v: str, cap: int) -> None:
        d[k] = v
        if len(d) > cap:
            d.popitem(last=False)

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        p = msg.payload
        if not msg.valid or p is None:
            return []
        out: list[AlertDraft] = []
        t = epoch(msg.receive_time)
        fp = self.fingerprint(msg)
        first_seen = self.seen.get(fp)
        if first_seen is not None:
            ok, supp = self.rl.allow(("dup", msg.topic, p.get("device_id")), t)
            if ok:
                out.append(_draft(msg, "duplicate_payload", "high",
                                  f"duplicate {msg.message_type} message (first seen {first_seen})",
                                  {"fingerprint": fp, "first_seen": first_seen, "sequence": msg.sequence,
                                   "timestamp": p.get("timestamp"),
                                   "identity": "boot_id+sequence+timestamp" if msg.message_type == "reference"
                                   else "full payload (values+timestamp+envelope)",
                                   "suppressed_since_last_alert": supp}))
        else:
            self._remember(self.seen, fp, msg.receive_time, self.window_n)
        if msg.message_type in self.seg_types and msg.message_type != "reference":
            out += self._segment(msg, p, t)
        return out

    def _segment(self, msg: IngestedMessage, p: dict[str, Any], t: float) -> list[AlertDraft]:
        key = (msg.topic, p.get("device_id"), msg.run_id)
        buf = self.streams.get(key)
        if buf is None:
            buf = self.streams[key] = deque(maxlen=self.seg_len)
            if len(self.streams) > MAX_KEYS:
                self.streams.popitem(last=False)
        buf.append(float(p["temperature_c"]))
        if len(buf) < self.seg_len or len(set(buf)) < 2:   # constant segments (stuck sensor) are not replay evidence
            return []
        h = hashlib.sha1(json.dumps([msg.topic, list(buf)]).encode()).hexdigest()[:20]
        first = self.segments.get(h)
        if first is None:
            self._remember(self.segments, h, msg.receive_time, self.seg_hist)
            return []
        ok, supp = self.rl.allow(("seg", key), t)
        if not ok:
            return []
        return [_draft(msg, "replay_segment", "high",
                       f"{self.seg_len} consecutive {msg.message_type} values repeat a segment first seen {first} "
                       "(possible replay)",
                       {"segment_values": list(buf), "segment_length": self.seg_len, "first_seen": first,
                        "stream": {"topic": key[0], "device_id": key[1], "run_id": key[2]},
                        "suppressed_since_last_alert": supp})]
