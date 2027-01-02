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
  /** True from the start of a session until its first kickoff. */
  let starting = true;
  /** A kickoff that requests show to the agent, until the end of a turn saves it. */
  let held: { customType: string; content: string; display: boolean } | undefined;

  /** True when the current branch holds a compaction with no kickoff after it, or no kickoff at all. */
  const isDue = (ctx: ExtensionContext): boolean => {
    const branch = ctx.sessionManager.getBranch();
    const last = branch.findLastIndex((entry) => entry.type === "custom_message" && entry.customType === MESSAGE);
    return last <= branch.findLastIndex((entry) => entry.type === "compaction");
  };

  /** A session that is not saved belongs to a helper that an agent started, and the kickoff is for the agent. */
  const applies = (ctx: ExtensionContext): boolean => ctx.sessionManager.getSessionFile() !== undefined && inAgentFolder(ctx.cwd);

  const kickoff = async (ctx: ExtensionContext, why: string) => {
    const script = kickoffIn(userSkillsRoot());
    const { code, stdout, stderr, killed } = await pi.exec("python3", [script], { cwd: ctx.cwd, timeout: TIME_LIMIT_MS, signal: ctx.signal });
    // Kickoff exits 1 when one section failed, and still prints the others.
    const works = !killed && (code === 0 || code === 1) && stdout.trim() !== "";
    const output = (works ? [stdout, stderr] : [stderr, stdout]).map((text) => text.trim()).filter(Boolean).join("\n\n");
    const shown =
      output.length > MAX_CHARACTERS ? `${output.slice(0, MAX_CHARACTERS)}\n[Cut off here. Run ${script} to see the rest.]` : output;
    if (!works && !ctx.signal?.aborted) ctx.ui.notify(`The fleet kickoff failed${killed ? " or took too long" : ` with exit code ${code}`}.`, "warning");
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

  pi.on("session_start", (event) => {
    starting = event.reason !== "reload";
  });

  pi.on("before_agent_start", async (_event, ctx) => {
    // One that a failed request left may be old by now, or belong to another branch.
    held = undefined;
    if (!applies(ctx) || (!starting && !isDue(ctx))) return;
    const message = await kickoff(ctx, starting ? "at the start of this session" : "after a compaction or a change of branch");
    starting = false;
    return { message };
  });

  // Pi can compact right before a request. A queued message would come late or start a turn of its own,
  // so the kickoff goes into the request itself.
  pi.on("context", async (event, ctx) => {
    if (!applies(ctx) || !isDue(ctx)) return;
    held ??= await kickoff(ctx, "after a compaction");
    if (ctx.signal?.aborted) held = undefined;
    return held && { messages: [...event.messages, { role: "custom" as const, ...held, timestamp: Date.now() }] };
  });

  pi.on("turn_end", async (event, ctx) => {
    if (event.outcome !== "completed" || !applies(ctx)) return;
    const shown = held;
    held = undefined;
    const compacts = event.entries.some((entry) => entry.type === "compaction");
    if (shown) {
      // A second compaction removes the step in which the agent saw it.
      const message = compacts ? shown : { ...shown, content: `You have already seen this output, in your last step.\n\n${shown.content}` };
      return { entries: [...event.entries, { type: "custom_message" as const, ...message }] };
    }
    // An extension compacts in the middle of a run by proposing it here.
    if (!compacts) return;
    const message = await kickoff(ctx, "after a compaction");
    return ctx.signal?.aborted ? undefined : { entries: [...event.entries, { type: "custom_message" as const, ...message }] };
  });
}
