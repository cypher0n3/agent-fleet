"""The commands that only read the board: list, show, and refs.

Satisfies R-TODOS-058 to R-TODOS-070 (open tasks by default, the filters, their order, a closed parent hides its
subtasks, show prints every set field and the subtasks), R-TODOS-096 and R-TODOS-103 to R-TODOS-109 (refs are
inherited and shown with links, `--ref` filters, search, the refs listing and rollup), R-TODOS-078 (readers take no
lock), R-OUT-004 and R-OUT-005 (a list holds only items, with `truncated` and a `summary` as their own fields),
R-STATE-056 (the completion time is derived from the history).
"""

from __future__ import annotations

from collections import Counter

from agent_fleet_lib import records, text_matcher

from . import models, refs, settings, store
from .session import Session
from .vocabulary import PRIORITIES

LIMIT = 20


def assignee_kind(task: dict) -> str:
    """Return `unassigned`, `human`, or `agent` (an agent or a lane) for the task's assignee."""
    held = task.get("assignee")
    if held is None:
        return "unassigned"
    return "human" if held["type"] == "human" else "agent"


def matcher(args: dict) -> text_matcher.Matcher | None:
    """Return the matcher for `--search` and the rg switches, or None without a pattern."""
    if not args.get("search"):
        return None
    return text_matcher.Matcher(text_matcher.Options(
        tuple(args["search"]), bool(args.get("fixed_strings")), _case(args),
        bool(args.get("word_regexp")), bool(args.get("line_regexp")), bool(args.get("invert_match")),
        bool(args.get("multiline"))))


def _case(args: dict) -> str:
    if args.get("ignore_case"):
        return "ignore"
    return "sensitive" if args.get("case_sensitive") else "smart"


def in_scope(task: dict, ancestors: tuple, args: dict) -> bool:
    """Return whether the status filter admits the task: its own status, or open and under no closed parent."""
    if "status" in args:
        return task["status"] == args["status"]
    return models.is_open(task) and not any(parent["status"] in models.TASK.final for parent in ancestors)


def matches(task: dict, ancestors: tuple, args: dict, specs: list, found: text_matcher.Matcher | None) -> bool:
    """Return whether the task satisfies every filter given."""
    checks = [
        args.get("kind", "all") in ("all", assignee_kind(task)),
        "priority" not in args or task.get("priority", "medium") == args["priority"],
        all(tag in task.get("tags", []) for tag in args.get("tag", [])),
        all(repo in task.get("repos", []) for repo in args.get("repo", [])),
        not specs or refs.task_matches(task, ancestors, specs, bool(args.get("any"))),
    ]
    if found is not None:
        ids = (ref["id"] for ref, _ in refs.effective(task, ancestors))
        checks.append(found.accepts("\n".join([task["title"], task.get("description", ""), *ids])))
    return all(checks)


def is_ready(task: dict, statuses: dict[str, str]) -> bool:
    """Return whether the task is pending and every task in its `depends_on` is done (spec: Listing and Showing)."""
    return task["status"] == "pending" and all(statuses.get(dep) == "done" for dep in task.get("depends_on", []))


def sort_key(task: dict) -> tuple:
    """Order by priority from critical to low, then oldest created first (none last), then id."""
    created = task.get("created")
    return PRIORITIES.index(task.get("priority", "medium")), created is None, created or "", task["id"]


def item(task: dict, ancestors: tuple) -> dict:
    """Return the list row of a task."""
    row = {"id": task["id"], "title": task["title"], "status": task["status"],
           "priority": task.get("priority", "medium")}
    held = task.get("assignee")
    if held:
        row["assignee"] = f"{held['name']}@{held['fleet']}" if "fleet" in held else held["name"]
    if task.get("depends_on"):
        row["depends_on"] = task["depends_on"]
    if "blocked_reason" in task:
        row["blocked_reason"] = task["blocked_reason"]
    if ancestors:
        row["parent"] = ancestors[-1]["id"]
    return row


def list_tasks(session: Session, args: dict) -> dict:
    """Print the tasks that match the filters, capped at 20 unless `--all` (R-TODOS-058 to R-TODOS-069)."""
    body = store.view(session)
    config = settings.load(body, session) if args.get("ref") else None
    specs = [refs.parse_spec(text, config, session) for text in args.get("ref", [])]
    found = matcher(args)
    statuses = {task["id"]: task["status"] for task, _ in models.walk(body["todos"])}
    chosen = [(task, ancestors) for task, ancestors in models.walk(body["todos"])
              if in_scope(task, ancestors, args) and matches(task, ancestors, args, specs, found)
              and (not args.get("ready") or is_ready(task, statuses))]
    chosen.sort(key=lambda pair: sort_key(pair[0]))
    rows = [item(task, ancestors) for task, ancestors in chosen]
    shown = records.capped(rows, len(rows) if args.get("all") else LIMIT,
                           ["todos.py", "list", "--file", str(session.path), "--all"])
    filters = {key: args[key] for key in ("kind", "status", "priority", "tag", "repo", "ref", "search") if key in args}
    if args.get("ready"):
        filters["ready"] = True
    text = f"{len(rows)} tasks listed" if rows else "no tasks match"
    return session.attach({"filters": filters, **shown, "summary": {"count": len(rows), "text": text}})


def ref_view(ref: dict, holder: str | None, config: settings.Settings) -> dict:
    """Return a ref with its computed link and, when inherited, the task that holds it."""
    view = dict(ref)
    link = config.link(ref)
    if link:
        view["link"] = link
    if holder:
        view["inherited_from"] = holder
    return view


def render(task: dict, ancestors: tuple, config: settings.Settings, inherit: bool) -> dict:
    """Return the task's stored fields, its refs with links, its derived completion time, and its subtasks."""
    view = {key: value for key, value in task.items() if key not in ("refs", "subtasks")}
    own = refs.effective(task, ancestors if inherit else ())
    if own:
        view["refs"] = [ref_view(ref, holder, config) for ref, holder in own]
    done = models.completed_at(task)
    if task["status"] == "done" and done:
        view["completed_at"] = done
    if task.get("subtasks"):
        view["subtasks"] = [render(sub, (*ancestors, task), config, False) for sub in task["subtasks"]]
    return view


def show(session: Session, args: dict) -> dict:
    """Print one task with its refs, derived fields, and subtasks (R-TODOS-070, R-TODOS-104)."""
    body = store.view(session)
    config = settings.load(body, session)
    found = models.find(body["todos"], args["task_id"])
    return session.attach({"task": render(found.task, found.ancestors, config, True)})


def _counts(body: dict) -> list[dict]:
    counts: dict[str, Counter] = {}
    for task, ancestors in models.walk(body["todos"]):
        for ref, _ in refs.effective(task, ancestors):
            counts.setdefault(refs.short(ref), Counter())["open" if models.is_open(task) else task["status"]] += 1
    return [{"ref": name, "open": counts[name]["open"], "done": counts[name]["done"]} for name in sorted(counts)]


def _rollup(body: dict, spec: refs.Spec) -> list[dict]:
    rows = []
    for task, ancestors in models.walk(body["todos"]):
        hits = [holder for ref, holder in refs.effective(task, ancestors) if spec.matches(ref)]
        if hits:
            rows.append({"id": task["id"], "status": task["status"], "title": task["title"],
                         **({"from": hits[0]} if hits[0] else {})})
    return rows


def refs_command(session: Session, args: dict) -> dict:
    """Print every ref in use with counts, or, given a spec, the tasks that carry a matching ref (R-TODOS-108/109)."""
    body = store.view(session)
    rerun = ["todos.py", "refs", "--file", str(session.path), "--all"]
    if "spec" not in args:
        rows = _counts(body)
        shown = records.capped(rows, len(rows) if args.get("all") else LIMIT, rerun)
        text = f"{len(rows)} refs in use" if rows else "no refs in use"
        return session.attach({"refs": shown.pop("items"), **shown, "summary": {"count": len(rows), "text": text}})
    config = settings.load(body, session)
    spec = refs.parse_spec(args["spec"], config, session)
    rows = _rollup(body, spec)
    done = sum(row["status"] == "done" for row in rows)
    shown = records.capped(rows, len(rows) if args.get("all") else LIMIT, rerun)
    name = refs.spec_text(spec)
    document = {"ref": name, "tasks": len(rows), "done": done, "open": sum(row["status"] in models.OPEN_STATUSES
                                                                           for row in rows), **shown,
                "summary": {"count": len(rows), "text": f"{name} has {len(rows)} tasks, {done} done"}}
    if spec.ref_id is not None and not spec.prefix:
        exact = {"type": spec.kind, "id": spec.ref_id, **({"tracker": spec.tracker} if spec.tracker else {})}
        link = config.link(exact)
        if link:
            document["link"] = link
    return session.attach(document)
