"""A small Gherkin reader for the traceability check: tags, scenarios, steps, and syntax errors.

It reads the subset the feature files use (Feature, Rule, Background, Scenario, Scenario Outline, Examples,
steps, tags, comments, doc strings, and tables) with the standard library only.
"""

from __future__ import annotations

STEP_WORDS = ("Given ", "When ", "Then ", "And ", "But ", "* ")
SCENARIO_WORDS = ("Scenario Outline:", "Scenario Template:", "Scenario:", "Example:")
DOC_STRING = '"""'


class GherkinError(ValueError):
    """A feature file is malformed; `line` is the 1-based line of the fault (0 when the file is empty)."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line


def parse(text: str) -> dict:
    """Parse one feature file into {name, tags, background, scenarios}.

    pre: isinstance(text, str)
    post: set(__return__) == {"name", "tags", "background", "scenarios"}
    """
    state = _State()
    for number, raw in enumerate(text.splitlines(), start=1):
        state.feed(number, raw.strip())
    return state.finish()


class _State:
    """Line-by-line reader state: the feature, the open scenario, pending tags, and doc-string mode."""

    def __init__(self) -> None:
        self.feature: dict | None = None
        self.current: dict | None = None
        self.background: list[str] | None = None
        self.in_background = False
        self.pending: list[str] = []
        self.pending_line = 0
        self.rule_tags: list[str] = []
        self.doc_open = 0
        self.scenarios: list[dict] = []

    def feed(self, number: int, line: str) -> None:
        """Take one stripped line."""
        if self.doc_open:
            self.doc_open = 0 if line.startswith(DOC_STRING) else self.doc_open
            return
        if not line or line.startswith("#"):
            return
        if line.startswith("@"):
            self.pending_line = self.pending_line or number
            self.pending += line.split()
            return
        self._keyword(number, line)

    def _keyword(self, number: int, line: str) -> None:
        if line.startswith("Feature:"):
            self._feature(number, line)
        elif self.feature is None:
            raise GherkinError(number, "text before Feature")
        elif line.startswith("Rule:"):
            self.rule_tags = self._take()
            self.current = None
            self.in_background = False
        elif line.startswith("Background:"):
            self._background(number)
        elif line.startswith(SCENARIO_WORDS):
            self._scenario(number, line)
        elif line.startswith("Examples:") or line.startswith("Scenarios:"):
            self._examples(number)
        elif line.startswith(STEP_WORDS):
            self._step(number, line)
        elif line.startswith(DOC_STRING):
            self._doc_string(number)
        elif line.startswith("|"):
            self._table(number)
        elif self.current is None and not self.in_background and not self.scenarios:
            return  # free description text under Feature:
        else:
            raise GherkinError(number, f"unrecognised line: {line}")

    def _take(self) -> list[str]:
        tags, self.pending, self.pending_line = self.pending, [], 0
        return tags

    def _feature(self, number: int, line: str) -> None:
        if self.feature is not None:
            raise GherkinError(number, "second Feature in one file")
        self.feature = {"name": line.split(":", 1)[1].strip(), "tags": self._take(), "line": number}

    def _background(self, number: int) -> None:
        if self.scenarios or self.background is not None:
            raise GherkinError(number, "Background after a scenario or a second Background")
        self.background = []
        self.in_background = True
        self.current = None

    def _scenario(self, number: int, line: str) -> None:
        self._close()
        kind, name = line.split(":", 1)
        own = self._take()
        self.in_background = False
        self.current = {
            "name": name.strip(),
            "kind": "Scenario Outline" if kind in ("Scenario Outline", "Scenario Template") else "Scenario",
            "tags": [*self.feature["tags"], *self.rule_tags, *own],
            "line": number,
            "steps": [],
            "outline": kind in ("Scenario Outline", "Scenario Template"),
        }
        self.scenarios.append(self.current)

    def _examples(self, number: int) -> None:
        if self.current is None or not self.current["outline"]:
            raise GherkinError(number, "Examples outside a Scenario Outline")
        self._take()

    def _step(self, number: int, line: str) -> None:
        if self.in_background:
            self.background.append(line)
        elif self.current is not None:
            self.current["steps"].append(line)
        else:
            raise GherkinError(number, "step outside a scenario or Background")

    def _doc_string(self, number: int) -> None:
        if self.current is None and not self.in_background:
            raise GherkinError(number, "doc string outside a step")
        self.doc_open = number

    def _table(self, number: int) -> None:
        if self.current is None and not self.in_background:
            raise GherkinError(number, "table outside a step")

    def _close(self) -> None:
        if self.current is not None and not self.current["steps"]:
            raise GherkinError(self.current["line"], f"scenario '{self.current['name']}' has no steps")

    def finish(self) -> dict:
        """Check the end of the file and return the parsed feature."""
        if self.feature is None:
            raise GherkinError(0, "no Feature in the file")
        if self.doc_open:
            raise GherkinError(self.doc_open, "unclosed doc string")
        if self.pending:
            raise GherkinError(self.pending_line, "tag with nothing to tag")
        self._close()
        return {
            "name": self.feature["name"],
            "tags": self.feature["tags"],
            "background": self.background or [],
            "scenarios": [{k: v for k, v in s.items() if k != "outline"} for s in self.scenarios],
        }
