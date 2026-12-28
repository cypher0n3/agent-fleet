"""The `daemon` area of the setup check: the fleet monitor unit, the boot order, and the budget watch timer.

Satisfies R-SETUP-002 (the fleet monitor daemon and its units), R-SETUP-011 (an ordering cycle among the user units
is a failure, and the check is not applicable without systemd), R-SETUP-012 (`setup.fleet_monitor: declined` is
respected), and R-FLEET-193 (a policy that declares budget pools with no active budget watch timer is reported).
Every query is read-only: the check never installs, enables, or starts a unit (owner decision 3 of the spec).
"""

from __future__ import annotations

import os

from . import roles, setup_policy
from .setup_context import Context
from .setup_probe import QUERY_LIMIT
from .setup_report import item, step

GUIDE = "fleet-monitor-setup.md"


def _ask(ctx: Context, argv: list[str]):
    return ctx.host.runner(argv, QUERY_LIMIT, ctx.environ)


def _systemd(ctx: Context) -> bool:
    return ctx.host.system() == "Linux" and ctx.host.finder("systemctl", ctx.environ) is not None


def _launchd(ctx: Context) -> bool:
    return ctx.host.system() == "Darwin" and ctx.host.finder("launchctl", ctx.environ) is not None


def _unit_state(ctx: Context) -> tuple[bool, bool] | None:
    """Return whether the fleet monitor is (enabled or loaded, running), or None where it cannot be asked."""
    if _systemd(ctx):
        unit = f"fleet-monitor@{ctx.fleet}.service"
        return (_ask(ctx, ["systemctl", "--user", "is-enabled", unit]).ok,
                _ask(ctx, ["systemctl", "--user", "is-active", unit]).ok)
    if _launchd(ctx):
        printed = _ask(ctx, ["launchctl", "print", f"gui/{os.getuid()}/fleet-monitor.{ctx.fleet}"])
        return printed.ok, printed.ok and "state = running" in printed.output
    return None


def monitor_item(ctx: Context) -> dict:
    """Return the `fleet-monitor` item."""
    if ctx.config.value("setup.fleet_monitor") == "declined":
        return item("daemon", "fleet-monitor", "present", "declined (setup.fleet_monitor: declined)")
    state = _unit_state(ctx) if ctx.fleet else None
    if state is None:
        reason = "no fleet name" if not ctx.fleet else "this system has no supported unit query"
        return item("daemon", "fleet-monitor", "info", f"the fleet monitor unit was not looked up: {reason}")
    if all(state):
        return item("daemon", "fleet-monitor", "present", "the fleet monitor unit is installed, enabled, and running")
    detail = f"the fleet monitor unit is not installed, enabled, and running (enabled: {state[0]}, running: {state[1]})"
    if roles.standalone_captain(ctx.config) is not None:
        return item("daemon", "fleet-monitor", "info", f"{detail}; a standalone captain does not need it")
    return item("daemon", "fleet-monitor", "missing", detail, step(
        f"The fleet monitor wakes the captain; install the template fleet-monitor@.service as {GUIDE} says. "
        "No tool installs or enables it.", "Do you want the fleet monitor?",
        ["Yes, show me the commands", "No, record that I declined it (setup.fleet_monitor: declined)"]))


def boot_order_item(ctx: Context) -> dict:
    """Return the `boot-order` item: `wrong` when the user units form an ordering cycle."""
    if ctx.config.value("setup.fleet_monitor") == "declined" or not ctx.fleet:
        return item("daemon", "boot-order", "info", "not looked up: no fleet monitor to order")
    if ctx.host.system() != "Linux" or ctx.host.finder("systemd-analyze", ctx.environ) is None:
        return item("daemon", "boot-order", "info", "not applicable: systemd-analyze is not available here")
    unit = f"fleet-monitor@{ctx.fleet}.service"
    printed = _ask(ctx, ["systemd-analyze", "--user", "verify", "default.target", unit])
    cycle = [line.strip() for line in printed.output.splitlines() if "cycle" in line.lower()
             or "dependency on" in line.lower() or "deleted to break" in line.lower()]
    if cycle:
        return item("daemon", "boot-order", "wrong", f"{unit} is in an ordering cycle among user units: "
                    + "; ".join(cycle) + ". Remove the ordering line that closes it: a Before= on the monitor unit, "
                    "or an After= on herdr.service that names the monitor unit.", step(
                        "The monitor unit must stay ordered only After=herdr.service. The check edits no unit.",
                        "May I run `systemctl --user edit` on the unit that holds the line, and then "
                        "`systemctl --user daemon-reload`?", ["Yes, run them", "No, I will do it myself"]))
    return item("daemon", "boot-order", "present", "no ordering cycle among the user units")


def budget_watch_item(ctx: Context) -> list[dict]:
    """Return the `budget-watch` item when the fleet's policy declares budget pools (R-FLEET-193)."""
    body, _unread = setup_policy.read(ctx)
    if body is None or not setup_policy.declares_pools(body):
        return []
    timer = f"quartermaster-budget-watch@{ctx.fleet}.timer"
    if _systemd(ctx):
        active = _ask(ctx, ["systemctl", "--user", "is-active", timer]).ok
    elif _launchd(ctx):
        label = f"quartermaster-budget-watch.{ctx.fleet}"
        active = any(line.split()[-1:] == [label] for line in _ask(ctx, ["launchctl", "list"]).output.splitlines())
    else:
        return [item("daemon", "budget-watch", "info", "no supported timer query here; the budget watch timer was "
                     "not looked up")]
    if active:
        return [item("daemon", "budget-watch", "present", f"the budget watch timer {timer} is active")]
    detail = f"the policy declares budget pools and no budget watch timer is active for the fleet {ctx.fleet}"
    return [item("daemon", "budget-watch", "missing", detail, step(
        "A declared pool with no watch looks guarded and is not. Install the template "
        f"quartermaster-budget-watch@.timer (or fleet-budget-watch.plist.template) as {GUIDE} says; no tool "
        "enables it.", "Do you want the budget watch timer?", ["Yes, show me the commands", "No, not now"]))]


def check(ctx: Context) -> list[dict]:
    """Return the items of the `daemon` area."""
    return [monitor_item(ctx), boot_order_item(ctx), *budget_watch_item(ctx)]
