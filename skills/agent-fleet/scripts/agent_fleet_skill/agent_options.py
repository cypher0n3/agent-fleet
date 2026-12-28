"""What one `agent launch`, `relaunch`, or `stop` call was asked for, as one value the steps pass along."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Options:
    """The PANE, the session choice, and the switches of one call."""

    pane: str | None = None
    session: str | None = None
    wait: int = 0
    clean: bool = False
    dry_run: bool = False
    trust: bool = False
    overridden: tuple[str, ...] = ()

    def overrides(self) -> dict[str, bool]:
        """Return the operator's two overrides and `dry_run`, as the seat-start check takes them."""
        return {**{name: name in self.overridden for name in ("over_allocation", "budget_override")},
                "dry_run": self.dry_run}
