"""Check that every requirement id is traced by a specification section, a feature scenario, and a test.

Reads the requirement ids (`- R-XXX-000:` items in docs/requirements/requirements.md), the `Traces To:` lines
of docs/specs/*.md, the `@R-...` tags of tests/features/**/*.feature, and the ids cited in tests/**/test_*.py.
A test cites an id by any mention of it in a test file (docstring, comment, or code).
Ids given to `--ids` may be ranges: `R-AAA-001..006` or `R-AAA-001..R-AAA-006`, inclusive.
Prints one YAML document and exits 0 when everything selected is traced, 1 when a problem is found.
Run through `just check-traceability`; the standard library is enough.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import gherkin_lite

ID = re.compile(r"\bR-[A-Z]+-\d{3}\b")
REQUIREMENT_ITEM = re.compile(r"^- (R-[A-Z]+-\d{3}):", re.MULTILINE)
TRACES_TO = re.compile(r"^Traces To:(.*)$", re.MULTILINE)
SAFE_SCALAR = re.compile(r"^[A-Za-z0-9_./@-]+$")
RANGE = re.compile(r"^(R-[A-Z]+)-(\d{3})\.\.(?:(?:\1-)?(\d{1,3}))$")
REQUIREMENTS_FILE = "docs/requirements/requirements.md"
FEATURES_DIR = "tests/features"


def split_ids(value: str) -> list[str]:
    """Split an id list on commas and spaces and expand ranges, keeping order and dropping repeats.

    A range is `R-AAA-001..006` or `R-AAA-001..R-AAA-006`; it covers every id between its ends, inclusive.

    pre: isinstance(value, str)
    post: all(" " not in i and "," not in i and ".." not in i for i in __return__)
    post: len(set(__return__)) == len(__return__)
    """
    ids: list[str] = []
    for part in re.split(r"[,\s]+", value):
        if ".." in part:
            ids += _expand(part)
        elif part:
            ids.append(part)
    return list(dict.fromkeys(ids))


def _expand(part: str) -> list[str]:
    """Expand one range, or raise ValueError when it is malformed, backwards, or across prefixes."""
    match = RANGE.match(part)
    if not match:
        raise ValueError(f"bad id range '{part}': write R-AAA-001..006 or R-AAA-001..R-AAA-006 with one prefix")
    prefix, first, last = match.group(1), int(match.group(2)), int(match.group(3))
    if last < first:
        raise ValueError(f"bad id range '{part}': the range runs backwards")
    return [f"{prefix}-{number:03d}" for number in range(first, last + 1)]


def requirement_ids(text: str) -> list[str]:
    """The requirement ids defined by list items, in file order.

    pre: isinstance(text, str)
    post: len(set(__return__)) == len(__return__)
    """
    return list(dict.fromkeys(REQUIREMENT_ITEM.findall(text)))


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def spec_traces(root: Path) -> dict[str, list[str]]:
    """Map each id to the `file:line` of the Traces To lines that cite it.

    pre: isinstance(root, Path)
    post: all(places for places in __return__.values())
    """
    found: dict[str, list[str]] = {}
    for path in sorted((root / "docs/specs").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for match in TRACES_TO.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            for req in ID.findall(match.group(1)):
                found.setdefault(req, []).append(f"{_relative(root, path)}:{line}")
    return found


def feature_scenarios(root: Path) -> tuple[dict[str, list[str]], list[dict]]:
    """Map each id to the scenarios tagged with it, and list the feature-file problems found.

    A scenario is tagged by its own tags, its Rule's, or its Feature's, written `@R-XXX-000`.

    pre: isinstance(root, Path)
    post: all(places for places in __return__[0].values())
    """
    tagged: dict[str, list[str]] = {}
    problems: list[dict] = []
    for path in sorted((root / "tests/features").glob("**/*.feature")):
        name = _relative(root, path)
        try:
            feature = gherkin_lite.parse(path.read_text(encoding="utf-8"))
        except gherkin_lite.GherkinError as error:
            problems.append({"code": "feature_syntax", "where": f"{name}:{error.line}", "detail": str(error)})
            continue
        for scenario in feature["scenarios"]:
            where = f"{name}:{scenario['line']}"
            ids = [i for tag in scenario["tags"] for i in ID.findall(tag.lstrip("@"))]
            if not ids:
                problems.append({"code": "scenario_untagged", "where": where, "name": scenario["name"]})
            for req in ids:
                tagged.setdefault(req, []).append(where)
    return tagged, problems


def test_citations(root: Path) -> dict[str, list[str]]:
    """Map each id to the test files under tests/ that cite it.

    pre: isinstance(root, Path)
    post: all(places for places in __return__.values())
    """
    cited: dict[str, list[str]] = {}
    for path in sorted((root / "tests").glob("**/test_*.py")):
        for req in dict.fromkeys(ID.findall(path.read_text(encoding="utf-8"))):
            cited.setdefault(req, []).append(_relative(root, path))
    return cited


def _unknown(known: set[str], sources: dict[str, dict[str, list[str]]]) -> list[dict]:
    """One problem per unknown id and place it is cited."""
    return [
        {"code": "unknown_id", "id": req, "where": where}
        for places in sources.values()
        for req, wheres in sorted(places.items())
        if req not in known
        for where in wheres
    ]


def _rows(selected: list[str], found: dict[str, dict[str, list[str]]]) -> list[dict]:
    """One row per selected id, naming the kinds of trace it lacks."""
    return [{"id": req, "missing": [name for name, places in found.items() if req not in places]} for req in selected]


def check(
    root: Path,
    *,
    ids: str = "",
    prefix: str = "",
    features: bool = False,
    strict: bool = False,
) -> dict:
    """Build the traceability report for the repository at `root`; a bad range in `ids` raises ValueError.

    With `features`, only the feature files are checked, and a selection by `ids` or `prefix` also reports
    each selected id that no scenario tags.

    pre: isinstance(root, Path)
    post: set(__return__) == {"ok", "requirements", "problems"}
    post: __return__["ok"] == (not __return__["problems"] and all(not r["missing"] for r in __return__["requirements"]))
    """
    wanted = split_ids(ids)
    source = root / REQUIREMENTS_FILE
    if not source.is_file():
        problem = {"code": "requirements_missing", "where": REQUIREMENTS_FILE}
        return {"ok": False, "requirements": [], "problems": [problem]}
    known = requirement_ids(source.read_text(encoding="utf-8"))
    specs = spec_traces(root)
    scenarios, problems = feature_scenarios(root)
    problems += [{"code": "unknown_id", "id": i, "where": "--ids"} for i in wanted if i not in known]
    selected = [i for i in known if (not wanted or i in wanted) and i.startswith(prefix)]
    if features:
        if not (root / FEATURES_DIR).is_dir():
            problems.append({"code": "features_missing", "where": FEATURES_DIR})
        problems += _unknown(set(known), {"tags": scenarios})
        rows = _rows(selected, {"scenario": scenarios}) if wanted or prefix else []
    else:
        if strict:
            problems += _unknown(set(known), {"specs": specs, "tags": scenarios})
        rows = _rows(selected, {"spec": specs, "scenario": scenarios, "test": test_citations(root)})
    return {"ok": not problems and all(not r["missing"] for r in rows), "requirements": rows, "problems": problems}


def _scalar(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    text = str(value)
    return text if SAFE_SCALAR.match(text) else '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render(document: dict) -> str:
    """Write a record of scalars, lists of scalars, and lists of such records as YAML.

    pre: isinstance(document, dict)
    post: __return__.endswith("\\n")
    """
    lines: list[str] = []
    for key, value in document.items():
        if not isinstance(value, list):
            lines.append(f"{key}: {_scalar(value)}")
        elif not value:
            lines.append(f"{key}: []")
        else:
            lines.append(f"{key}:")
            for item in value:
                lines += _item(item, "  ")
    return "\n".join(lines) + "\n"


def _item(item: object, indent: str) -> list[str]:
    if not isinstance(item, dict):
        return [f"{indent}- {_scalar(item)}"]
    lines: list[str] = []
    for position, (key, value) in enumerate(item.items()):
        lead = f"{indent}  " if position else f"{indent}- "
        if isinstance(value, list):
            inner = ", ".join(_scalar(v) for v in value)
            lines.append(f"{lead}{key}: [{inner}]")
        else:
            lines.append(f"{lead}{key}: {_scalar(value)}")
    return lines


def main(argv: list[str] | None = None) -> int:
    """Run the check, print the report, and return the exit status (0 traced, 1 problems).

    A bad `--ids` range exits 2 with a message on standard error.

    pre: argv is None or all(isinstance(a, str) for a in argv)
    post: __return__ in (0, 1)
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ids", default="", help="check only these ids: commas or spaces, ranges as R-AAA-001..006")
    parser.add_argument("--prefix", default="", help="check only ids starting with this prefix, such as R-LIB")
    parser.add_argument("--features", action="store_true", help="check only the feature files: syntax and tags")
    parser.add_argument(
        "--strict", action="store_true", help="also fail on ids that a Traces To line or a feature tag cites, undefined"
    )
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="the repository root")
    args = parser.parse_args(argv)
    try:
        report = check(Path(args.root), ids=args.ids, prefix=args.prefix, features=args.features, strict=args.strict)
    except ValueError as error:
        parser.error(str(error))
    sys.stdout.write(render(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
