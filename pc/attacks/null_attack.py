"""Null attack: the control experiment. It does nothing, in either mode."""

from __future__ import annotations

from pc.attacks.base import Attack


class NullAttack(Attack):
    type_name = "null_attack"
    threat_scenario = (
        "CONTROL, no adversarial action. The attack framework runs exactly as for a real attack: the "
        "attacker MQTT connection (inject mode) or the interception point (substitute mode), the "
        "window scheduling and the labelling. The attack sends nothing extra and passes intercepted "
        "values through unchanged. Any difference from a baseline run with the same seed would "
        "therefore be an artefact of the framework, not of an attack."
    )
