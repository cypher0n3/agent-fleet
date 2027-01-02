/** Runs the fleet kickoff at the start of a session and after every compaction. */
import { statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { installSkills, kickoffIn, userSkillsRoot } from "./skills.ts";

const PACKAGE_ROOT = fileURLToPath(new URL("../..", import.meta.url));
const MESSAGE = "fleet-kickoff";
const TIME_LIMIT_MS = 120_000;
const MAX_CHARACTERS = 40_000;

const isFolder = (path: string): boolean => statSync(path, { throwIfNoEntry: false })?.isDirectory() ?? false;

/** True inside `agents/<name>/` or `agents/+<lane>/<name>/` of a fleet, whose `agents/` holds `_data/`. */
export function inAgentFolder(cwd: string): boolean {
  for (let folder = cwd; dirname(folder) !== folder; folder = dirname(folder)) {
    if (!isFolder(join(folder, "agents", "_data"))) continue;
    const [name, second] = cwd.slice(join(folder, "agents").length + 1).split("/");
    const agent = name?.startsWith("+") ? second : name;
    return cwd.startsWith(`${join(folder, "agents")}/`) && !!agent && !/^[_.]/.test(agent);
  }
  return false;
}

export default function fleetPlugin(pi: ExtensionAPI): void {
  /** Compactions that a kickoff has followed, or `undefined` before the first kickoff of the session. */
  let known: Set<string> | undefined;
  /** True when the last kickoff followed a compaction that pi had not saved yet, so that its id was not known. */
  let early = false;

  /** True when the branch holds a compaction that no kickoff has followed. */
  const compacted = (ctx: ExtensionContext): boolean => {
    const ids = ctx.sessionManager.getBranch().flatMap((entry) => (entry.type === "compaction" ? [entry.id] : []));
    const fresh = ids.filter((id) => !known?.has(id));
    known = new Set(ids);
    const count = fresh.length - (early ? 1 : 0);
    early = false;
    return count > 0;
  };

  const kickoff = async (ctx: ExtensionContext, why: string) => {
    const script = kickoffIn(userSkillsRoot());
    const { code, stdout, stderr, killed } = await pi.exec("python3", [script], { cwd: ctx.cwd, timeout: TIME_LIMIT_MS, signal: ctx.signal });
    // Kickoff exits 1 when one section failed, and still prints the others.
    const works = !killed && (code === 0 || code === 1) && stdout.trim() !== "";
    const output = (works ? [stdout, stderr] : [stderr, stdout]).map((text) => text.trim()).filter(Boolean).join("\n\n");
    const shown =
      output.length > MAX_CHARACTERS ? `${output.slice(0, MAX_CHARACTERS)}\n[Cut off here. Run ${script} to see the rest.]` : output;
    if (!works) ctx.ui.notify(`The fleet kickoff failed${killed ? " or took too long" : ` with exit code ${code}`}.`, "warning");
    const heading = works
      ? `FLEET KICKOFF, run automatically ${why}. Do not run it again now. Read the instruction files that it lists, then go on.`
      : `FLEET KICKOFF FAILED ${why} (exit code ${code}). Run it yourself, and tell your user when it fails again: python3 ${script}`;
    return { customType: MESSAGE, content: `${heading}\n\n${shown}`, display: true };
  };

  pi.on("resources_discover", (_event, ctx) => {
    try {
      const { linked, problem } = installSkills(PACKAGE_ROOT);
      if (problem) ctx.ui.notify(problem, "warning");
      if (linked.length > 0) ctx.ui.notify(`The agent fleet skills were missing, so they were linked into ${userSkillsRoot()}.`, "info");
      // Pi has already searched that folder, so name the new ones.
      return { skillPaths: linked };
    } catch (error) {
      ctx.ui.notify(`The agent fleet skills could not be linked: ${String(error)}`, "warning");
      return {};
    }
  });

  pi.on("session_start", () => {
    known = undefined;
    early = false;
  });

  pi.on("before_agent_start", async (_event, ctx) => {
    if (!inAgentFolder(ctx.cwd)) return;
    const first = known === undefined;
    if (!compacted(ctx) && !first) return;
    return { message: await kickoff(ctx, first ? "at the start of this session" : "after a compaction") };
  });

  // A compaction in the middle of a run has no later start to wait for.
  pi.on("turn_end", async (event, ctx) => {
    if (event.outcome !== "completed" || !inAgentFolder(ctx.cwd)) return;
    const saved = compacted(ctx);
    const proposed = event.entries.some((entry) => entry.type === "compaction");
    if (!saved && !proposed) return;
    const message = await kickoff(ctx, "after a compaction");
    early = proposed;
    return { entries: [...event.entries, { type: "custom_message" as const, ...message }] };
  });
}
