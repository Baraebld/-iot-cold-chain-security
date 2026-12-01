"""Shared configuration loader for PC and Pi code.

- Non-secret settings: YAML (default shared/config/default.yaml, override with COLDCHAIN_CONFIG).
- Secrets: KEY=VALUE env file (default shared/config/secrets.env, override with COLDCHAIN_SECRETS).
  Real environment variables MQTT_<ROLE>_USERNAME / MQTT_<ROLE>_PASSWORD take precedence.

Error messages name missing keys but never include secret values.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "shared" / "config" / "default.yaml"
DEFAULT_SECRETS_PATH = REPO_ROOT / "shared" / "config" / "secrets.env"

CONFIG_ENV_VAR = "COLDCHAIN_CONFIG"
SECRETS_ENV_VAR = "COLDCHAIN_SECRETS"


class ConfigError(Exception):
    """Raised when configuration or secrets are missing or malformed."""


@dataclass(frozen=True)
class BrokerConfig:
    host: str
    pi_local_host: str
    port: int
    keepalive_s: int
    qos: int


@dataclass(frozen=True)
class MqttCredentials:
    username: str
    password: str = field(repr=False)  # never shown in repr/logs


@dataclass(frozen=True)
class AppConfig:
    project: str
    device_id: str
    publish_interval_s: float
    broker: BrokerConfig
    topics: Mapping[str, str]
    paths: Mapping[str, str]
    source_path: Path
    known_devices: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def topic(self, name: str) -> str:
        try:
            return self.topics[name]
        except KeyError:
            raise ConfigError(f"unknown topic name {name!r}; known: {sorted(self.topics)}") from None

    def path(self, name: str, base: Path = REPO_ROOT) -> Path:
        """Resolve a configured path: '~' is expanded, relative paths are relative to `base`."""
        try:
            raw = self.paths[name]
        except KeyError:
            raise ConfigError(f"unknown path name {name!r}; known: {sorted(self.paths)}") from None
        p = Path(raw).expanduser()
        return p if p.is_absolute() else base / p


def _require(mapping: Mapping[str, Any], key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if key not in mapping:
        raise ConfigError(f"missing required key '{where}{key}'")
    value = mapping[key]
    if isinstance(value, bool) or not isinstance(value, kind):
        raise ConfigError(f"key '{where}{key}' has wrong type {type(value).__name__}")
    return value


def load_config(path: str | os.PathLike[str] | None = None) -> AppConfig:
    """Load and validate the YAML configuration."""
    cfg_path = Path(path or os.environ.get(CONFIG_ENV_VAR) or DEFAULT_CONFIG_PATH)
    try:
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {cfg_path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {cfg_path}: {exc}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"config root must be a mapping: {cfg_path}")

    b = _require(data, "broker", dict, "")
    broker = BrokerConfig(
        host=_require(b, "host", str, "broker."),
        pi_local_host=_require(b, "pi_local_host", str, "broker."),
        port=_require(b, "port", int, "broker."),
        keepalive_s=_require(b, "keepalive_s", int, "broker."),
        qos=_require(b, "qos", int, "broker."),
    )
    if not 1 <= broker.port <= 65535:
        raise ConfigError("broker.port out of range")
    if broker.qos not in (0, 1, 2):
        raise ConfigError("broker.qos must be 0, 1 or 2")

    interval = float(_require(data, "publish_interval_s", (int, float), ""))
    if interval <= 0:
        raise ConfigError("publish_interval_s must be > 0")

    topics = _require(data, "topics", dict, "")
    paths = data.get("paths", {}) or {}
    for name, value in {**topics, **paths}.items():
        if not isinstance(value, str) or not value:
            raise ConfigError(f"topic/path {name!r} must be a non-empty string")

    known_raw = data.get("known_devices", {}) or {}
    if not isinstance(known_raw, dict):
        raise ConfigError("known_devices must be a mapping of topic name -> list of device ids")
    known: dict[str, tuple[str, ...]] = {}
    for name, ids in known_raw.items():
        if name not in topics:
            raise ConfigError(f"known_devices.{name}: not a configured topic name")
        if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids):
            raise ConfigError(f"known_devices.{name} must be a list of non-empty strings")
        known[name] = tuple(ids)

    return AppConfig(
        project=_require(data, "project", str, ""),
        device_id=_require(data, "device_id", str, ""),
        publish_interval_s=interval,
        broker=broker,
        topics=dict(topics),
        paths=dict(paths),
        source_path=cfg_path,
        known_devices=known,
    )


def parse_env_file(path: str | os.PathLike[str]) -> dict[str, str]:
    """Parse a simple KEY=VALUE file. '#' comments and blank lines are ignored.
    Optional surrounding single/double quotes are removed. A leading UTF-8 BOM is tolerated."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ConfigError(f"secrets file not found: {p}") from None
    result: dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError(f"{p}:{lineno}: expected KEY=VALUE")  # value not echoed
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not key.replace("_", "").isalnum():
            raise ConfigError(f"{p}:{lineno}: invalid key {key!r}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        result[key] = value
    return result


def load_credentials(
    role: str,
    secrets_path: str | os.PathLike[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> MqttCredentials:
    """Credentials for an MQTT role (simulator, detector, esp8266, simreader, attacker, admin)."""
    env = os.environ if environ is None else environ
    prefix = f"MQTT_{role.upper()}_"
    user_key, pass_key = prefix + "USERNAME", prefix + "PASSWORD"

    values: dict[str, str] = {}
    path = secrets_path or env.get(SECRETS_ENV_VAR) or DEFAULT_SECRETS_PATH
    if Path(path).exists():
        values.update(parse_env_file(path))
    elif user_key not in env or pass_key not in env:
        raise ConfigError(f"secrets file not found: {path} (and {user_key}/{pass_key} not set in environment)")
    for key in (user_key, pass_key):
        if key in env:
            values[key] = env[key]

    missing = [k for k in (user_key, pass_key) if not values.get(k)]
    if missing:
        raise ConfigError(f"missing credential(s) {missing} for role {role!r} in {path}")
    return MqttCredentials(username=values[user_key], password=values[pass_key])
