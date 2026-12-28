"""Find and read the fleet configuration: the work root, the selected file, and the layout it holds.

Satisfies R-FLEET-004 and R-FLEET-070 (the work root, then one file chosen whole: `--config`,
`AGENT_FLEET_CONFIG`, the per-user file, the tracked file, then defaults; a named file that is missing is an
error; both file names in one folder are a conflict), R-FLEET-067 and R-FLEET-068 (the schema and the
`{root}`, `{name}`, `{Name}` templates), R-FLEET-218 (the fleet name: flag, `FLEET_MONITOR_FLEET`, the `fleet`
key), R-FLEET-126 (the agents map), R-CONF-001 (the folder `${XDG_CONFIG_HOME:-~/.config}/agent-fleet`, a blank
variable read as unset), R-FMT-025 (the file is read under the envelope, kind `agent-fleet-config`).

A `fleets.yaml` holds one configuration per fleet under its `fleets` map (the fleet setup check's reading of
the spec). Every key is optional and has a default, so no file at all means every default.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import envelope
from .errors import FleetError, remedy
from .identity import check_agent_name, check_name
from .input_repair import MAX_CANDIDATES
from .schema_lite import schema_for

WORK_ROOT_VARIABLE = "AGENT_WORK_ROOT"
CONFIG_VARIABLE = "AGENT_FLEET_CONFIG"
FLEET_VARIABLE = "FLEET_MONITOR_FLEET"
CONFIG_NAMES = ("fleet-config.yaml", "fleets.yaml")
DEFAULT_ROOT = "agents"
DEFAULT_AGENTS_FILE = "{root}/{name}/AGENTS.md"
DEFAULT_INBOX = "{root}/{name}/_inbox/"
PLACEHOLDERS = frozenset({"Name", "name", "root"})
_TOKEN = re.compile(r"\{([^{}]*)\}")
_NAME_TOKEN = re.compile(r"\{[Nn]ame\}")
_STR = {"type": "string"}
_ANY: dict = {}


def _object(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


_AGENT = {**_object({
    "purpose": {"type": "string", "maxLength": 300}, "tui": _STR, "model": _STR, "effort": _STR,
    "backend": _ANY, "captain": _STR,
    "args": {"type": "array", "items": _STR}, "lane": _STR, "lifetime": {"enum": ["persistent", "on-call"]},
    "role": _STR, "specializations": _ANY, "seat_dir": _STR, "type": _STR}, ("purpose", "tui")),
          "x-key-aliases": {"kind": "tui"}}
CONFIG_NODE = {**_object({
    "root": _STR, "layout": _object({"agents_file": _STR, "inbox": _STR}),
    "tuis": {"type": "object", "additionalProperties": _ANY}, "roles": _ANY, "fleet": _STR, "setup": _ANY,
    "agents": {"type": "object", "additionalProperties": _AGENT}, "relays": _ANY, "routine_work": _ANY,
    "meta": _object({"path": _STR, "worktree_layout": {"enum": ["child-worktrees-in-meta", "siblings"]},
                     "pin_owner": _ANY, "owner_questions": _ANY, "gates": _ANY}, ("path",)),
    "mail": _object({"drain_limit": {"type": "integer"}}), "work_log": _object({"root": _STR}),
    "agent_types": _object({"source": _STR})}), "x-key-aliases": {"kinds": "tuis"}}
FLEET_SCHEMA = schema_for("agent-fleet-config", CONFIG_NODE)
FLEETS_SCHEMA = schema_for("agent-fleet-config", _object(
    {"fleets": {"type": "object", "additionalProperties": CONFIG_NODE}}, ("fleets",)))


def _invalid(message: str, subject: object, **details: object) -> FleetError:
    return FleetError("config_invalid", message, subject=str(subject), **details)


def config_folder(environ: Mapping[str, str]) -> Path:
    """Return `${XDG_CONFIG_HOME:-~/.config}/agent-fleet`; a blank `XDG_CONFIG_HOME` is read as unset."""
    base = environ.get("XDG_CONFIG_HOME", "").strip()
    home = environ.get("HOME", "").strip()
    return (Path(base) if base else Path(home or Path.home()) / ".config") / "agent-fleet"


def _check_template(key: str, template: str, root: str) -> None:
    for token in _TOKEN.findall(template):
        if token not in PLACEHOLDERS:
            raise _invalid(f"{key} holds the unknown placeholder {{{token}}}", key, template=template)
    path = PurePosixPath(template.replace("{root}", root))
    if path.is_absolute() or ".." in path.parts:
        raise _invalid(f"{key} must be a relative path inside the work root", key, template=template)


def _name_component(template: str) -> int:
    """Return the index of the one directory component that is a whole name placeholder, else raise."""
    parts = PurePosixPath(template).parts[:-1]
    hits = [index for index, part in enumerate(parts) if part in ("{name}", "{Name}")]
    if len(hits) != 1 or len(_NAME_TOKEN.findall(template)) != 1:
        raise _invalid("layout.agents_file needs exactly one name placeholder filling a whole directory component",
                       "layout.agents_file", template=template)
    return hits[0]


def check_body(body: dict, path: Path | str) -> None:
    """Check the rules a schema cannot: templates, the work log root, `meta.path`, agent names, and spelling."""
    root = body.get("root", DEFAULT_ROOT)
    _check_template("root", root, "")
    layout = body.get("layout", {})
    agents_file = layout.get("agents_file", DEFAULT_AGENTS_FILE)
    for key, template in (("layout.agents_file", agents_file), ("layout.inbox", layout.get("inbox", DEFAULT_INBOX))):
        _check_template(key, template, root)
    _name_component(agents_file)
    log_root = body.get("work_log", {}).get("root")
    if log_root is not None and not (log_root.startswith("/") or log_root.startswith("~/")):
        raise FleetError("invalid_work_root", f"work_log.root in {path} must be an absolute path or start with ~/",
                         subject="work_log.root", file=str(path), value=log_root)
    if str(body.get("meta", {}).get("path", "")).startswith("/"):
        raise _invalid("meta.path must be relative", "meta.path")
    seen: dict[str, str] = {}
    for name in body.get("agents", {}):
        check_agent_name(name.lower())
        if seen.setdefault(name.lower(), name) != name:
            raise _invalid(f"the agents {seen[name.lower()]!r} and {name!r} differ only in case", str(path),
                           names=[seen[name.lower()], name])


@dataclass(frozen=True)
class FleetConfig:
    """The selected configuration of one fleet, with every default filled in."""

    work_root: Path
    path: Path | None
    fleet: str | None
    body: dict

    @property
    def root(self) -> str:
        """The agent root directory, relative to the work root."""
        return self.body.get("root", DEFAULT_ROOT)

    @property
    def agents_file(self) -> str:
        """The path template of an agent's `AGENTS.md`."""
        return self.body.get("layout", {}).get("agents_file", DEFAULT_AGENTS_FILE)

    @property
    def inbox(self) -> str:
        """The path template of an agent's inbox directory."""
        return self.body.get("layout", {}).get("inbox", DEFAULT_INBOX)

    @property
    def agents(self) -> dict:
        """The agents map, empty when the file has none."""
        return self.body.get("agents", {})

    @property
    def tuis(self) -> dict:
        """The configured TUIs, to be merged over the built-in ones."""
        return self.body.get("tuis", {})

    def value(self, dotted: str, default: object = None) -> object:
        """Return the value of a dotted key such as `work_log.root`, or `default` when it is not set."""
        found: object = self.body
        for part in dotted.split("."):
            if not isinstance(found, dict) or part not in found:
                return default
            found = found[part]
        return found

    def work_log_root(self, environ: Mapping[str, str]) -> Path | None:
        """Return `work_log.root` with a leading `~/` expanded from `HOME`, or None when it is not set."""
        configured = self.value("work_log.root")
        if configured is None:
            return None
        home = environ.get("HOME", "").strip() or str(Path.home())
        return Path(home) / configured[2:] if configured.startswith("~/") else Path(configured)

    def entry_key(self, name: str) -> str | None:
        """Return the agents map key that matches `name` in any case, as spelled in the file."""
        return next((key for key in self.agents if key.lower() == name.lower()), None)

    def expand(self, template: str, name: str) -> str:
        """Fill `{root}`, `{Name}` (the key as written) and `{name}` (lowercase) of a template."""
        key = self.entry_key(name) or name
        return template.replace("{root}", self.root).replace("{Name}", key).replace("{name}", key.lower())

    def home_pattern(self) -> tuple[list[str], list[str]]:
        """Return the lowercase directory components before and after the name component of the agents file."""
        parts = PurePosixPath(self.agents_file.replace("{root}", self.root)).parts[:-1]
        index = _name_component(self.agents_file.replace("{root}", self.root))
        return [part.lower() for part in parts[:index]], [part.lower() for part in parts[index + 1:]]

    def resolve_path(self, template: str, name: str) -> Path:
        """Return the work root joined to the template for `name`, a `+<lane>` folder placed before the name.

        Each component matches an existing entry in any case and keeps the entry's spelling; two entries that
        differ only in case are a `config_conflict`. The lane is checked as a name, and a path that leaves the work
        root, through a symbolic link too, is a `config_invalid` (R-PEER-010).
        """
        parts = list(PurePosixPath(self.expand(template, name)).parts)
        lane = self.agents.get(self.entry_key(name) or "", {}).get("lane")
        if lane:
            check_name(lane, "lane")
            parts.insert(_name_component(template.replace("{root}", self.root)), f"+{lane}")
        found = self.work_root
        for part in parts:
            matches = [entry for entry in found.iterdir() if entry.name.lower() == part.lower()] \
                if found.is_dir() else []
            if len(matches) > 1:
                raise FleetError("config_conflict", f"{matches[0]} and {matches[1]} differ only in case",
                                 subject=str(found), names=[entry.name for entry in matches])
            found = matches[0] if matches else found / part
        if not found.resolve().is_relative_to(self.work_root.resolve()):
            raise FleetError("config_invalid", f"{found} is outside the work root {self.work_root}",
                             subject=str(found))
        return found


def find_work_root(environ: Mapping[str, str], cwd: Path, named: Path | None = None,
                   root_name: str = DEFAULT_ROOT) -> Path:
    """Return the work root: `AGENT_WORK_ROOT`, else the nearest ancestor of cwd holding a configuration file or
    the agent root, else the one a named configuration file implies (R-FLEET-070)."""
    configured = environ.get(WORK_ROOT_VARIABLE, "").strip()
    if configured:
        return Path(configured)
    for folder in (cwd, *cwd.parents):
        agents = folder / root_name
        if agents.is_dir() or any((agents / name).is_file() for name in CONFIG_NAMES):
            return folder
    if named is not None:
        return named.parent.parent if named.parent.name == root_name else named.parent
    raise FleetError("work_root_not_found", f"no work root found above {cwd}: no folder holds {root_name}/",
                     subject=str(cwd), remedies=[remedy(f"set {WORK_ROOT_VARIABLE} to the work root")])


def _only(folder: Path) -> Path | None:
    found = [folder / name for name in CONFIG_NAMES if (folder / name).is_file()]
    if len(found) == 2:
        raise FleetError("config_conflict", f"both {found[0]} and {found[1]} exist; keep one", subject=str(folder),
                         paths=[str(path) for path in found])
    return found[0] if found else None


def select_file(flag: str | None, environ: Mapping[str, str], work_root: Path) -> Path | None:
    """Return the one configuration file in force, or None for the built-in defaults.

    The order is `--config`, `AGENT_FLEET_CONFIG`, the per-user file, the tracked file. A named file that does
    not exist is `config_missing`; a selected file wins whole and is never merged with another.
    """
    named = flag or environ.get(CONFIG_VARIABLE, "").strip()
    if named:
        if not Path(named).is_file():
            raise FleetError("config_missing", f"the named configuration {named} does not exist", subject=named)
        return Path(named)
    return _only(config_folder(environ)) or _only(work_root / DEFAULT_ROOT)


def _entry(path: Path, fleet: str | None, environ: Mapping[str, str],
           notes: list[dict] | None = None) -> tuple[dict, str | None]:
    """Return the body and the fleet name of the selected file, picking the fleet out of a `fleets.yaml`."""
    if path.name != "fleets.yaml":
        body = envelope.load(path, FLEET_SCHEMA, notes)
        check_body(body, path)
        return body, body.get("fleet")
    fleets = envelope.load(path, FLEETS_SCHEMA, notes)["fleets"]
    wanted = fleet or environ.get(FLEET_VARIABLE, "").strip() or (next(iter(fleets)) if len(fleets) == 1 else "")
    if wanted not in fleets:
        raise FleetError("input_unrecognized", f"{path} holds several fleets; name one with --fleet or "
                         f"{FLEET_VARIABLE}", subject=str(path), candidates=sorted(fleets)[:MAX_CANDIDATES],
                         steps_tried=["case_fold"], candidates_total=len(fleets))
    body = fleets[wanted]
    if body.get("fleet", wanted) != wanted:
        raise _invalid(f"the fleet {wanted!r} names itself {body['fleet']!r}", path)
    check_body(body, path)
    return body, wanted


def load(flag: str | None, environ: Mapping[str, str], cwd: Path, fleet: str | None = None,
         notes: list[dict] | None = None) -> FleetConfig:
    """Find the work root, select one configuration file, and read it; no file means every default.

    The fleet name is `fleet`, else `FLEET_MONITOR_FLEET`, else the file's `fleet` key (R-FLEET-218). Each repair
    made to the file as it loads, such as a `kind` read as `tui`, is appended to `notes`.
    """
    named = flag or environ.get(CONFIG_VARIABLE, "").strip()
    work_root = find_work_root(environ, cwd, Path(named) if named else None)
    path = select_file(flag, environ, work_root)
    body, own = _entry(path, fleet, environ, notes) if path else ({}, None)
    name = fleet or environ.get(FLEET_VARIABLE, "").strip() or own
    if name is not None:
        check_name(name, "fleet")
    return FleetConfig(work_root, path, name, body)
