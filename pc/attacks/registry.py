"""Attack types available to experiment YAML files (`attack.type`)."""

from __future__ import annotations

from pc.attacks.base import Attack, AttackSpec
from pc.attacks.controller_manipulation import ControllerManipulation
from pc.attacks.null_attack import NullAttack
from pc.attacks.replay import Replay
from pc.attacks.spoofing import TemperatureSpoofing

ATTACK_TYPES: dict[str, type[Attack]] = {
    NullAttack.type_name: NullAttack,
    TemperatureSpoofing.type_name: TemperatureSpoofing,
    Replay.type_name: Replay,
    ControllerManipulation.type_name: ControllerManipulation,
}


def create_attack(spec: AttackSpec) -> Attack:
    try:
        cls = ATTACK_TYPES[spec.type]
    except KeyError:
        raise ValueError(f"unknown attack type {spec.type!r} (known: {sorted(ATTACK_TYPES)})") from None
    return cls(spec)
