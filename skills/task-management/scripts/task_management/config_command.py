"""The `config` command: show the effective ref settings, and change the board's or the user's.

Satisfies R-TODOS-102 (print the effective kinds and trackers with their source; add and remove kinds and trackers
in the board's settings, or the user's file with `--user`; refuse an invalid name or tracker type and a removal of
what the target does not hold), R-TODOS-099 and R-TODOS-100 (the settings keys), R-FMT-022 (a board change sets
`meta.updated`).
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import fileio, records, schema_lite, yaml_subset
from agent_fleet_lib.errors import UsageError, remedy
from agent_fleet_lib.locked_file import locked

from . import settings, store
from .commands import finish
from .problems import refuse
from .session import Session
from .vocabulary import BUILT_IN_KINDS

CHANGE_KEYS = ("ref_type", "remove_ref_type", "tracker", "remove_tracker", "type", "url")


def valid_name(name: str) -> str:
    """Return the name in lower case when it fits the name form, else refuse."""
    folded = name.strip().lower()
    if not settings.NAME.fullmatch(folded):
        raise refuse("field_invalid", f"{name!r} is not a name: a lower-case letter, then up to 31 letters, digits, "
                     "hyphens, or underscores", subject=name)
    return folded


def change(target: dict, args: dict, where: str) -> list[dict]:
    """Apply the change switches to a settings mapping in order, and return the changes made (R-TODOS-102)."""
    kinds = list(target.get("ref_types", []))
    trackers = dict(target.get("trackers", {}))
    for name in map(valid_name, args.get("remove_ref_type", [])):
        if name not in kinds:
            extra = "; built-in kinds cannot be removed" if name in BUILT_IN_KINDS else ""
            raise refuse("settings_invalid", f"the kind {name!r} is not in {where}{extra}", subject=name,
                         remedies=[remedy("show what is set with todos.py config, and name one of those")])
        kinds.remove(name)
    for name in map(valid_name, args.get("ref_type", [])):
        if name not in kinds:
            kinds.append(name)
    for name in map(valid_name, args.get("remove_tracker", [])):
        if name not in trackers:
            raise refuse("settings_invalid", f"the tracker {name!r} is not in {where}", subject=name,
                         remedies=[remedy("show what is set with todos.py config, and name one of those")])
        del trackers[name]
    if any(key in args for key in ("tracker", "type", "url")):
        name = _tracker_name(args)
        trackers[name] = {"type": args["type"], **({"url": args["url"]} if "url" in args else {})}
    changes = [records.change("ref_types", target.get("ref_types"), kinds or None),
               records.change("trackers", target.get("trackers"), trackers or None)]
    for key, value in (("ref_types", kinds), ("trackers", trackers)):
        if value:
            target[key] = value
        else:
            target.pop(key, None)
    return [item for item in changes if item["old"] != item["new"]]


def _tracker_name(args: dict) -> str:
    if "tracker" not in args or "type" not in args:
        raise UsageError("--tracker NAME needs --type TYPE, and --type and --url need --tracker", subject="tracker")
    return valid_name(args["tracker"])


def effective(session: Session, body: dict) -> dict:
    """Return the effective settings with the layer of each kind and tracker."""
    layered = settings.load(body, session)
    kinds: dict[str, list] = {"board": [], "user": [], "built_in": []}
    for name, layer in layered.kinds.items():
        kinds[layer].append(name)
    trackers = {name: dict(item) for name, item in sorted(layered.trackers.items())}
    text = f"{len(layered.kinds)} kinds, {len(trackers)} trackers"
    return session.attach({"board": str(session.path), "user_file": str(layered.user_path), "ref_types": kinds,
                           "trackers": trackers, "summary": {"count": len(layered.kinds), "text": text}})


def _read_user(path: Path, session: Session) -> dict:
    try:
        data = yaml_subset.loads(fileio.read_text(path)) if path.exists() else {}
        settings.repair_user(data, session)
        schema_lite.validate(data or settings.header(), settings.USER_SCHEMA)
    except (yaml_subset.YamlError, schema_lite.SchemaValidationError) as error:
        raise refuse("settings_invalid", f"{path} is not a valid settings file: {error}", subject=str(path),
                     remedies=[remedy(f"fix or remove the key the message names in {path}")]) from error
    return data or settings.header()


def _change_user(session: Session, args: dict, path: Path) -> list[dict]:
    where = f"the user settings file {path}"
    path.parent.mkdir(parents=True, exist_ok=True)
    with locked(path):
        before = len(session.notes)
        data = _read_user(path, session)
        changes = change(data, args, where)
        if changes:
            if len(session.notes) > before:
                store.keep_original(session, path)
            fileio.write_text_atomic(path, yaml_subset.dumps({**settings.header(), **data}))
    return changes


def config(session: Session, args: dict) -> dict:
    """Show the settings, or change the board's (or with `--user` the user's) and report the changes."""
    if not any(key in args for key in CHANGE_KEYS):
        return effective(session, store.view(session))
    if args.get("user"):
        path = settings.user_file(session.environment)
        changes = _change_user(session, args, path)
        return finish(session, args, records.result_record("updated" if changes else "unchanged", "settings",
                                                           None, str(path), changes))
    with store.editing(session) as body:
        target = body.setdefault("config", {})
        changes = change(target, args, "the board settings")
        if not target:
            del body["config"]
        if changes:
            store.commit(session, body)
        return finish(session, args, records.result_record("updated" if changes else "unchanged", "settings",
                                                           None, str(session.path), changes))
