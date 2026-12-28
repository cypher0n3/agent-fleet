"""Which registry file a `fleet_backends.py` call reads or changes, and the fleets that read it.

Satisfies docs/specs/backend-capacity.md#backend-registry: with `--registry PATH` that file is the only one; with
`--fleet NAME` it is that fleet's `backends.registry_path`; with neither a mutating command resolves every configured
fleet, refuses an invalid policy with `integrity_failure` (16) naming the fleet, refuses differing paths with
`refused_retryable` (10) listing each fleet and its path and telling the caller to pass `--fleet NAME` or `--registry
PATH`, and uses the one path, or the host default when no fleet is configured. A read command does not refuse: fleets
that resolve to differing files are read each from its own file, and a fleet whose policy fails validation is a warning
naming the fleet and its error.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import backend_registry, backend_roster
from .backend_roster import Host


@dataclass(frozen=True)
class Target:
    """One registry file and the fleets that read it (none for an explicit `--registry`)."""

    path: Path
    fleets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resolved:
    """The files a call covers, what could not be resolved, and the host's fleets."""

    targets: tuple[Target, ...]
    host: Host
    warnings: tuple[dict, ...] = ()
    explicit: bool = False

    @property
    def tagged(self) -> bool:
        """Whether entries carry their `registry` path: the fleets read differing files."""
        return len(self.targets) > 1

    def single(self) -> Target:
        """Return the only target of a mutating call."""
        return self.targets[0]


def _expand(environ: Mapping[str, str], text: str) -> Path:
    home = environ.get("HOME", "").strip() or str(Path.home())
    return Path(home) / text[2:] if text.startswith("~/") else Path(os.path.expanduser(text))


def _refuse_invalid(host: Host) -> FleetError:
    name = sorted(host.errors)[0]
    return FleetError("policy_invalid", f"the policy of {name} fails validation: {host.errors[name]}", subject=name,
                      fleets=sorted(host.errors))


def _refuse_differing(host: Host) -> FleetError:
    listed = [{"fleet": name, "registry": str(path)} for path, names in host.paths().items() for name in names]
    return FleetError("registry_ambiguous", "the configured fleets resolve to differing registry files; pass --fleet "
                      "NAME or --registry PATH", subject="registry", fleets=listed,
                      remedies=[remedy("name the fleet", ["fleet_backends.py", "--fleet", "NAME"]),
                                remedy("name the file", ["fleet_backends.py", "--registry", "PATH"])])


def resolve(environ: Mapping[str, str], registry: str | None, fleet: str | None, mutating: bool) -> Resolved:
    """Return the registry files the call covers."""
    host = backend_roster.read_host(environ, fleet)
    if registry:
        return Resolved((Target(_expand(environ, registry)),), host, explicit=True)
    if fleet:
        if fleet in host.errors:
            raise _refuse_invalid(Host(errors={fleet: host.errors[fleet]}))
        return Resolved((Target(host.policies[fleet].registry, (fleet,)),), host)
    warnings = tuple({"code": "policy_unreadable", "fleet": name, "error": host.errors[name]}
                     for name in sorted(host.errors))
    paths = host.paths()
    if mutating and host.errors:
        raise _refuse_invalid(host)
    if mutating and len(paths) > 1:
        raise _refuse_differing(host)
    if not paths:
        return Resolved((Target(backend_registry.default_path(environ)),), host, warnings)
    return Resolved(tuple(Target(path, tuple(names)) for path, names in paths.items()), host, warnings)


def holder_fleet(host: Host, fleet: str | None) -> tuple[str, str | None]:
    """Return the fleet whose log and role holder a change uses, and the holder's name.

    It is `fleet`, else the first configured fleet whose policy has an admiral or quartermaster; with none, the
    name `host` and no holder, so the operator is the only one who may change the registry.
    """
    if fleet and fleet in host.policies:
        return fleet, host.policies[fleet].holder
    for name in sorted(host.policies):
        if host.policies[name].holder:
            return name, host.policies[name].holder
    return fleet or "host", None


def users_of(environ: Mapping[str, str], host: Host, backend: str, current: FleetConfig | None) -> list[str]:
    """Return the agents of every configured fleet whose entry names the backend, as `fleet/agent`.

    A fleet whose agents cannot be read refuses the question: the answer cannot be shown (R-FLEET-142).
    """
    found, unreadable = [], []
    for name in host.names():
        agents = backend_roster.agents_of(environ, name, current) if name in host.policies else None
        if agents is None:
            unreadable.append(name)
            continue
        for agent, entry in agents.items():
            named = entry.get("backend")
            if backend in ([named] if isinstance(named, str) else list(named or [])):
                found.append(f"{name}/{agent}")
    if unreadable:
        raise FleetError("config_invalid", "the agents of " + ", ".join(unreadable) + " cannot be read, so the "
                         f"backend {backend!r} cannot be shown unused", subject=backend, fleets=unreadable)
    return found
