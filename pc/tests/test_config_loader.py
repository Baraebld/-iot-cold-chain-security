from __future__ import annotations

from pathlib import Path

import pytest

from shared.config_loader import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    load_config,
    load_credentials,
    parse_env_file,
)
from shared.timeutil import parse_iso_z, to_iso_z, utc_now_iso


def test_default_config_loads_with_expected_values() -> None:
    cfg = load_config(DEFAULT_CONFIG_PATH)
    assert cfg.broker.host == "192.168.50.10"
    assert cfg.broker.pi_local_host == "127.0.0.1"
    assert cfg.broker.port == 1883
    assert cfg.publish_interval_s == 10
    assert cfg.device_id == "fridge01-simulator"
    assert cfg.topic("primary") == "lab/fridge01/sensors/primary"
    assert cfg.topic("all") == "lab/fridge01/#"


def test_unknown_topic_raises() -> None:
    with pytest.raises(ConfigError, match="unknown topic"):
        load_config(DEFAULT_CONFIG_PATH).topic("nope")


def _write_cfg(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_missing_key_is_reported(tmp_path: Path) -> None:
    p = _write_cfg(tmp_path, "project: x\ndevice_id: d\npublish_interval_s: 1\ntopics: {a: b}\n")
    with pytest.raises(ConfigError, match="'broker'"):
        load_config(p)


def test_wrong_type_is_reported(tmp_path: Path) -> None:
    text = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8").replace("port: 1883", "port: '1883'")
    with pytest.raises(ConfigError, match="broker.port"):
        load_config(_write_cfg(tmp_path, text))


def test_env_var_selects_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8").replace("publish_interval_s: 10", "publish_interval_s: 2.5")
    monkeypatch.setenv("COLDCHAIN_CONFIG", str(_write_cfg(tmp_path, text)))
    assert load_config().publish_interval_s == 2.5


def test_parse_env_file_handles_comments_quotes_and_bom(tmp_path: Path) -> None:
    p = tmp_path / "s.env"
    p.write_bytes("﻿# comment\n\nA=1\nB = 'two words'\nC=\"x=y\"\n".encode("utf-8"))
    assert parse_env_file(p) == {"A": "1", "B": "two words", "C": "x=y"}


def test_parse_env_file_bad_line_does_not_echo_value(tmp_path: Path) -> None:
    p = tmp_path / "s.env"
    p.write_text("SUPERSECRETVALUE\n", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        parse_env_file(p)
    assert "SUPERSECRETVALUE" not in str(exc.value)


def test_load_credentials_from_file_and_env_override(tmp_path: Path) -> None:
    p = tmp_path / "s.env"
    p.write_text("MQTT_SIMULATOR_USERNAME=simulator\nMQTT_SIMULATOR_PASSWORD=filepw\n", encoding="utf-8")
    creds = load_credentials("simulator", p, environ={})
    assert (creds.username, creds.password) == ("simulator", "filepw")
    assert "filepw" not in repr(creds)
    creds2 = load_credentials("simulator", p, environ={"MQTT_SIMULATOR_PASSWORD": "envpw"})
    assert creds2.password == "envpw"


def test_load_credentials_missing_role(tmp_path: Path) -> None:
    p = tmp_path / "s.env"
    p.write_text("MQTT_SIMULATOR_USERNAME=simulator\nMQTT_SIMULATOR_PASSWORD=x\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="MQTT_DETECTOR_USERNAME"):
        load_credentials("detector", p, environ={})


def test_load_credentials_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_credentials("simulator", tmp_path / "missing.env", environ={})


def test_timestamps_are_utc_iso_z() -> None:
    ts = utc_now_iso()
    assert ts.endswith("Z") and "T" in ts and len(ts) == len("2026-11-29T18:00:00.123Z")
    assert to_iso_z(parse_iso_z(ts)) == ts
