import assert from "node:assert/strict";
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readdirSync, readlinkSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, test } from "node:test";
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

async function start(cwd: string, replies: AssistantMessage[], others: ((pi: ExtensionAPI) => void)[] = [], after: typeof others = []) {
  const faux = fauxProvider({ models: [{ id: "stand-in", contextWindow: 100_000, maxTokens: 1_000 }] });
  faux.appendResponses(replies);
  const modelRuntime = await ModelRuntime.create({ authPath: at("pi/auth.json"), modelsPath: null, modelsStorePath: at("pi/store.json") });
  const settingsManager = SettingsManager.inMemory({ compaction: { enabled: false }, retry: { enabled: false } });
  const provider = (pi: ExtensionAPI) => pi.registerProvider(faux.provider);
  const resourceLoader = new DefaultResourceLoader({
    cwd,
    agentDir: at("pi"),
    settingsManager,
    extensionFactories: [provider, ...others, fleetPlugin, ...after],
  });
  await resourceLoader.reload();
  const { session } = await createAgentSession({
    cwd,
    agentDir: at("pi"),
    modelRuntime,
    model: faux.getModel(),
    resourceLoader,
    settingsManager,
    sessionManager: SessionManager.inMemory(cwd),
  });
  const errors: string[] = [];
  const notices: string[] = [];
  const uiContext = { notify: (text: string) => void notices.push(text), setStatus: () => undefined } as unknown as ExtensionUIContext;
  await session.bindExtensions({ uiContext, onError: ({ event, error }) => errors.push(`${event}: ${error}`) });
  const kickoffs = () =>
    session.sessionManager.getBranch().flatMap((entry) => (entry.type === "custom_message" ? [String(entry.content)] : []));
  return { session, errors, notices, kickoffs };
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
  for (const [before, after] of [[[compactor], []], [[], [compactor]]] as const) {
    rmSync(at("work/agents/builder/RUNS"), { force: true });
    write(KICKOFF, counting());
    const { session, errors, kickoffs } = await start(
      at("work/agents/builder"),
      [callTool(), callTool(), callTool(), callTool(), say("done"), say("more")],
      [...before],
      [...after],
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
  const { session, kickoffs } = await start(at("work/agents/builder"), [long, say("two"), say("three")], [own]);
  await session.prompt("go");
  await session.prompt("go on");
  await session.compact();
  assert.equal(kickoffs().length, 1);
  await session.prompt("and now");
  assert.equal(kickoffs().length, 2);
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

test("nothing is linked beside skills that are there, and the missing ones are named", () => {
  mkdirSync(skills(), { recursive: true });
  symlinkSync(at("nowhere"), join(skills(), "herdr"));
  const { linked, problem } = installSkills(packageWith(true));
  assert.deepEqual(linked, []);
  assert.match(problem ?? "", /missing[\s\S]*agent-fleet, agent-fleet-lib, decision-log, task-management, work-log/);
  assert.deepEqual(readdirSync(skills()), ["herdr"]);
  assert.ok(lstatSync(join(skills(), "herdr")).isSymbolicLink());
});

test("a folder that another installer keeps is left alone", () => {
  for (const sign of ["home/.agents/.git", "home/.agents/skills/_lib"]) {
    mkdirSync(at(sign), { recursive: true });
    assert.deepEqual(installSkills(packageWith(true)), { linked: [] });
    rmSync(at("home/.agents"), { recursive: true });
  }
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
