from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from raspberry_pi.mqtt.storage import MessageStore
from raspberry_pi.tools.export_run import export


def _payload(run_id: str, seq: int) -> dict[str, object]:
    return {"device_id": "fridge01-simulator", "run_id": run_id, "sequence": seq,
            "timestamp": "2026-11-30T10:00:00.000Z", "sim_time_s": 10.0 * seq, "temperature_c": 4.0 + seq / 100}


def test_export_filters_by_run_id_and_window(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    s = MessageStore(db)
    for seq in (1, 2, 3):
        s.insert_valid("primary", "lab/fridge01/sensors/primary", f"2026-11-30T10:00:0{seq}.000Z", _payload("r1", seq))
    s.insert_valid("primary", "lab/fridge01/sensors/primary", "2026-11-30T10:00:01.500Z", _payload("other", 1))
    s.insert_valid("primary", "lab/fridge01/sensors/primary", "2026-11-29T09:00:00.000Z", _payload("r1", 1))  # old rerun
    s.insert_valid("controller", "lab/fridge01/ctrl/telemetry", "2026-11-30T10:00:01.000Z",
                   {**{k: v for k, v in _payload("r1", 1).items() if k != "temperature_c"},
                    "compressor_reported": 1, "defrost_reported": 0})
    s.insert_invalid("lab/fridge01/sensors/primary", "2026-11-30T10:00:02.000Z", "invalid JSON", b"{x")
    s.insert_invalid("lab/fridge01/sensors/primary", "2026-11-29T09:00:00.000Z", "invalid JSON", b"{y")
    s.close()

    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    res = export(conn, "r1", tmp_path / "out", "2026-11-30T09:59:00Z", "2026-11-30T10:01:00Z")
    assert res["counts"] == {"primary_temperature": 3, "controller_telemetry": 1, "energy": 0, "invalid_messages": 1}
    rows = list(csv.DictReader((tmp_path / "out" / "received_primary_temperature.csv").open(encoding="utf-8")))
    assert [r["sequence"] for r in rows] == ["1", "2", "3"]
    assert set(rows[0]) == {"id", "receive_time", "topic", "device_id", "run_id", "sequence", "timestamp",
                            "sim_time_s", "temperature_c"}
    assert rows[2]["temperature_c"] == "4.03"
    # header-only file when nothing matched
    assert (tmp_path / "out" / "received_energy.csv").read_text(encoding="utf-8").count("\n") == 1
