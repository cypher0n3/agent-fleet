"""Shared helpers of the backend capacity tests: a scratch host with fleets, a registry, and a live listing."""

import shutil
from pathlib import Path

from agent_fleet_lib import yaml_subset

from .budget_support import BudgetCase
from .support import load

backend_registry = load("backend_registry")
backend_policy = load("backend_policy")
backend_edit = load("backend_edit")
backend_seats = load("backend_seats")
backend_capacity = load("backend_capacity")
backend_load = load("backend_load")
backend_roster = load("backend_roster")
backend_wake = load("backend_wake")
backend_usage = load("backend_usage")
backend_start = load("backend_start")

REGISTRY = """schema: 1
kind: agent-fleet-backend-registry
backends:
  # the local backend, three of its four lanes to alpha
  - name: gpu-a
    type: local
    endpoint: http://gpu-server-a.example:8080
    models: [example-model]
    load: {type: prometheus, path: /metrics, metric: requests_processing}
    lanes: 4
    status: available
    lane_limits:
      - holder: alpha
        lanes: 3
        ruling: "example-log:1"
  - name: example-cloud
    type: cloud
    tuis: [claude]
    lanes: 6
    status: available
    notes: Best for long reviews.
    lane_limits:
      - holder: alpha
        lanes: 2
        agents: 3
        ruling: "example-log:2"
      - holder: beta
        lanes: 2
        ruling: "example-log:2"
  - name: spare-cloud
    type: cloud
    tuis: [grok]
    lanes: 2
    status: available
"""
POLICY = """schema: 1
kind: agent-fleet-policy
captains:
  - name: Captain
quartermaster:
  name: Bond
"""
ALPHA_AGENTS = {"Captain": {"purpose": "Leads.", "tui": "claude", "backend": "example-cloud"},
                "worker1": {"purpose": "Builds.", "tui": "claude", "backend": "gpu-a"},
                "worker2": {"purpose": "Builds.", "tui": "claude"},
                "worker3": {"purpose": "Builds.", "tui": "grok"}}


def seat(name, pane=None, status="idle", tui="claude", workspace="w1"):
    """Return a live seat."""
    return backend_seats.Seat(name, pane or f"p-{name}", status, tui, workspace)


class BackendCase(BudgetCase):
    """A scratch host with no fleets yet: a configuration folder, a state folder, and a clock the test moves."""

    registry_text = REGISTRY

    def setUp(self):
        super().setUp()
        self.env.pop("FLEET_MONITOR_FLEET")
        self.folder = self.dir / "config" / "agent-fleet"
        shutil.rmtree(self.folder / "fleets")
        self.registry_path = self.folder / "backends.yaml"
        if self.registry_text:
            self.registry_path.write_text(self.registry_text, encoding="utf-8")

    def policy(self, fleet="alpha", text=POLICY):
        """Write a fleet's policy file and return its path."""
        path = self.folder / "fleets" / fleet / "policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def registry(self):
        """Return the registry read from the host file."""
        return backend_registry.Registry.read(self.registry_path)

    def view(self, name="alpha", agents=None, **fields):
        """Return a fleet's capacity view."""
        return backend_capacity.FleetView(name, fields.pop("holders", (name,)),
                                          ALPHA_AGENTS if agents is None and name == "alpha" else agents,
                                          fields.pop("captains", ("Captain",)), **fields)

    def snapshot(self, live, fleets=None, owners=None, recorded=None, registry=None):
        """Return a snapshot; every live seat is held by `alpha` unless `owners` says otherwise."""
        fleets = fleets or (self.view(),)
        held = owners if owners is not None else {item.pane: "alpha" for item in live or []}
        return backend_capacity.Snapshot(registry or self.registry(), fleets, live, self.now, recorded or [], held)


def read_yaml(path):
    """Return the parsed text of a file."""
    return yaml_subset.loads(Path(path).read_text(encoding="utf-8"))
