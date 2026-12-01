"""Shared set-up of the reference-coupled mode (Task 3.2) for runners other than run_simulator (Task 3.6:
attack experiments in real time with the PHYSICAL ESP8266/DHT11 as the source of the true temperature).

    cp = start_coupling(app, creds, run_id, run_dir, params, window_s=60, max_age_s=30)
    ... run with fridge=cp.fridge, on_step=cp.on_step ...
    cp.close(); meta["reference_coupling"] = cp.metadata()

The PHYSICAL DHT11 values go to <run_dir>/reference_coupling.csv, never into ground_truth.csv.
"""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pc.simulation.params import SimulationParams
from pc.simulation.reference_coupling import ReferenceCoupledRefrigerator, ReferenceSmoother
from pc.simulation.reference_subscriber import ReferenceSubscriber
from pc.simulation.refrigerator import TrueState
from shared.config_loader import AppConfig, ConfigError
from shared.message_schemas import MessageValidator

log = logging.getLogger("coupling")
COUPLING_FIELDS = ["wall_time", "step", "sim_time_s", "coupling_status", "smoothed_reference_c", "n_in_window",
                   "latest_reference_c", "latest_age_s", "latest_receive_time", "latest_boot_id", "latest_sequence",
                   "latest_esp_timestamp", "true_temperature_c", "measured_temperature_c"]


@dataclass
class Coupling:
    fridge: ReferenceCoupledRefrigerator
    subscriber: ReferenceSubscriber
    window_s: float
    max_age_s: float
    topic: str
    _fh: Any = None
    _w: Any = None
    rows: int = field(default=0)

    def on_step(self, state: TrueState, wall: str) -> None:
        s = self.fridge.last_sample
        lt = s.latest if s else None
        self._w.writerow([wall, state.step, state.sim_time_s, s.status if s else "", s.smoothed_c if s else "",
                          s.n_in_window if s else 0, lt.temperature_c if lt else "",
                          round(s.latest_age_s, 3) if s and s.latest_age_s is not None else "",
                          lt.receive_time if lt else "", lt.boot_id if lt else "", lt.sequence if lt else "",
                          (lt.timestamp or "") if lt else "", state.true_temperature_c,
                          state.measured_temperature_c])
        self._fh.flush()
        self.rows += 1

    def close(self) -> None:
        self.subscriber.close()
        if self._fh:
            self._fh.close()

    def metadata(self) -> dict[str, Any]:
        return {"source_topic": self.topic, "mqtt_user": "simreader",
                "smoothing": "moving average of valid (status ok) DHT11 readings received in the last window_s",
                "window_s": self.window_s, "max_age_s": self.max_age_s,
                "stale_behaviour": "true temperature held at the last coupled value",
                "physical_data_file": "reference_coupling.csv (PHYSICAL DHT11 values, kept separate from ground truth)",
                "readings_used": self.subscriber.smoother.received, "readings_rejected": self.subscriber.smoother.rejected}


def start_coupling(app: AppConfig, creds: Any, run_id: str, run_dir: Path, params: SimulationParams,
                   window_s: float = 60.0, max_age_s: float = 30.0, wait_s: float = 60.0) -> Coupling:
    smoother = ReferenceSmoother(window_s, max_age_s)
    sub = ReferenceSubscriber(app.broker.host, app.broker.port, creds, app.topics["reference"],
                              list(app.known_devices.get("reference", ())), smoother,
                              client_id=f"coldchain-simreader-{run_id}", validator=MessageValidator(app))
    log.info("waiting up to %.0f s for a valid DHT11 reading on %s ...", wait_s, app.topics["reference"])
    if not sub.wait_first_reading(wait_s):
        sub.close()
        raise ConfigError("no valid reference reading (is the ESP8266 publishing with status ok?)")
    fridge = ReferenceCoupledRefrigerator(params, smoother, initial_temperature_c=smoother.sample().smoothed_c)
    fh = (run_dir / "reference_coupling.csv").open("w", newline="", encoding="utf-8")
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(COUPLING_FIELDS)
    return Coupling(fridge, sub, window_s, max_age_s, app.topics["reference"], fh, w)
