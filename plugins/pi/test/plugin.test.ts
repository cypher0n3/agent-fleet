import assert from "node:assert/strict";
import fs, { existsSync, lstatSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, readlinkSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, relative } from "node:path";
import { afterEach, beforeEach, test, type TestContext } from "node:test";
import { type AssistantMessage, fauxAssistantMessage, fauxProvider, fauxToolCall } from "@earendil-works/pi-ai";
import {
  createAgentSession,
  DefaultResourceLoader,
  type ExtensionAPI,
  type ExtensionUIContext,
  ModelRuntime,
  SessionManager,
  SettingsManager,
} from "@earendil-works/pi-coding-agent";
import fleetPlugin, { inAgentFolder } from "../index.ts";
import { installSkills, SKILLS } from "../skills.ts";

const HOME = process.env.HOME;
let root: string;
const at = (...parts: string[]) => join(root, ...parts);
const write = (path: string, text: string) => {
  mkdirSync(dirname(at(path)), { recursive: true });
  writeFileSync(at(path), text);
};
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "fleet-plugin-"));
  process.env.HOME = at("home");
  process.env.PI_CODING_AGENT_DIR = at("pi");
  for (const folder of ["home", "pi", "work/agents/_data", "work/agents/builder", "work/src"]) mkdirSync(at(folder), { recursive: true });
});
afterEach(() => {
  process.env.HOME = HOME;
  rmSync(root, { recursive: true, force: true });
});

const KICKOFF = "home/.agents/skills/agent-fleet/scripts/kickoff.py";
/** A stand-in for the real tool, which needs a fleet. It counts its runs and says where it ran. */
const counting = (exit = 0) => `import os, sys
with open(${JSON.stringify("RUNS")}, "a") as runs: runs.write("x")
print("run", os.path.getsize("RUNS"), "in", os.path.basename(os.getcwd()))
sys.exit(${exit})`;

interface Options {
  before?: ((pi: ExtensionAPI) => void)[];
  after?: ((pi: ExtensionAPI) => void)[];
  /** Pi's own compaction, with a window that fills after a few turns. */
  piCompacts?: boolean;
  unsaved?: boolean;
  timeLimitMs?: number;
}

async function start(cwd: string, replies: AssistantMessage[], { before = [], after = [], piCompacts = false, unsaved = false, timeLimitMs }: Options = {}) {
  /** For each request, whether it was pi's summary, and how many kickoffs the model saw. */
  const seen: (number | "summary")[] = [];
  const faux = fauxProvider({ models: [{ id: "stand-in", contextWindow: piCompacts ? 20_000 : 100_000, maxTokens: 1_000 }] });
  const record = (reply: AssistantMessage) => (context: unknown) => {
    const text = JSON.stringify(context);
    const isSummary = /context summarization assistant/i.test(text);
    seen.push(isSummary ? "summary" : text.split("FLEET KICKOFF").length - 1);
    // Pi ignores the size that a reply older than the latest compaction reports.
    return { ...reply, timestamp: Date.now() };
  };
  faux.appendResponses(replies.map(record));
  const modelRuntime = await ModelRuntime.create({ authPath: at("pi/auth.json"), modelsPath: null, modelsStorePath: at("pi/store.json") });
  const settingsManager = SettingsManager.inMemory({ compaction: { enabled: piCompacts, reserveTokens: 4_000, keepRecentTokens: 1_000 }, retry: { enabled: false } });
  const provider = (pi: ExtensionAPI) => pi.registerProvider(faux.provider);
  const resourceLoader = new DefaultResourceLoader({
    cwd,
    agentDir: at("pi"),
    settingsManager,
    extensionFactories: [provider, ...before, (pi) => fleetPlugin(pi, timeLimitMs), ...after],
  });
  await resourceLoader.reload();
  const { session } = await createAgentSession({
    cwd,
    agentDir: at("pi"),
    modelRuntime,
    model: faux.getModel(),
    resourceLoader,
    settingsManager,
    sessionManager: unsaved ? SessionManager.inMemory(cwd) : SessionManager.create(cwd, at("sessions")),
  });
  const errors: string[] = [];
  const notices: string[] = [];
  const uiContext = { notify: (text: string) => void notices.push(text), setStatus: () => undefined } as unknown as ExtensionUIContext;
  await session.bindExtensions({ uiContext, onError: ({ event, error }) => errors.push(`${event}: ${error}`) });
  const kickoffs = () =>
    session.sessionManager.getBranch().flatMap((entry) => (entry.type === "custom_message" ? [String(entry.content)] : []));
  return { session, errors, notices, kickoffs, seen };
}

const say = (text: string) => fauxAssistantMessage(text);
const callTool = () => fauxAssistantMessage([fauxToolCall("bash", { command: "true" })], { stopReason: "toolUse" });

test("kickoff runs once at the start of a session in an agent folder", async () => {
  write(KICKOFF, counting());
  const { session, errors, kickoffs } = await start(at("work/agents/builder"), [say("one"), say("two")]);
  await session.prompt("go");
  await session.prompt("go on");
  assert.equal(kickoffs().length, 1);
  assert.match(kickoffs()[0] ?? "", /^FLEET KICKOFF, run automatically at the start of this session[\s\S]*run 1 in builder/);
  assert.deepEqual(errors, []);
  session.dispose();
});

/** Compacts once, at the end of the second turn, as a compaction extension does. */
const compactor = (pi: ExtensionAPI) => {
  let turns = 0;
  pi.on("turn_end", (event) => {
    if (++turns !== 2) return undefined;
    const compaction = { type: "compaction" as const, summary: "SUMMARY", firstKeptEntryId: null, details: {} };
    return { entries: [...event.entries, compaction] };
  });
};

test("kickoff runs once more after a compaction in the middle of a run, whichever extension was loaded first", async () => {
  for (const options of [{ before: [compactor] }, { after: [compactor] }]) {
    rmSync(at("work/agents/builder/RUNS"), { force: true });
    write(KICKOFF, counting());
    const { session, errors, kickoffs } = await start(
      at("work/agents/builder"),
      [callTool(), callTool(), callTool(), callTool(), say("done"), say("more")],
      options,
    );
    await session.prompt("go");
    await session.prompt("again");
    assert.equal(session.sessionManager.getBranch().filter((entry) => entry.type === "compaction").length, 1);
    assert.equal(kickoffs().length, 2, kickoffs().join("\n---\n"));
    assert.match(kickoffs()[1] ?? "", /after a compaction[\s\S]*run 2/);
    assert.deepEqual(errors, []);
    session.dispose();
  }
});

test("kickoff runs again after a compaction between two runs", async () => {
  write(KICKOFF, counting());
  const own = (pi: ExtensionAPI) => {
    pi.on("session_before_compact", (event) => ({
      compaction: { summary: "SUMMARY", firstKeptEntryId: event.preparation.firstKeptEntryId, tokensBefore: event.preparation.tokensBefore },
    }));
  };
  const long = say("x".repeat(200_000));
  const { session, kickoffs } = await start(at("work/agents/builder"), [long, say("two"), say("three")], { before: [own] });
  await session.prompt("go");
  await session.prompt("go on");
  await session.compact();
  assert.equal(kickoffs().length, 1);
  await session.prompt("and now");
  assert.equal(kickoffs().length, 2);
  session.dispose();
});

const long = () => fauxAssistantMessage([fauxToolCall("bash", { command: "head -c 24000 /dev/zero | tr '\\0' x" })], { stopReason: "toolUse" });

test("after pi's own compaction in the middle of a run, the next request already holds the kickoff", async () => {
  write(KICKOFF, counting());
  const { session, errors, seen } = await start(at("work/agents/builder"), [long(), long(), long(), say("SUMMARY OR REPLY"), callTool(), say("done"), say("x")], {
    piCompacts: true,
  });
  await session.prompt("go");
  const summary = seen.indexOf("summary");
  assert.ok(summary > 0, JSON.stringify(seen));
  // One compaction can take two summary requests.
  assert.equal(seen.slice(summary).find((entry) => entry !== "summary"), 1, JSON.stringify(seen));
  assert.deepEqual(errors, []);
  session.dispose();
});

test("a compaction after the final answer starts no turn, and the next prompt brings the kickoff", async () => {
  write(KICKOFF, counting());
  const { session, errors, seen } = await start(at("work/agents/builder"), [say("one"), say("x".repeat(72_000)), ...Array.from({ length: 5 }, () => say("short"))], {
    piCompacts: true,
  });
  await session.prompt("go");
  await session.prompt("finish");
  const compactions = () => session.sessionManager.getBranch().filter((entry) => entry.type === "compaction").length;
  assert.equal(compactions(), 1, JSON.stringify(seen));
  assert.equal(seen.at(-1), "summary", JSON.stringify(seen));
  await session.prompt("next");
  assert.equal(seen.at(-1), 1, JSON.stringify(seen));
  assert.equal(readFileSync(at("work/agents/builder/RUNS"), "utf8"), "xx");
  assert.deepEqual(errors, []);
  session.dispose();
});

/** Replaces pi's summary request, so that the replies stay in step. */
const ownSummary = (pi: ExtensionAPI) => {
  pi.on("session_before_compact", ({ preparation: { firstKeptEntryId, tokensBefore } }) => ({
    compaction: { summary: "SUMMARY", firstKeptEntryId, tokensBefore },
  }));
};
const shorts = () => Array.from({ length: 6 }, () => say("short"));
const overflow = () => fauxAssistantMessage("", { stopReason: "error", errorMessage: "prompt is too long: 213462 tokens > 200000 maximum" });
const runs = () => readFileSync(at("work/agents/builder/RUNS"), "utf8").length;

test("a message that the user types before pi's compaction neither delays nor doubles the kickoff", async () => {
  write(KICKOFF, counting());
  let calls = 0;
  const steer = (pi: ExtensionAPI) => {
    pi.on("tool_call", () => {
      if (++calls === 3) pi.sendUserMessage("CHANGE COURSE", { deliverAs: "steer" });
    });
  };
  const replies = [long(), long(), long(), callTool(), callTool(), ...shorts()];
  const { session, seen } = await start(at("work/agents/builder"), replies, { before: [steer, ownSummary], piCompacts: true });
  await session.prompt("go");
  assert.equal(session.sessionManager.getBranch().filter((entry) => entry.type === "compaction").length, 1);
  assert.deepEqual(seen, seen.map(() => 1));
  assert.equal(runs(), 2);
  session.dispose();
});

test("a follow-up after the final answer gets the kickoff in its own request", async () => {
  write(KICKOFF, counting());
  let ends = 0;
  const followUp = (pi: ExtensionAPI) => {
    pi.on("agent_end", () => {
      if (++ends === 2) pi.sendUserMessage("FOLLOW UP", { deliverAs: "followUp" });
    });
  };
  const replies = [say("one"), say("x".repeat(72_000)), ...shorts()];
  const { session, seen } = await start(at("work/agents/builder"), replies, { before: [followUp, ownSummary], piCompacts: true });
  await session.prompt("go");
  await session.prompt("finish");
  assert.deepEqual(seen, [1, 1, 1]);
  assert.equal(runs(), 2);
  session.dispose();
});

test("an overflow that pi recovers from, and an abort right after its compaction, give one kickoff each", async () => {
  for (const aborts of [false, true]) {
    rmSync(at("work/agents/builder/RUNS"), { force: true });
    write(KICKOFF, counting());
    const abort = (pi: ExtensionAPI) => {
      pi.on("session_compact", (_event, ctx) => {
        if (aborts) ctx.abort();
      });
    };
    const replies = [say("x".repeat(20_000)), say("two"), overflow(), ...shorts()];
    const { session, seen } = await start(at("work/agents/builder"), replies, { before: [ownSummary], after: [abort], piCompacts: true });
    for (const text of ["go", "on", "overflow", "again"]) await session.prompt(text);
    assert.deepEqual(seen, seen.map(() => 1));
    assert.equal(runs(), 2);
    session.dispose();
  }
});

test("a kickoff that a failed request held is not saved on another branch", async () => {
  write(KICKOFF, counting());
  const failed = fauxAssistantMessage("", { stopReason: "error", errorMessage: "the connection was lost" });
  const replies = [say("one"), long(), long(), long(), failed, ...shorts()];
  const { session, seen } = await start(at("work/agents/builder"), replies, { before: [ownSummary], piCompacts: true });
  await session.prompt("first");
  await session.prompt("second");
  const branch = session.sessionManager.getBranch();
  assert.equal(branch.filter((entry) => entry.type === "compaction").length, 1);
  const second = branch.filter((entry) => entry.type === "message" && entry.message.role === "user")[1];
  await session.navigateTree(second?.id ?? "");
  await session.prompt("second, again");
  await session.prompt("third");
  assert.deepEqual(seen, seen.map(() => 1));
  session.dispose();
});

test("a second compaction in the turn that held a kickoff brings a fresh one", async () => {
  write(KICKOFF, counting());
  const compactAt = (turn: number) => (pi: ExtensionAPI) => {
    let turns = 0;
    pi.on("turn_end", (event) => {
      if (++turns !== turn) return undefined;
      return { entries: [...event.entries, { type: "compaction" as const, summary: "SUMMARY", firstKeptEntryId: null, details: {} }] };
    });
  };
  const replies = [callTool(), callTool(), callTool(), callTool(), say("done")];
  // The one loaded later compacts behind the plugin's back, so the next request holds a kickoff.
  const { session, seen, kickoffs } = await start(at("work/agents/builder"), replies, { before: [compactAt(3)], after: [compactAt(2)] });
  await session.prompt("go");
  assert.equal(session.sessionManager.getBranch().filter((entry) => entry.type === "compaction").length, 2);
  assert.deepEqual(seen, [1, 1, 1, 1, 1]);
  assert.match(kickoffs().at(-1) ?? "", /^FLEET KICKOFF[\s\S]*run 3/);
  assert.equal(kickoffs().length, 2);
  session.dispose();
});

test("a branch without the kickoff gets one, and a reload does not repeat it", async () => {
  write(KICKOFF, counting());
  const { session, kickoffs } = await start(at("work/agents/builder"), [say("one"), say("two"), say("three")]);
  await session.prompt("first");
  await session.reload();
  await session.prompt("second");
  assert.equal(kickoffs().length, 1);
  const first = session.sessionManager.getBranch().find((entry) => entry.type === "message" && entry.message.role === "user");
  await session.navigateTree(first?.id ?? "");
  assert.equal(kickoffs().length, 0);
  await session.prompt("first, again");
  assert.equal(kickoffs().length, 1);
  session.dispose();
});

test("a helper's session, which is not saved, gets no kickoff", async () => {
  write(KICKOFF, counting());
  const { session, kickoffs } = await start(at("work/agents/builder"), [say("one")], { unsaved: true });
  await session.prompt("go");
  assert.deepEqual(kickoffs(), []);
  session.dispose();
});

test("outside an agent folder nothing runs", async () => {
  write(KICKOFF, counting());
  const { session, kickoffs } = await start(at("work/src"), [say("one")]);
  await session.prompt("go");
  assert.deepEqual(kickoffs(), []);
  assert.ok(!existsSync(at("work/src/RUNS")));
  session.dispose();
});

test("which folders belong to an agent", () => {
  const inside = ["work/agents/builder", "work/agents/builder/deep/er", "work/agents/+lane/builder"];
  const outside = ["work", "work/src", "work/agents", "work/agents/_data", "work/agents/+lane", "home/agents/someone", "work/agents-old/x"];
  outside.push("work/agents/_shared", "work/agents/.cache", "work/agents/+lane/_tmp", "work/agents/b/.git", "work/agents/b/c/_d", "work/agents/+l/+m/n");
  for (const folder of inside) assert.equal(inAgentFolder(at(folder)), true, folder);
  for (const folder of outside) assert.equal(inAgentFolder(at(folder)), false, folder);
});

test("the agent sees what kickoff said when a part or all of it failed", async () => {
  const cases: [string | undefined, RegExp, number][] = [
    [counting(1), /^FLEET KICKOFF, run automatically[\s\S]*run 1/, 0],
    [`import sys; print("NO FLEET", file=sys.stderr); sys.exit(3)`, /^FLEET KICKOFF FAILED[\s\S]*exit code 3[\s\S]*NO FLEET/, 1],
    [`import sys; sys.exit(1)`, /^FLEET KICKOFF FAILED/, 1],
    [`print("y" * 90_000)`, /y\n\[Cut off here/, 0],
    [undefined, /^FLEET KICKOFF FAILED[\s\S]*kickoff\.py/, 1],
  ];
  for (const [script, expected, warnings] of cases) {
    rmSync(at(KICKOFF), { force: true });
    if (script) write(KICKOFF, script);
    const { session, errors, notices, kickoffs } = await start(at("work/agents/builder"), [say("one")]);
    await session.prompt("go");
    assert.match(kickoffs()[0] ?? "", expected);
    assert.equal(notices.filter((notice) => notice.includes("kickoff failed")).length, warnings);
    assert.deepEqual(errors, []);
    session.dispose();
  }
});

test("the output that the agent gets is cut at 40,000 characters", async () => {
  write(KICKOFF, `print("y" * 90_000)`);
  const { session, kickoffs } = await start(at("work/agents/builder"), [say("one")]);
  await session.prompt("go");
  assert.equal(kickoffs()[0]?.match(/y{100,}/)?.[0].length, 40_000);
  session.dispose();
});

const sleeps = `import time; print("FIRST PART", flush=True); open("SLEEPS", "w").close(); time.sleep(20)`;

test("a kickoff at its time limit is stopped, and the agent hears of the limit", async () => {
  write(KICKOFF, sleeps);
  const { session, notices, kickoffs } = await start(at("work/agents/builder"), [say("one")], { timeLimitMs: 1_000 });
  await session.prompt("go");
  assert.match(kickoffs()[0] ?? "", /^FLEET KICKOFF FAILED[^\n]*SIGTERM at the limit of 1 s\)[^\n]*kickoff\.py\n\nFIRST PART$/);
  assert.equal(notices.filter((notice) => /kickoff failed: stopped .* limit of 1 s/.test(notice)).length, 1);
  session.dispose();
});

test("when the user cancels a kickoff at the end of a turn, the agent gets what there was, and the user no warning", async () => {
  write(KICKOFF, `import os\nif os.path.exists("RUNS"):\n  ${sleeps}\n${counting()}`);
  const { session, errors, notices, kickoffs } = await start(at("work/agents/builder"), [callTool(), callTool(), ...shorts()], { before: [compactor] });
  const run = session.prompt("go");
  while (!existsSync(at("work/agents/builder/SLEEPS"))) await new Promise((resolve) => setTimeout(resolve, 20));
  await session.abort();
  await run;
  assert.equal(kickoffs().length, 2);
  assert.match(kickoffs()[1] ?? "", /^FLEET KICKOFF FAILED[^\n]*SIGTERM when the user canceled\)\. Run it yourself[^\n]*kickoff\.py\n\nFIRST PART$/);
  assert.deepEqual(notices.filter((notice) => notice.includes("kickoff failed")), []);
  rmSync(at("work/agents/builder/SLEEPS"));
  await session.prompt("go on");
  assert.equal(kickoffs().length, 2);
  assert.ok(!existsSync(at("work/agents/builder/SLEEPS")));
  assert.deepEqual(errors, []);
  session.dispose();
});

test("when the user cancels a kickoff inside a request, nothing is saved, and the next prompt runs it", async () => {
  write(KICKOFF, `import os\nif os.path.exists("RUNS"):\n  ${sleeps}\n${counting()}`);
  const replies = [long(), long(), long(), ...shorts()];
  const { session, errors, notices, kickoffs } = await start(at("work/agents/builder"), replies, { before: [ownSummary], piCompacts: true });
  const run = session.prompt("go");
  while (!existsSync(at("work/agents/builder/SLEEPS"))) await new Promise((resolve) => setTimeout(resolve, 20));
  await session.abort();
  await run;
  assert.equal(kickoffs().length, 1);
  assert.deepEqual(notices.filter((notice) => notice.includes("kickoff failed")), []);
  write(KICKOFF, counting());
  await session.prompt("go on");
  assert.equal(kickoffs().length, 2);
  assert.match(kickoffs()[1] ?? "", /^FLEET KICKOFF, run automatically after a compaction[\s\S]*run 2/);
  assert.deepEqual(errors, []);
  session.dispose();
});

test("a stopped kickoff names the signal and the limit that stopped it", async () => {
  const stubborn = `import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); ${sleeps}`;
  const graceful = `import signal, sys; signal.signal(signal.SIGTERM, lambda *_: sys.exit(5)); ${sleeps}`;
  const cases: [string, RegExp, number][] = [
    [`print("y" * 11_000_000)`, /\(stopped [^)]* at the limit of 10 MB of output\)/, 20_000],
    [stubborn, /\(stopped with SIGKILL at the limit of 1 s\)/, 1_000],
    [graceful, /\(stopped \(killed\) at the limit of 1 s\)/, 1_000],
  ];
  for (const [script, expected, timeLimitMs] of cases) {
    write(KICKOFF, script);
    const { session, kickoffs } = await start(at("work/agents/builder"), [say("one")], { timeLimitMs });
    await session.prompt("go");
    assert.match(kickoffs()[0]?.split("\n")[0] ?? "", expected);
    session.dispose();
  }
});

const skills = () => at("home/.agents/skills");
const packageWith = (tools: boolean): string => {
  for (const name of SKILLS) write(`package/${name}/SKILL.md`, `---\nname: ${name}\ndescription: Test.\n---\n`);
  if (tools) write("package/agent-fleet/scripts/kickoff.py", "");
  return at("package");
};

test("all skills are linked when none is there, and only once", () => {
  const { linked, problem } = installSkills(packageWith(true));
  assert.equal(problem, undefined);
  assert.deepEqual(linked, SKILLS.map((name) => join(skills(), name)));
  for (const name of SKILLS) assert.equal(readlinkSync(join(skills(), name)), at("package", name));
  assert.deepEqual(installSkills(at("package")), { linked: [] });
});

test("links that a stopped start left are completed, and other ones are not", () => {
  const source = packageWith(true);
  mkdirSync(skills(), { recursive: true });
  symlinkSync(join(source, "herdr"), join(skills(), "herdr"));
  assert.equal(installSkills(source).linked.length, SKILLS.length - 1);
  assert.deepEqual(readdirSync(skills()).toSorted(), SKILLS.toSorted());
});

test("a link counts as the package's own by where it leads, not by how it is written", () => {
  const source = packageWith(true);
  mkdirSync(skills(), { recursive: true });
  symlinkSync(relative(skills(), join(source, "herdr")), join(skills(), "herdr"));
  symlinkSync(source, at("other-way"));
  const { linked, problem } = installSkills(at("other-way"));
  assert.equal(problem, undefined);
  assert.equal(linked.length, SKILLS.length - 1);
  assert.deepEqual(installSkills(source), { linked: [] });
});

test("nothing is linked beside skills that are there, and the missing ones are named", () => {
  mkdirSync(skills(), { recursive: true });
  symlinkSync(at("nowhere"), join(skills(), "herdr"));
  const { linked, problem } = installSkills(packageWith(true));
  assert.deepEqual(linked, []);
  assert.match(problem ?? "", /missing[\s\S]*agent-fleet, agent-fleet-lib, decision-log, task-management, work-log/);
  assert.deepEqual(readdirSync(skills()), ["herdr"]);
  assert.ok(lstatSync(join(skills(), "herdr")).isSymbolicLink());
});

test("a folder that another installer keeps gets no links, and the missing skills are named", () => {
  for (const sign of ["home/.agents/.git", "home/.agents/skills/_lib"]) {
    mkdirSync(at(sign), { recursive: true });
    const { linked, problem } = installSkills(packageWith(true));
    assert.deepEqual(linked, []);
    assert.match(problem ?? "", /missing[\s\S]*work-log/);
    for (const name of SKILLS) assert.ok(!existsSync(join(skills(), name)));
    rmSync(at("home/.agents"), { recursive: true });
  }
});

/** Runs the linking with one link that fails. A real disk does not fail on demand. */
function failAt(context: TestContext, failing: number, meanwhile = () => {}, unlink = fs.unlinkSync) {
  const source = packageWith(true);
  const link = fs.symlinkSync;
  let calls = 0;
  context.mock.method(fs, "symlinkSync", (...args: Parameters<typeof link>) => {
    if (++calls !== failing) return link(...args);
    meanwhile();
    throw new Error("disk full");
  });
  context.mock.method(fs, "unlinkSync", unlink);
  syncBuiltinESMExports();
  const installed = installSkills(source);
  context.mock.restoreAll();
  syncBuiltinESMExports();
  assert.deepEqual(installed.linked, []);
  return installed.problem ?? "";
}

test("when one link fails, those made before it are taken back", (context) => {
  assert.match(failAt(context, 3), /decision-log could not be linked: Error: disk full\.$/);
  assert.deepEqual(readdirSync(skills()), []);
});

test("taking links back spares what someone else put there, and bears one that is gone", (context) => {
  const problem = failAt(context, 4, () => {
    rmSync(join(skills(), "agent-fleet"));
    rmSync(join(skills(), "agent-fleet-lib"));
    symlinkSync(at("work"), join(skills(), "agent-fleet-lib"));
  });
  assert.match(problem, /herdr could not be linked: Error: disk full\.$/);
  assert.deepEqual(readdirSync(skills()), ["agent-fleet-lib"]);
  assert.equal(readlinkSync(join(skills(), "agent-fleet-lib")), at("work"));
});

test("a link that cannot be taken back is named, and the others still go", (context) => {
  const unlink = fs.unlinkSync;
  const problem = failAt(context, 4, undefined, (path) => {
    if (String(path).endsWith("agent-fleet")) throw new Error("not permitted");
    unlink(path);
  });
  assert.match(problem, /herdr could not be linked[\s\S]*not be taken back: agent-fleet\.$/);
  assert.deepEqual(readdirSync(skills()), ["agent-fleet"]);
});

test("a package without the tools links nothing and says so", () => {
  assert.match(installSkills(packageWith(false)).problem ?? "", /does not hold their tools yet/);
  assert.ok(!existsSync(skills()));
});

test("the user hears of missing skills when pi starts", async () => {
  const { session, errors, notices } = await start(at("work/src"), []);
  assert.equal(notices.length, 1);
  assert.match(notices[0] ?? "", /skills (are|were)/);
  assert.deepEqual(errors, []);
  session.dispose();
});
