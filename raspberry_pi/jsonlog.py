"""Structured JSON logging for the Pi services (Task 3.1).

One JSON object per line: {"ts": "...Z", "level", "service", "logger", "msg", "run_id"?, ...extra}.
Written to stderr (-> journald under systemd) and, optionally, to a size-rotated file under
~/coldchain/data/logs/ (the Pi journal is volatile, these files survive a reboot).

    log.info("alert emitted", extra={"run_id": "spoof-offset-sub", "alert_id": "..."})
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_STD = set(vars(logging.LogRecord("x", 0, "x", 0, "x", None, None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc)
        out: dict[str, Any] = {
            "ts": ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}Z",
            "level": record.levelname, "service": self.service, "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in vars(record).items():
            if k not in _STD and not k.startswith("_"):
                out[k] = v
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False, default=str)


def setup(service: str, level: str = "INFO", log_dir: Path | None = None,
          max_bytes: int = 20_000_000, backups: int = 5) -> None:
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level.upper())
    fmt = JsonFormatter(service)
    h: logging.Handler = logging.StreamHandler(sys.stderr)
    h.setFormatter(fmt)
    root.addHandler(h)
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(log_dir / f"{service}.jsonl", maxBytes=max_bytes,
                                                  backupCount=backups, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
