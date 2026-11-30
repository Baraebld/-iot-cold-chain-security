"""Attack 2: replay of captured telemetry (Task 2.3, PROJECT_PLAN 2.3).

The attacker republishes previously captured, legitimate primary-temperature messages (see
pc/attacks/capture.py), so that old values appear to be current.

Variants (`params.variant`):
* verbatim (mode inject): the captured payloads, BYTE-IDENTICAL (old timestamp, old sequence, old run_id,
  old sim_time_s), dumped in one burst at the start of the window. Neither the content nor the
  transport timing is refreshed (like replaying a packet capture as fast as possible).
* retimed (mode inject): the same byte-identical payloads, but published with the capture's
  ORIGINAL message spacing, starting now (one message per original interval). Transport timing is
  refreshed, the measurement timestamps stay stale (PROJECT_PLAN 2.3 "refreshed transport timing while
  retaining stale measurement timestamps").
* refreshed (mode substitute; "advanced attacker"): a MITM replaces the device's live reading with the
  captured VALUE for the same position in the capture. The envelope is the device's: fresh timestamp,
  continued sequence, current run_id and sim_time_s. Nothing in the message metadata is stale or
  repeated; only the values are old. This is the hard case for detection: only an independent
  reference sensor or a physics-consistency check (temperature vs compressor/defrost/power telemetry) can
  catch it.

Params:
  capture_id  capture in datasets/attacks/captures/ (sha256-checked on load)
  variant     verbatim | retimed | refreshed
  loop        retimed/refreshed: restart the capture when it is exhausted (default false; then the
              capture must cover the whole window)

Position in the capture: message i belongs to offset (orig_sim_i - orig_sim_0) after the attack start.
retimed sends message i at the first step with (t - t_start) >= offset_i, so gaps in the capture are
reproduced. refreshed uses the last message with offset <= (t - t_start) (sample and hold).
"""

from __future__ import annotations

import bisect
import json
from pathlib import Path
from typing import Any, Mapping

from pc.attacks import capture as capture_mod
from pc.attacks.base import INJECT, SUBSTITUTE, Attack, AttackContext, AttackSpec, InjectedMessage
from pc.attacks.capture import Capture, load_capture, wire_text

VARIANTS = {"verbatim": INJECT, "retimed": INJECT, "refreshed": SUBSTITUTE}
PARAMS = {"capture_id", "variant", "loop"}
TOPIC = "primary"


class Replay(Attack):
    type_name = "replay"
    threat_scenario = (
        "An attacker who recorded earlier, legitimate primary-temperature telemetry (passive eavesdropping on the "
        "broker traffic, here: a capture as the operator account) republishes it so that old, normal-looking values "
        "appear current, e.g. while the compartment is actually warming. With the leaked device credential it "
        "publishes the recorded messages next to the device's (verbatim / retimed); on the path (simulated MITM) it "
        "replaces the device's readings with the recorded values inside a fresh envelope (refreshed)."
    )

    @classmethod
    def validate_params(cls, params: Mapping[str, Any]) -> None:
        unknown = set(params) - PARAMS
        if unknown:
            raise ValueError(f"unknown params {sorted(unknown)} (allowed: {sorted(PARAMS)})")
        if not isinstance(params.get("capture_id"), str):
            raise ValueError("params.capture_id is required (a capture in datasets/attacks/captures/)")
        capture_mod.capture_paths(params["capture_id"])
        if params.get("variant") not in VARIANTS:
            raise ValueError(f"params.variant must be one of {tuple(VARIANTS)}")
        if not isinstance(params.get("loop", False), bool):
            raise ValueError("params.loop must be true or false")

    def __init__(self, spec: AttackSpec, capture_dir: Path | None = None) -> None:
        super().__init__(spec)
        p = spec.params
        self.variant: str = p["variant"]
        self.loop: bool = p.get("loop", False)
        if tuple(spec.target_topics) != (TOPIC,):
            raise ValueError("replay targets exactly [primary]")
        if spec.mode != VARIANTS[self.variant]:
            raise ValueError(f"variant {self.variant!r} runs in mode {VARIANTS[self.variant]!r}: verbatim/retimed "
                             "publish recorded messages with the attacker's own connection (inject); refreshed "
                             "rewrites the device's messages in transit (substitute)")
        if self.variant == "verbatim" and "loop" in p:
            raise ValueError("loop does not apply to verbatim (the capture is sent once, as a burst)")
        self.capture: Capture = load_capture(p["capture_id"], capture_dir)
        if self.capture.meta.get("topic_name") != TOPIC:
            raise ValueError(f"capture {self.capture.capture_id!r} is not a primary-temperature capture")
        self._payloads = self.capture.payloads
        for r, pl in zip(self.capture.records, self._payloads):
            if wire_text(pl) != r["payload_text"]:  # guarantees a byte-identical replay
                raise ValueError(f"capture record {r['index']} would not be re-sent byte-identically")
        sims = [float(pl["sim_time_s"]) for pl in self._payloads]
        self.offsets = [s - sims[0] for s in sims]
        self.interval_s = float(self.capture.meta.get("interval_sim_s") or 0.0)
        self.period_s = self.offsets[-1] + self.interval_s  # loop length
        if self.variant != "verbatim" and not self.loop and self.period_s < spec.duration_s:
            raise ValueError(f"capture {self.capture.capture_id!r} covers {self.period_s:.0f} sim-s but the window is "
                             f"{spec.duration_s:.0f} s: use a longer capture, a shorter window or loop: true")
        self._t0 = 0.0
        self._next = 0
        self.sent_indices: list[int] = []

    def describe(self) -> dict[str, Any]:
        d = super().describe()
        m = self.capture.meta
        d["replay"] = {
            "capture_id": self.capture.capture_id, "capture_sha256": m["sha256"], "variant": self.variant,
            "loop": self.loop, "capture_source": m.get("source"), "capture_count": m["count"],
            "capture_original_sim_s": [m["first_original_sim_time_s"], m["last_original_sim_time_s"]],
            "capture_original_timestamps": [m["first_original_timestamp"], m["last_original_timestamp"]],
            "replay_interval_planned_sim_s": [self.spec.start_offset_s, self.spec.end_offset_s],
            "replay_interval_actual": "labels.csv (label=attack)",
        }
        return d

    def on_start(self, ctx: AttackContext) -> None:
        self._t0 = ctx.sim_time_s
        self._next = 0

    def _offset(self, i: int) -> float:
        n = len(self.offsets)
        return self.offsets[i % n] + (i // n) * self.period_s

    def index_at(self, rel_s: float) -> int:
        """Capture index used by `refreshed` at rel_s seconds after the attack start (sample and hold)."""
        if self.loop:
            rel_s = rel_s % self.period_s
        return max(0, bisect.bisect_right(self.offsets, rel_s + 1e-9) - 1)

    def inject(self, ctx: AttackContext) -> list[InjectedMessage]:
        n = len(self._payloads)
        if self.variant == "verbatim":
            if self._next:
                return []
            self._next = n
            self.sent_indices.extend(range(n))
            return [InjectedMessage(TOPIC, json.loads(json.dumps(pl))) for pl in self._payloads]
        rel = ctx.sim_time_s - self._t0
        out = []
        while (self.loop or self._next < n) and self._offset(self._next) <= rel + 1e-9:
            i = self._next % n
            out.append(InjectedMessage(TOPIC, json.loads(json.dumps(self._payloads[i]))))
            self.sent_indices.append(i)
            self._next += 1
        return out

    def substitute(self, ctx: AttackContext, topic_name: str, values: dict[str, Any]) -> dict[str, Any] | None:
        i = self.index_at(ctx.sim_time_s - self._t0)
        self.sent_indices.append(i)
        return {**values, "temperature_c": self._payloads[i]["temperature_c"]}
