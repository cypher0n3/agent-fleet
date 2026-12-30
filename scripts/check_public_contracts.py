"""Fail when a public function states no contract (agent-fleet-lib: The Gate, step 6; R-LIB-071).

Usage: check_public_contracts.py [PATH ...]. A path is a Python file or a folder searched for Python files; with no
path it reads every Python file under the `scripts` folder of each skill folder (one with a SKILL.md).
A public function is a function or method whose name does not start with an underscore, outside nested functions
and private classes. Its contract is stated when its docstring holds a `pre:` line and a `post:` line (PEP 316), or
when its body starts with assert statements, after an optional docstring.
Exit 0 when every public function states one, 1 when some do not (each printed as `path:line: name`), 2 when a path
cannot be read or parsed.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
Function = ast.FunctionDef | ast.AsyncFunctionDef
PRE = re.compile(r"^\s*pre:", re.MULTILINE)
POST = re.compile(r"^\s*post:", re.MULTILINE)


def states_contract(function: Function) -> bool:
    """Return whether the function has a PEP 316 `pre:` and `post:` docstring or leading assert statements.

    pre: isinstance(function, FUNCTIONS)
    post: isinstance(__return__, bool)
    """
    docstring = ast.get_docstring(function, clean=False) or ""
    if PRE.search(docstring) and POST.search(docstring):
        return True
    body = function.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    return bool(body) and isinstance(body[0], ast.Assert)


def _public_functions(nodes: list[ast.stmt], prefix: str = "") -> list[tuple[Function, str]]:
    """Return each public function in the statements, with its dotted name, descending into public classes."""
    found = []
    for node in nodes:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            found.extend(_public_functions(node.body, f"{prefix}{node.name}."))
        elif isinstance(node, FUNCTIONS) and not node.name.startswith("_"):
            found.append((node, f"{prefix}{node.name}"))
    return found


def missing_contracts(source: str) -> list[tuple[int, str]]:
    """Return the line and dotted name of each public function in `source` that states no contract.

    pre: isinstance(source, str)
    post: all(line >= 1 for line, _ in __return__)
    """
    tree = ast.parse(source)
    return [(function.lineno, name) for function, name in _public_functions(tree.body)
            if not states_contract(function)]


def shipped_files(root: Path) -> list[Path]:
    """Return every Python file under the `scripts` folder of each skill folder (one with a SKILL.md) of `root`.

    pre: isinstance(root, Path)
    post: __return__ == sorted(__return__)
    """
    return sorted(path for skill in root.glob("*/SKILL.md") for path in (skill.parent / "scripts").rglob("*.py"))


def _expand(paths: list[str]) -> list[Path]:
    """Return the named files, with each named folder replaced by the Python files under it."""
    files: list[Path] = []
    for name in paths:
        path = Path(name)
        files.extend(sorted(path.rglob("*.py")) if path.is_dir() else [path])
    return files


def main(argv: list[str]) -> int:
    """Check the named paths, or the shipped skill scripts, and return the exit status.

    pre: argv holds paths, or is empty
    post: __return__ in (0, 1, 2)
    """
    files = _expand(argv) if argv else shipped_files(ROOT)
    found = False
    for path in files:
        try:
            missing = missing_contracts(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, SyntaxError) as error:
            print(f"Error: cannot check {path}: {error}", file=sys.stderr)
            return 2
        for line, name in missing:
            print(f"{path}:{line}: {name}")
            found = True
    if found:
        print("Error: public functions must state pre: and post: lines or leading asserts.", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
