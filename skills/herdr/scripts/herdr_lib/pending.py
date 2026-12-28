"""Saved send messages: one flat NDJSON record per message in one file, delivered oldest first.

Satisfies R-FMT-027 (a short agent-only record is NDJSON), R-FMT-016 and R-FMT-017 and owner ruling OQ-17d (one flat
record per message, appended to the one file `saved-messages.ndjson` under its lock, with no folders and no
rename-claims; the record's `state` is the only state), R-FMT-024 (every record is checked against its schema before
it is written and when it is read), R-STATE-014 (the saved message machine `SAVED_MESSAGE`; a claim is taken under the
file's lock, so a message is either sent or killed, never both), R-STATE-021 (the dead reasons),
R-SEND-009 (a claim older than 60 seconds is read as interrupted, and its message is never sent again), R-SEND-016
(a 20-character minimum and a 60 second window for the repeat check), R-FMT-014 (stored times are ISO 8601 with the
local offset), R-COMPAT-002 (a file that cannot be read is reported and never changed), R-OUT-012 (an unreadable
file is a warning).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from agent_fleet_lib import envelope, ndjson, schema_lite
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fileio import write_text_atomic
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.machine_tables import SAVED_MESSAGE
from agent_fleet_lib.records import note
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
FILE_NAME = "saved-messages.ndjson"
_DIR_NAME = re.compile(r"^(w[0-9A-Za-z]+)-(p[0-9A-Za-z]+)$")
DEAD_STATES = ("dead_unsent", "dead_possibly_delivered")
FINAL_STATES = ("sent", "dropped", *DEAD_STATES)


def schema() -> schema_lite.Schema:
    """Return the saved message schema."""
    return schema_lite.load_schema(SCHEMA_PATH)


def dir_name(pane: str) -> str:
    """Return the file-name form of a pane id: `w1:p2` is `w1-p2`."""
    return pane.replace(":", "-").replace("/", "-")


def pane_of(name: str) -> str:
    """Return the pane id of a file-name form, so a report shows the `w1:p2` form."""
    match = _DIR_NAME.match(name)
    return f"{match.group(1)}:{match.group(2)}" if match else name


def in_schema_order(record: dict) -> dict:
    """Return the record with its keys in the order of the schema, the order a stored file is kept in."""
    order = [key for key in schema().root["properties"] if key in record]
    return {**{key: record[key] for key in order}, **{key: value for key, value in record.items() if key not in order}}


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
    """The saved messages of one target pane, kept in the one file of the send state folder."""

    def __init__(self, root: Path, pane: str) -> None:
        """Open the store of a pane given as a pane id (`w1:p2`) or in its file-name form (`w1-p2`)."""
        self.pane = pane_of(pane)
        self.root = root
        self.file = root / FILE_NAME
        self.warnings: list[dict] = []
        self.notes: list[dict] = []

    def lock_file(self) -> Path:
        """Return the file the pane's one deliverer locks."""
        return self.root / f"deliverer-{dir_name(self.pane)}.lock"

    def _load(self) -> list[dict]:
        """Return every record of every pane; an unreadable file raises and is never changed."""
        found: list[dict] = []
        try:
            records = envelope.load_records(self.file, schema(), found)
        except FleetError as error:
            if error.code == "file_missing":
                return []
            raise
        for record in records:
            if "ended_at" not in record:
                record["ended_at"] = self._derived_end(record, found)
        # A repair is noted once, however often the file is read (OQ-05: repair first, with a note).
        self.notes.extend(item for item in found if item not in self.notes)
        return records

    @staticmethod
    def _derived_end(record: dict, notes: list[dict]) -> str | None:
        """Return the `ended_at` a record without one has: null while it is live, its `sent_at` when it was sent.

        A dropped or dead message has no other time that says when it ended, so it is refused, not guessed.
        """
        if record["state"] in ("waiting", "claimed"):
            notes.append(note("defaulted", switch="ended_at", new=None, step="default_filled"))
            return None
        if record["state"] == "sent" and record.get("sent_at"):
            notes.append(note("repaired", switch="ended_at", old=None, new=record["sent_at"], step="derived"))
            return record["sent_at"]
        raise FleetError("input_unrecognized", f"the saved message {record['id']} is {record['state']} and has no "
                         "ended_at, which cannot be derived", subject=record["id"],
                         remedies=[remedy("add the time the message ended as ended_at to its line in "
                                          "saved-messages.ndjson, or remove the line")])

    def _everyone(self) -> list[dict]:
        """Read every record; a file that cannot be read is a warning and no records."""
        try:
            return self._load()
        except FleetError as error:
            self.warnings.append({"code": error.code, "subject": str(self.file), "message": error.message})
            return []

    def panes(self) -> list[str]:
        """Return the panes that have a saved message."""
        return sorted({record["pane"] for record in self._everyone()})

    def get(self, message_id: str) -> dict | None:
        """Return one message of this pane, or None when it is gone or the file is unreadable."""
        return next((record for record in self.records() if record["id"] == message_id), None)

    def records(self, strict: bool = False) -> list[dict]:
        """Return every readable message of this pane, oldest first; with `strict`, an unreadable file raises."""
        found = [record for record in (self._load() if strict else self._everyone()) if record["pane"] == self.pane]
        return sorted(found, key=lambda record: (seconds_of(record["created_at"]), record["id"]))

    def in_state(self, *states: str) -> list[dict]:
        """Return the messages in any of `states`, oldest first."""
        return [record for record in self.records() if record["state"] in states]

    def waiting(self, strict: bool = False) -> list[dict]:
        """Return the messages waiting for delivery, oldest first; with `strict`, an unreadable file raises."""
        return [record for record in self.records(strict) if record["state"] == "waiting"]

    def _rewrite(self, records: list[dict]) -> None:
        """Replace the file with `records`, each checked, in one atomic write under the held lock."""
        lines = []
        for record in records:
            document = {"schema": 1, "kind": KIND, **in_schema_order(record)}
            schema_lite.check(schema(), document, str(self.file))
            lines.append(ndjson.dumps_line(document) + "\n")
        write_text_atomic(self.file, "".join(lines), 0o600)

    def new_id(self, now: float) -> str:
        """Return a message id: the compact local time, with `-<n>` after a clash in the same second."""
        return unique_compact(moment(now), {record["id"] for record in self._everyone()})

    def save(self, record: dict) -> None:
        """Append a new waiting message (the entry `save` of the machine)."""
        if "ended_at" not in record:
            raise FleetError("validation_failed", "a new saved message carries ended_at, null until it ends",
                             subject=record["id"])
        record["state"] = SAVED_MESSAGE.enter("save", record["id"])
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with locked(self.file):
            # Under the lock: every record must be readable, and the id must be free now, not when it was chosen.
            taken = {item["id"] for item in self._load()}
            if record["id"] in taken:
                record["id"] = unique_compact(moment(seconds_of(record["created_at"])), taken)
            envelope.append_record(self.file, schema(), in_schema_order(record))
        self.file.chmod(0o600)

    def change(self, message_id: str, fields: dict, *, state: str | None = None,
               source: tuple[str, ...] = ()) -> dict | None:
        """Change a message under the file's lock and return it; None when it is gone or not in one of `source`.

        With `state`, the machine must allow the move from the stored state.
        """
        if not self.file.exists():
            return None
        with locked(self.file):
            records = self._load()
            record = next((item for item in records if item["id"] == message_id and item["pane"] == self.pane), None)
            if record is None or source and record["state"] not in source:
                return None
            if state is not None:
                SAVED_MESSAGE.check(record["state"], state, subject=message_id)
                record["state"] = state
            record.update(fields)
            self._rewrite(records)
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
        old = []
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
                    old.append(record["id"])
        if old:
            self._remove(old)

    def _remove(self, message_ids: list[str]) -> None:
        """Remove finished records of this pane under the lock."""
        with locked(self.file):
            records = self._load()
            self._rewrite([item for item in records if not (item["pane"] == self.pane and item["id"] in message_ids)])


def all_stores(root: Path) -> tuple[list[Store], list[dict]]:
    """Return a store for every pane that has a saved message, and the warnings of reading the file."""
    reader = Store(root, "")
    return [Store(root, pane) for pane in reader.panes()], reader.warnings
