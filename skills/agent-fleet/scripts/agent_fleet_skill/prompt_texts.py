"""The built-in texts of the wake prompts that the `prompt.*` policy keys override.

Satisfies docs/specs/agent-fleet.md#wake-delivery (the built-in texts are in the daemon code, not in the policy
schema, so the schema's default for each key stays empty and `fleet-monitor-policy prompt` prints the text in use) and
docs/specs/agent-fleet.md#rule-and-single-home (the violation reminder is the short form of the no-idle rule).

A key with no built-in text adds nothing to a wake until the policy gives it one, so its built-in text is empty.
"""

from __future__ import annotations

from . import noidle, wake_text

BUILT_IN = {"verify_pointer": wake_text.POINTER, "no_idle_violation": noidle.REMINDER}


def built_in(name: str) -> str:
    """Return the text the daemon uses for the prompt key `name` when the policy holds none; empty when there is none."""
    return BUILT_IN.get(name, "")
