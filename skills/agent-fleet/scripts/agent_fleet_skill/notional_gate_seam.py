"""The default of the notional gate seam: the gate itself is the budget module's `notional_gate.decide`.

`fleet_monitor_policy.py notional-gate` builds the seat the captain declares and asks
`Tools.notional_gate(environ, fleet, seat)` for the answer (`allowed`, `reason`, and the facts behind them).
Integration supplies the function that builds the budget module's `Gate` and calls `decide`; until then the command
refuses to guess an answer.
"""

from __future__ import annotations

from collections.abc import Mapping

from agent_fleet_lib.errors import FleetError


def unwired(_environ: Mapping[str, str], _fleet: str, _seat: dict) -> dict:
    """Refuse: no gate is wired into this tool yet."""
    raise FleetError("internal_error", "the notional gate is not wired into fleet_monitor_policy.py yet",
                     subject="notional-gate")
