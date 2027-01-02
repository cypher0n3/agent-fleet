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

/**
 * True inside `agents/<name>/` or `agents/+<lane>/<name>/` of a fleet, whose `agents/` holds `_data/`.
 * Folders that start with `_` or `.` hold data or tools, at any depth, and a lane holds no lanes.
 */
export function inAgentFolder(cwd: string): boolean {
  for (let folder = cwd; dirname(folder) !== folder; folder = dirname(folder)) {
    const agents = join(folder, "agents");
    if (!isFolder(join(agents, "_data"))) continue;
    if (!cwd.startsWith(`${agents}/`)) return false;
    const names = cwd.slice(agents.length + 1).split("/");
    const agent = names[0]?.startsWith("+") ? names[1] : names[0];
    return agent !== undefined && !agent.startsWith("+") && !names.some((name) => /^[_.]/.test(name));
  }
  return false;
}

interface Kickoff {
  customType: string;
  content: string;
  display: boolean;
}

/**
 * - `starting`: this session has had no kickoff yet, so the next prompt brings one.
 * - `settled`: the current branch tells whether one is due.
 * - a kickoff: requests show this one to the agent, and it is not saved yet.
 */
type State = "starting" | "settled" | Kickoff;

/** A new session starts, a request shows a kickoff, and everything else settles: a prompt, a reload, and the end of a turn. */
type Change = "session" | "prompt" | "reload" | "turn" | Kickoff;
const next = (change: Change): State => (typeof change === "object" ? change : change === "session" ? "starting" : "settled");

export default function fleetPlugin(pi: ExtensionAPI, timeLimitMs = TIME_LIMIT_MS): void {
  let state: State = next("session");

  /** True when the current branch holds a compaction with no kickoff after it, or no kickoff at all. */
  const isDue = (ctx: ExtensionContext): boolean => {
    const branch = ctx.sessionManager.getBranch();
    const last = branch.findLastIndex((entry) => entry.type === "custom_message" && entry.customType === MESSAGE);
    return last <= branch.findLastIndex((entry) => entry.type === "compaction");
  };

  /** A session that is not saved belongs to a helper that an agent started, and the kickoff is for the agent. */
  const applies = (ctx: ExtensionContext): boolean => ctx.sessionManager.getSessionFile() !== undefined && inAgentFolder(ctx.cwd);

  const kickoff = async (ctx: ExtensionContext, why: string): Promise<Kickoff> => {
    const script = kickoffIn(userSkillsRoot());
    const { code, stdout, stderr, killed } = await pi.exec("python3", [script], { cwd: ctx.cwd, timeout: timeLimitMs, signal: ctx.signal });
    const canceled = killed && ctx.signal?.aborted;
    // Kickoff exits 1 when one section failed, and still prints the others.
    const works = !killed && (code === 0 || code === 1) && stdout.trim() !== "";
    const output = (works ? [stdout, stderr] : [stderr, stdout]).map((text) => text.trim()).filter(Boolean).join("\n\n");
    const shown =
      output.length > MAX_CHARACTERS ? `${output.slice(0, MAX_CHARACTERS)}\n[Cut off here. Run ${script} to see the rest.]` : output;
    const limit = `stopped with SIGTERM at the limit of ${timeLimitMs / 1_000} s`;
    const ending = canceled ? "stopped with SIGTERM when the user canceled" : killed ? limit : `exit code ${code}`;
    if (!works && !canceled) ctx.ui.notify(`The fleet kickoff failed: ${ending}.`, "warning");
    const heading = works
      ? `FLEET KICKOFF, run automatically ${why}. Do not run it again now. Read the instruction files that it lists, then go on.`
      : `FLEET KICKOFF FAILED ${why} (${ending}). Run it yourself, and tell your user when it fails again: python3 ${script}`;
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
    state = next(event.reason === "reload" ? "reload" : "session");
  });

  pi.on("before_agent_start", async (_event, ctx) => {
    if (!applies(ctx)) return;
    const starts = state === "starting";
    // A kickoff that a failed request left may be old by now, or belong to another branch.
    state = next("prompt");
    if (!starts && !isDue(ctx)) return;
    return { message: await kickoff(ctx, starts ? "at the start of this session" : "after a compaction or a change of branch") };
  });

  // Pi can compact right before a request. A queued message would come late or start a turn of its own,
  // so the kickoff goes into the request itself.
  pi.on("context", async (event, ctx) => {
    if (!applies(ctx) || !isDue(ctx)) return;
    const shown = typeof state === "object" ? state : await kickoff(ctx, "after a compaction");
    if (ctx.signal?.aborted) return;
    state = next(shown);
    return { messages: [...event.messages, { role: "custom" as const, ...shown, timestamp: Date.now() }] };
  });

  pi.on("turn_end", async (event, ctx) => {
    if (event.outcome !== "completed" || !applies(ctx)) return;
    const shown = state;
    state = next("turn");
    // An extension compacts in the middle of a run by proposing it here. What a request showed came before that.
    if (event.entries.some((entry) => entry.type === "compaction"))
      return { entries: [...event.entries, { type: "custom_message" as const, ...(await kickoff(ctx, "after a compaction")) }] };
    if (typeof shown !== "object") return;
    const content = `You have already seen this output, in your last step.\n\n${shown.content}`;
    return { entries: [...event.entries, { type: "custom_message" as const, ...shown, content }] };
  });
}
