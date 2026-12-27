"""Saved send messages: one NDJSON file per message in the target pane's folder, delivered oldest first.

Satisfies R-FMT-027 (a short agent-only record is NDJSON), R-FMT-016 and R-FMT-017 (one flat list per pane; the
record's `state` is the only state, with no `sent/` or `dead/` folder), R-FMT-024 (every record is checked against its
schema before it is written and when it is read), R-STATE-014 (the saved message machine `SAVED_MESSAGE`; a claim is
taken under the record's lock, so a message is either sent or killed, never both), R-STATE-021 (the dead reasons),
R-SEND-009 (a claim older than 60 seconds is read as interrupted, and its message is never sent again), R-SEND-016
(a 20-character minimum and a 60 second window for the repeat check), R-FMT-014 (stored times are ISO 8601 with the
local offset), R-COMPAT-002 (an old-format file is reported and never changed), R-OUT-012 (a stray file is a warning).
"""

from __future__ import annotations

import contextlib
import hashlib
import re
from pathlib import Path

from agent_fleet_lib import envelope, ndjson, schema_lite
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import write_text_atomic
from agent_fleet_lib.locked_file import lock_path, locked
from agent_fleet_lib.machine_tables import SAVED_MESSAGE
from agent_fleet_lib.time_forms import unique_compact

from .stamps import instant, moment, seconds_of

KIND = "agent-fleet-saved-message"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "assets" / "saved-message-schema.yaml"
MIN_TTL = 1800.0
CLAIM_STALE = 60.0
SENT_KEEP = 3600.0
DEAD_KEEP = 7 * 86400.0
REPEAT_WINDOW = 60.0
MIN_REPEAT_LENGTH = 20
SUFFIX = ".ndjson"
_DIR_NAME = re.compile(r"^(w[0-9A-Za-z]+)-(p[0-9A-Za-z]+)$")
DEAD_STATES = ("dead_unsent", "dead_possibly_delivered")
FINAL_STATES = ("sent", "dropped", *DEAD_STATES)


def schema() -> schema_lite.Schema:
    """Return the saved message schema."""
    return schema_lite.load_schema(SCHEMA_PATH)


def dir_name(pane: str) -> str:
    """Return the folder name of a pane id: `w1:p2` is stored as `w1-p2`."""
    return pane.replace(":", "-").replace("/", "-")


def pane_of(name: str) -> str:
    """Return the pane id a folder holds, so a report shows the `w1:p2` form."""
    match = _DIR_NAME.match(name)
    return f"{match.group(1)}:{match.group(2)}" if match else name


def digest_of(text: str, pointer: str | None = None) -> str:
    """Return the digest of the message text and its pointer, for the repeat check."""
    return hashlib.sha256(f"{text}\0{pointer or ''}".encode()).hexdigest()[:16]


def summarize(record: dict) -> dict:
    """Return the view of a record a report shows: its fields, and the text cut to a preview."""
    keys = ("id", "state", "created_at", "expires_at", "attempts", "last_refusal", "dead_reason", "refusal_reason",
            "from", "from_pane", "sent_at", "reported_at")
    view = {key: record[key] for key in keys if record.get(key) is not None}
    text = record["text"]
    view["text_preview"] = text[:80] + ("..." if len(text) > 80 else "")
    return view


class Store:
    """The saved messages of one target pane."""

    def __init__(self, root: Path, pane: str) -> None:
        """Open the store of a pane given as a pane id (`w1:p2`) or as its folder name (`w1-p2`)."""
        self.pane = pane_of(pane)
        self.dir = root / dir_name(self.pane)
        self.warnings: list[dict] = []

    def path(self, message_id: str) -> Path:
        """Return the file of a message id; an id with a folder part is refused."""
        if Path(message_id).name != message_id or not message_id:
            raise FleetError("message_unknown", f"{message_id!r} is not a message id", subject=message_id)
        return self.dir / f"{message_id}{SUFFIX}"

    def _read(self, path: Path) -> dict | None:
        """Read one file; a file that cannot be read is a warning and None, and it is never changed."""
        try:
            records = envelope.load_records(path, schema())
            if len(records) != 1:
                raise FleetError("ndjson_invalid", f"{path} must hold exactly one record", subject=str(path))
        except FleetError as error:
            if error.code == "file_missing":
                return None
            self.warnings.append({"code": error.code, "subject": str(path), "message": error.message})
            return None
        return records[0]

    def get(self, message_id: str) -> dict | None:
        """Return one message, or None when it is gone or unreadable."""
        return self._read(self.path(message_id))

    def records(self) -> list[dict]:
        """Return every readable message, oldest first."""
        if not self.dir.is_dir():
            return []
        found = [record for record in (self._read(path) for path in sorted(self.dir.glob(f"*{SUFFIX}"))) if record]
        return sorted(found, key=lambda record: (seconds_of(record["created_at"]), record["id"]))

    def in_state(self, *states: str) -> list[dict]:
        """Return the messages in any of `states`, oldest first."""
        return [record for record in self.records() if record["state"] in states]

    def waiting(self) -> list[dict]:
        """Return the messages waiting for delivery, oldest first."""
        return self.in_state("waiting")

    def _write(self, path: Path, record: dict) -> None:
        document = {"schema": 1, "kind": KIND, **record}
        schema_lite.check(schema(), document, str(path))
        write_text_atomic(path, ndjson.dumps_line(document) + "\n", 0o600)

    def new_id(self, now: float) -> str:
        """Return a message id: the compact local time, with `-<n>` after a clash in the same second."""
        taken = {path.name.removesuffix(SUFFIX) for path in self.dir.glob(f"*{SUFFIX}")} if self.dir.is_dir() else set()
        return unique_compact(moment(now), taken)

    def save(self, record: dict) -> None:
        """Save a new waiting message (the entry `save` of the machine)."""
        record["state"] = SAVED_MESSAGE.enter("save", record["id"])
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.dir.chmod(0o700)
        with locked(self.path(record["id"])):
            self._write(self.path(record["id"]), record)

    def change(self, message_id: str, fields: dict, *, state: str | None = None, source: tuple[str, ...] = (),
               event: str | None = None) -> dict | None:
        """Change a message under its lock and return it; None when it is gone or not in one of `source`.

        With `state`, the machine must allow the move from the stored state (`event` is its guard name when guarded).
        """
        path = self.path(message_id)
        if not path.exists():
            return None
        with locked(path) as real:
            record = self._read(real)
            if record is None or source and record["state"] not in source:
                return None
            if state is not None:
                SAVED_MESSAGE.check(record["state"], state, subject=message_id)
                record["state"] = state
            record.update(fields)
            self._write(real, record)
        return record

    def claim(self, message_id: str, now: float) -> dict | None:
        """Claim a waiting message; None when another sender got it first."""
        return self.change(message_id, {"claimed_at": instant(now)}, state="claimed", source=("waiting",))

    def mark_sent(self, message_id: str, now: float, **fields: object) -> dict | None:
        """Record a claimed message as delivered."""
        return self.change(message_id, {"sent_at": instant(now), "ended_at": instant(now), **fields}, state="sent",
                           source=("claimed",))

    def kill(self, message_id: str, now: float, reason: str, **fields: object) -> dict | None:
        """End a waiting or claimed message with a dead reason; it is never sent.

        A waiting message dies unsent, a claimed one possibly delivered (the state follows from the reason).
        """
        state = "dead_possibly_delivered" if reason in ("interrupted_during_send", "send_failed") else "dead_unsent"
        source = ("claimed",) if state == "dead_possibly_delivered" else ("waiting",)
        return self.change(message_id, {"dead_reason": reason, "ended_at": instant(now), **fields}, state=state,
                           source=source)

    def drop(self, message_id: str, now: float) -> dict | None:
        """Drop a waiting message by the operator's or caller's request; a claimed one is not dropped."""
        return self.change(message_id, {"ended_at": instant(now)}, state="dropped", source=("waiting",))

    def note_refusal(self, message_id: str, attempts: int, refusal: dict) -> None:
        """Record the latest refusal on a waiting message."""
        self.change(message_id, {"attempts": attempts, "last_refusal": refusal}, source=("waiting",))

    def recent(self, digest: str, sender: str | None, now: float) -> dict | None:
        """Return a message with this digest and sender saved, or sent, within the repeat window."""
        for record in self.in_state("waiting", "claimed", "sent"):
            stamp = record["sent_at"] or record["created_at"]
            if record["digest"] == digest and record["from"] == (sender or "") and \
                    now - seconds_of(stamp) <= REPEAT_WINDOW:
                return record
        return None

    def unreported_dead(self, now: float) -> list[dict]:
        """Return the dead messages not yet reported, marking each reported."""
        reported = []
        for record in self.in_state(*DEAD_STATES):
            if record["reported_at"] is None:
                changed = self.change(record["id"], {"reported_at": instant(now)})
                reported.append(summarize(changed or record))
        return reported

    def sweep(self, now: float) -> None:
        """Expire old waiting messages, retire stale claims, and remove old finished records."""
        for record in self.records():
            state, stamp = record["state"], seconds_of(record["created_at"])
            if state == "waiting" and seconds_of(record["expires_at"]) <= now:
                self.kill(record["id"], now, "expired")
            elif state == "claimed" and now - seconds_of(record["claimed_at"]) > CLAIM_STALE:
                self.kill(record["id"], now, "interrupted_during_send")
            elif state in FINAL_STATES:
                ended = seconds_of(record.get("ended_at") or record["sent_at"] or record["created_at"])
                keep = DEAD_KEEP if state in DEAD_STATES else SENT_KEEP
                if now - max(ended, stamp) > keep:
                    self._remove(record["id"])

    def _remove(self, message_id: str) -> None:
        path = self.path(message_id)
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        with contextlib.suppress(FileNotFoundError):
            lock_path(path).unlink()


def all_stores(root: Path) -> list[Store]:
    """Return a store for every pane folder (`w1-p2`) under the state folder; any other folder is not a pane's."""
    if not root.is_dir():
        return []
    return [Store(root, entry.name) for entry in sorted(root.iterdir()) if entry.is_dir() and _DIR_NAME.match(entry.name)]
