"""The seat name restore's real port: the herdr listing, the server instance, and `herdr agent rename`.

Satisfies docs/specs/agent-fleet.md#seat-name-restore. Shapes checked against herdr 0.9.5: `agent list` rows hold
`pane_id`, `terminal_id`, `agent`, `cwd`, `agent_session` and, for a seat that has one, `name`; `status --json`
holds `server.socket`; `agent rename <pane> <name>` renames; `pane process-info --pane ID` tells the shell.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from agent_fleet_lib.errors import FleetError

from . import server_instance
from .daemon_ports import HerdrDown
from .herdr_ports import Kit
from .herdr_watch import pane_at_shell
from .seat_restore import Herdr, Restoration, restore
from .watch_list import PREFIX


class HerdrSeatRestorer:
    """Restores the names of one fleet's seats through the herdr skill's runner."""

    def __init__(self, kit: Kit, environ: Mapping[str, str], agents: Mapping[str, Collection[str]]) -> None:
        """`agents` holds, for a captain, the agents of its work root that it restores besides its own names."""
        self.kit, self.runner = kit, kit.runner.HerdrRunner(environ)
        self.agents = {name: list(found) for name, found in agents.items()}
        self.ledger: dict[str, Restoration] = {}
        self.herdr = Herdr(self._rename, lambda pane: pane_at_shell(self.runner, pane))

    def _rename(self, pane: str, name: str) -> str | None:
        try:
            self.runner.send(["agent", "rename", pane, name])
        except FleetError as error:
            return error.message
        return None

    def instance(self) -> str | None:
        """Return the herdr server instance, or None when the system cannot say."""
        try:
            socket = self.runner.run(["status", "--json"])["server"]["socket"]
        except (FleetError, KeyError, TypeError):
            return None
        return server_instance.of_socket(socket) if isinstance(socket, str) else None

    def restore(self, captain: str, listed: list[str], anchors: dict) -> Restoration:
        """Restore the lost names of the captain, its watch list, and the agents its work root gives it.

        Raise `HerdrDown` when the listing cannot be read.
        """
        try:
            rows = self.kit.runner.list_agents(self.runner)
        except FleetError as error:
            raise HerdrDown(error.message) from error
        names = [captain, *(name for name in listed if not name.startswith(PREFIX))]
        names += self.agents.get(captain, [])
        found = restore(names, anchors, rows, self.instance(), self.herdr)
        self.ledger.setdefault(captain, Restoration()).extend(found)
        return found

    def owed(self, captain: str) -> Restoration:
        """Return what the restore did for the captain that no delivered wake has carried yet."""
        return self.ledger.get(captain, Restoration())

    def settle(self, captain: str) -> None:
        """Forget what is owed to the captain."""
        self.ledger.pop(captain, None)
