"""The helper's work: finish the handover of a moved fleet's launchd jobs, or put the whole move back.

Satisfies the "Installed Units" section of docs/specs/moved-specifications.md. The helper takes the move lock,
waiting up to two minutes, and changes nothing when it cannot. It reads and revalidates the record, checks the
folder is at its new path, finishes rewriting the plists, unloads the handed job and loads it from its new
plist, loads each other recorded job that is still missing, and removes the record. When a step fails, an
interrupt included, it puts the folder, the plists, and every job back on the old path from the record, leaves
the reason in the record, and fails; an interrupt is raised again once the undo is done.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import write_text_atomic
from agent_fleet_lib.locked_file import locked

from . import unit_move_record
from .unit_move_launchd import Launchd

LOCK_SECONDS = 120.0
PROBLEMS = (FleetError, OSError)


@dataclass
class Move:
    """One handover: the fleet, the handed label, the record and its path, the launchd, and the notes written."""

    fleet: str
    label: str
    record: Path
    launchd: Launchd
    data: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def plist(self, folder: str, job: dict) -> str:
        """Return the path of a job's plist inside the fleet folder at `folder`."""
        return str(Path(folder) / "launchd" / job["plist"])

    def save(self) -> None:
        """Save the record."""
        unit_move_record.save(self.record, self.data)

    def rewrite(self, source: str, target: str) -> None:
        """Rewrite each plist of the target folder whose text names `source` to name `target`; leave binaries."""
        for job in self.data["jobs"]:
            path = Path(self.plist(target, job))
            try:
                text = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                continue
            if source in text:
                write_text_atomic(path, text.replace(source, target))


def _hand_over(move: Move) -> None:
    """Move the handed job first, then every other recorded job that is not loaded from its new plist."""
    new = move.data["new"]
    jobs = sorted(move.data["jobs"], key=lambda job: job["label"] != move.label)
    for job in jobs:
        plist, state = move.plist(new, job), move.launchd.state(job["label"])
        if state.loaded and state.path == plist:
            continue
        if state.loaded:
            move.launchd.unload(job["label"])
        move.launchd.load(job["label"], plist, job["running"])
        job["reloaded"] = True
        move.save()
        move.notes.append(f"Note: reloaded {job['label']} from {plist}")


def _step(failures: list[str], action) -> None:
    try:
        action()
    except PROBLEMS as error:
        failures.append(str(error))


def _unload_from_new(move: Move, failures: list[str]) -> None:
    for job in move.data["jobs"]:
        def one(job=job) -> None:
            state = move.launchd.state(job["label"])
            if state.loaded and state.path != move.plist(move.data["old"], job):
                move.launchd.unload(job["label"])

        _step(failures, one)


def _put_folder_back(move: Move) -> None:
    old, new = move.data["old"], move.data["new"]
    if Path(new).exists() and not os.path.lexists(old):
        os.rename(new, old)
    move.rewrite(new, old)


def _load_from_old(move: Move, failures: list[str]) -> None:
    for job in move.data["jobs"]:
        def one(job=job) -> None:
            plist = move.plist(move.data["old"], job)
            state = move.launchd.state(job["label"])
            if not state.loaded:
                move.launchd.load(job["label"], plist, job["running"])

        _step(failures, one)


def _undo(move: Move, reason: str) -> str:
    """Put the folder, plists, and jobs back on the old path; return the failure text and keep it in the record."""
    failures: list[str] = []
    move.data.update(state="undone", failure=reason)
    _step(failures, move.save)
    _unload_from_new(move, failures)
    _step(failures, lambda: _put_folder_back(move))
    _load_from_old(move, failures)
    if failures:
        move.data["state"] = "failed"
        move.data["failure"] = f"{reason}; restoring the old path failed: {'; '.join(failures)}"
    _step(failures, move.save)
    old = move.data["old"]
    if failures:
        return (f"could not finish moving {old} to {move.data['new']}: {reason}; restoring the jobs to {old} "
                f"failed ({'; '.join(failures)}); the record {move.record} stays")
    return f"could not finish moving {old} to {move.data['new']}: {reason}; the jobs are back on {old}"


def _finish(move: Move) -> None:
    new = move.data["new"]
    if not Path(new).is_dir():
        raise FleetError("unit_move_failed", f"the fleet folder is not at {new}", subject=new)
    move.rewrite(move.data["old"], new)
    _hand_over(move)


def finish(fleet: str, label: str, environ: dict, launchd: Launchd, lock_seconds: float = LOCK_SECONDS) -> Move:
    """Finish the handover of `label` for the fleet under the move lock, or undo the move; return the move.

    A lock that is not free in `lock_seconds` is `lock_timeout` and nothing changes. A failure after the lock
    is `unit_move_failed` with the undo's outcome, and the record keeps the reason.
    """
    path = unit_move_record.record_path(environ, fleet)
    with locked(unit_move_record.lock_base(environ, fleet), lock_seconds):
        data = unit_move_record.load(path, fleet)
        if label not in {job["label"] for job in data["jobs"]}:
            raise FleetError("unit_move_failed", f"{path} does not record the job {label}", subject=label)
        if data.get("state") in ("undone", "failed"):
            raise FleetError("unit_move_failed", f"the move was already put back: {data.get('failure')}",
                             subject=str(path))
        move = Move(fleet, label, path, launchd, data)
        try:
            _finish(move)
        except PROBLEMS as error:
            raise FleetError("unit_move_failed", _undo(move, str(error)), subject=str(path)) from error
        except KeyboardInterrupt:
            _undo(move, "interrupted")
            raise
        path.unlink()
    return move
