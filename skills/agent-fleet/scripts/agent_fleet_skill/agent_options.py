"""What one `agent launch`, `relaunch`, or `stop` call was asked for, as one value the steps pass along."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Options:
    """The PANE, the session choice, and the switches of one call."""

    pane: str | None = None
    session: str | None = None
    clean: bool = False
    dry_run: bool = False
    trust: bool = False
    over_allocation: bool = False
    budget_override: bool = False

    def overrides(self) -> dict[str, bool]:
        """Return the operator's two overrides, as the seat-start check takes them."""
        return {"over_allocation": self.over_allocation, "budget_override": self.budget_override}
