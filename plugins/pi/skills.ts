/** Puts the fleet skills where their own text expects them, when the user has none of them. */
import { existsSync, lstatSync, mkdirSync, symlinkSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export const SKILLS = ["agent-fleet", "agent-fleet-lib", "decision-log", "herdr", "task-management", "work-log"];

export const kickoffIn = (skillsRoot: string): string => join(skillsRoot, "agent-fleet", "scripts", "kickoff.py");
export const userSkillsRoot = (): string => join(homedir(), ".agents", "skills");

export interface Installed {
  linked: string[];
  problem?: string;
}

const isThere = (path: string): boolean => lstatSync(path, { throwIfNoEntry: false }) !== undefined;

/** Links all of the skills or none, and never touches what is there, because two versions of them do not fit together. */
export function installSkills(packageRoot: string): Installed {
  const root = userSkillsRoot();
  // Another installer keeps this folder: a checkout, or its shared library under another name.
  if (isThere(join(homedir(), ".agents", ".git")) || isThere(join(root, "_lib"))) return { linked: [] };
  const missing = SKILLS.filter((name) => !isThere(join(root, name)));
  if (missing.length === 0) return { linked: [] };
  const names = missing.join(", ");
  if (missing.length < SKILLS.length)
    return { linked: [], problem: `These agent fleet skills are missing from ${root}: ${names}. Install them from where the others came from.` };
  if (!existsSync(kickoffIn(packageRoot)))
    return { linked: [], problem: `The agent fleet skills are not installed in ${root}, and this package does not hold their tools yet.` };
  mkdirSync(root, { recursive: true });
  for (const name of SKILLS) symlinkSync(join(packageRoot, name), join(root, name), "dir");
  return { linked: SKILLS.map((name) => join(root, name)) };
}
