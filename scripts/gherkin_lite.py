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
    """Line-by-line reader state: the feature, the open scenario or Background, pending tags, and doc-string mode."""

    def __init__(self) -> None:
        self.feature: dict | None = None
        self.current: dict | None = None
        self.background: dict | None = None
        self.pending: list[tuple[int, str]] = []
        self.rule_tags: list[str] = []
        self.doc_open = 0
        self.scenarios: list[dict] = []

    def feed(self, number: int, line: str) -> None:
        """Take one stripped line.

        pre: number >= 1
        post: self.doc_open >= 0
        """
        if self.doc_open:
            self.doc_open = 0 if line.startswith(DOC_STRING) else self.doc_open
            return
        if not line or line.startswith("#"):
            return
        if line.startswith("@"):
            self.pending += [(number, tag) for tag in line.split()]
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
        elif line.startswith("Background:"):
            self._background(number)
        elif line.startswith(SCENARIO_WORDS):
            self._scenario(number, line)
        elif line.startswith(("Examples:", "Scenarios:")):
            self._examples(number)
        elif line.startswith(STEP_WORDS):
            self._step(number, line)
        elif line.startswith(DOC_STRING):
            self._need_step(number, "doc string")
            self.doc_open = number
        elif line.startswith("|"):
            self._need_step(number, "table")
        elif self.current is None and not self.scenarios:
            return  # free description text under Feature:
        else:
            raise GherkinError(number, f"unrecognised line: {line}")

    def _take(self) -> list[str]:
        tags = [tag for _, tag in self.pending]
        self.pending = []
        return tags

    def _need_step(self, number: int, what: str) -> None:
        if self.current is None:
            raise GherkinError(number, f"{what} outside a step")

    def _feature(self, number: int, line: str) -> None:
        if self.feature is not None:
            raise GherkinError(number, "second Feature in one file")
        self.feature = {"name": line.split(":", 1)[1].strip(), "tags": self._take(), "line": number}

    def _background(self, number: int) -> None:
        if self.scenarios or self.background is not None:
            raise GherkinError(number, "Background after a scenario or a second Background")
        self._close()
        self.background = {"name": "Background", "line": number, "steps": [], "outline": False}
        self.current = self.background

    def _scenario(self, number: int, line: str) -> None:
        self._close()
        kind, name = line.split(":", 1)
        outline = kind in ("Scenario Outline", "Scenario Template")
        self.current = {
            "name": name.strip(),
            "kind": "Scenario Outline" if outline else "Scenario",
            "tags": [*self.feature["tags"], *self.rule_tags, *self._take()],
            "line": number,
            "steps": [],
            "outline": outline,
        }
        self.scenarios.append(self.current)

    def _examples(self, number: int) -> None:
        if self.current is None or not self.current["outline"]:
            raise GherkinError(number, "Examples outside a Scenario Outline")
        self._take()

    def _step(self, number: int, line: str) -> None:
        if self.current is None:
            raise GherkinError(number, "step outside a scenario or Background")
        self.current["steps"].append(line)

    def _close(self) -> None:
        if self.current is not None and not self.current["steps"]:
            raise GherkinError(self.current["line"], f"scenario '{self.current['name']}' has no steps")

    def finish(self) -> dict:
        """Check the end of the file and return the parsed feature.

        pre: self.doc_open >= 0
        post: set(__return__) == {"name", "tags", "background", "scenarios"}
        """
        if self.feature is None:
            raise GherkinError(0, "no Feature in the file")
        if self.doc_open:
            raise GherkinError(self.doc_open, "unclosed doc string")
        if self.pending:
            raise GherkinError(self.pending[0][0], "tag with nothing to tag")
        self._close()
        return {
            "name": self.feature["name"],
            "tags": self.feature["tags"],
            "background": self.background["steps"] if self.background else [],
            "scenarios": [{k: v for k, v in s.items() if k != "outline"} for s in self.scenarios],
        }
