"""Where the shared data files are, and one reader for them.

Satisfies R-LIB-024 (the exit table and the closed lists are data files that code and documents read).

The reader takes the one shape those files use: top-level keys that each hold a list of scalars or a list of
flat mappings.
"""

from __future__ import annotations

from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"


def _scalar(text: str) -> bool | int | str:
    """Return one scalar: a quoted string, a boolean, an integer, or a plain string."""
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if text in ("true", "false"):
        return text == "true"
    if text.lstrip("-").isdigit():
        return int(text)
    return text


def _pair(text: str) -> tuple[str, str]:
    """Split `key: value` at its first colon followed by a space or the end; raise ValueError when it has none."""
    key, colon, value = text.partition(":")
    if not colon or value[:1] not in ("", " "):
        raise ValueError(f"not a key and value: {text!r}")
    return key.strip(), value.strip()


def parse(text: str) -> dict:
    """Return the mapping in `text`, a data file of the shape described in the module text.

    pre: isinstance(text, str)
    post: isinstance(__return__, dict)
    raises: ValueError
    """
    result: dict = {}
    current = None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            if not line.startswith(" "):
                key, value = _pair(line)
                if value:
                    raise ValueError(f"a top-level key holds a list: {line!r}")
                current = key
                result.setdefault(key, [])
            elif current is not None and line.startswith("  - "):
                items = result[current]
                body = line[4:].strip()
                if ":" in body and not body.startswith("'"):
                    key, value = _pair(body)
                    items.append({key: _scalar(value)})
                else:
                    items.append(_scalar(body))
            elif current is not None and result[current] and isinstance(result[current][-1], dict) \
                    and line.startswith("    "):
                key, value = _pair(line.strip())
                result[current][-1][key] = _scalar(value)
            else:
                raise ValueError(f"unexpected line: {line!r}")
        except ValueError as error:
            raise ValueError(f"line {number}: {error}") from error
    return result


def load_asset(name: str) -> dict:
    """Return the mapping in the shared data file `name`.

    pre: name != "" and "/" not in name
    post: isinstance(__return__, dict)
    raises: OSError, ValueError
    """
    return parse((ASSETS_DIR / name).read_text(encoding="utf-8"))
