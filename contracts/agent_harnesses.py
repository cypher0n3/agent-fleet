"""The harness definitions, kind agent-fleet-harnesses (docs/specs/fleet-config.md, Harness Definitions).

A harness is the coding-agent program an agent runs in. The one file is shipped as `agent-harnesses.yaml`; a fleet
configuration never holds a definition, and an agent entry only names its harness. A definition ships only once its
live check passes, proven by a test fixture or CI. Map keys (harness names) cannot be pattern-checked in the schema
subset.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Record, Text

Strings = list[Text]


class Launch(Record):
    """How a harness starts an agent: the command, its environment, and its final arguments."""

    command: Strings
    env: dict[str, Text] | None = None
    final_args: Strings | None = None


class SettingArgs(Record):
    """The command-line options that set a harness's model, effort, and backend."""

    model: Strings | None = None
    effort: Strings | None = None
    backend: Strings | None = None


class CurrentFile(Record):
    """Where a harness records its current model and effort in a file."""

    file: Text
    model: Text
    effort: Text


class CurrentScreen(Record):
    """How a harness shows its current model and effort on screen."""

    screen: Text


class Trust(Record):
    """One step that clears a harness's startup trust prompt."""

    step: Literal["none", "prompt_per_folder", "trusted_workspaces"]
    record: Text | None = None
    form: Literal["claude_json", "codex_toml", "grok_toml", "cursor_marker", "trusted_list"] | None = None


class SessionFiles(Record):
    """Where a harness keeps its session transcripts, running state, and memory."""

    transcripts: Text
    running: Text
    memory: Text | None = None


class Goal(Record):
    """How a task is sent as a goal. `command` goes before the task text; `requires` names the plugin that provides
    it, which the setup check confirms is installed by running `probe`, an argv that lists plugins."""

    command: Text
    requires: Text | None = None
    probe: Strings | None = None


class Harness(Record):
    """One harness definition. `current.effort` carries the one thinking or effort level. `herdr_kind` is the name
    herdr knows the harness by, the value of `--kind` for herdr and `herdr_send.py`; absent means the harness name."""

    herdr_kind: Text | None = None
    goal: Goal | None = None
    command: Text | None = None
    launch: Launch | None = None
    start_args: Strings | None = None
    session_args: Strings | None = None
    setting_args: SettingArgs | None = None
    ready: Text | None = None
    title: Text | None = None
    naming: Text | None = None
    quit: Text | None = None
    quit_line: Text | None = Field(None, description="A regex over the exit output with the group `id`.")
    herdr_session_ids: bool | None = Field(None, description="False distrusts herdr's session ids; absent trusts them.")
    exit_prompt: Text | None = None
    blocked_pattern: Text | None = None
    current: CurrentFile | CurrentScreen | None = None
    trust: Trust | None = None
    stall_ignore: Strings | None = None
    compacting: Text | None = None
    session_scope: Literal["start_folder", "global"] | None = None
    session_files: SessionFiles | None = None


class HarnessesFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-harnesses"]
    harnesses: dict[str, Harness]
