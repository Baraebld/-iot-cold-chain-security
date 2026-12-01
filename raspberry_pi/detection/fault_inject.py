"""TEST FLAG (Task 3.6): make one real detector raise, to show the detection engine isolates it.

    --fault-inject DETECTOR[:AFTER_N]      (or env COLDCHAIN_FAULT_INJECT=DETECTOR[:AFTER_N])

After AFTER_N processed messages (default 100) every further call of DETECTOR.process raises
InjectedFault. The engine reports each error as a detector_health alert and disables the detector after
max_errors_per_detector; the other detectors and the ingest service are unaffected. Never set in normal
operation: the service announces an active flag with a detector_health alert at start-up.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from raspberry_pi.detection.base import Detector

ENV_VAR = "COLDCHAIN_FAULT_INJECT"


class InjectedFault(RuntimeError):
    """Raised by a detector under the fault-injection test flag."""


def parse_spec(spec: str) -> tuple[str, int]:
    name, _, n = spec.strip().partition(":")
    if not name:
        raise ValueError("fault-inject spec must be DETECTOR[:AFTER_N]")
    after = int(n) if n else 100
    if after < 0:
        raise ValueError("AFTER_N must be >= 0")
    return name, after


def apply(detectors: Iterable[Detector], spec: str) -> dict[str, Any]:
    """Wrap DETECTOR.process in place; returns a description for logs / the health alert."""
    name, after = parse_spec(spec)
    for det in detectors:
        if det.name == name:
            original = det.process
            state = {"calls": 0}

            def failing(msg: Any) -> Any:
                state["calls"] += 1
                if state["calls"] > after:
                    raise InjectedFault(f"injected fault in {name} (test flag {ENV_VAR}, call {state['calls']})")
                return original(msg)

            det.process = failing  # type: ignore[method-assign]
            return {"detector": name, "after_n": after, "flag": ENV_VAR}
    raise ValueError(f"fault-inject: no enabled detector named {name!r}")
