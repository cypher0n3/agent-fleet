/** Puts the fleet skills where their own text expects them, when the user has none of them. */
import { existsSync, lstatSync, mkdirSync, realpathSync, symlinkSync, unlinkSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export const SKILLS = ["agent-fleet", "agent-fleet-lib", "decision-log", "herdr", "task-management", "work-log"];

export const kickoffIn = (skillsRoot: string): string => join(skillsRoot, "agent-fleet", "scripts", "kickoff.py");
export const userSkillsRoot = (): string => join(homedir(), ".agents", "skills");

export interface Installed {
  /** The skills that pi may not know yet, because they were missing when it looked. */
  linked: string[];
  problem?: string;
}

const isThere = (path: string): boolean => lstatSync(path, { throwIfNoEntry: false }) !== undefined;
/** True when `path` is a link that leads to the same folder as `target`, by whatever way. */
const isLinkTo = (path: string, target: string): boolean => {
  try {
    return lstatSync(path).isSymbolicLink() && realpathSync(path) === realpathSync(target);
  } catch {
    return false; // Nothing there, or a link that leads nowhere.
  }
};

/** Removes a link that this start made, unless something else has taken its place. False when it is still there. */
function takeBack({ path, target }: { path: string; target: string }): boolean {
  try {
    if (isLinkTo(path, target)) unlinkSync(path);
  } catch {
    // The check below tells whether it is gone, for example because another pi was faster.
  }
  return !isLinkTo(path, target);
}

/** Links the skills, and never touches or completes a set from elsewhere, because two versions do not fit together. */
export function installSkills(packageRoot: string): Installed {
  const root = userSkillsRoot();
  const links = SKILLS.map((name) => ({ name, path: join(root, name), target: join(packageRoot, name) }));
  const missing = links.filter(({ path }) => !isThere(path));
  if (missing.length === 0) return { linked: [] };
  // Another installer keeps this folder: a checkout, or its shared library under another name.
  const isKept = isThere(join(homedir(), ".agents", ".git")) || isThere(join(root, "_lib"));
  // Links into this package are what an earlier start left when it was stopped halfway.
  if (isKept || links.some(({ path, target }) => isThere(path) && !isLinkTo(path, target))) {
    const names = missing.map(({ name }) => name).join(", ");
    return { linked: [], problem: `These agent fleet skills are missing from ${root}: ${names}. Install them from where the others came from.` };
  }
  if (!existsSync(kickoffIn(packageRoot)))
    return { linked: [], problem: `The agent fleet skills are not installed in ${root}, and this package does not hold their tools yet.` };
  mkdirSync(root, { recursive: true });
  const made: typeof missing = [];
  for (const link of missing) {
    const { name, path, target } = link;
    try {
      symlinkSync(target, path, "dir");
      made.push(link);
    } catch (error) {
      // Another pi that starts at the same moment makes the same links.
      if (isLinkTo(path, target)) continue;
      const left = made.filter((earlier) => !takeBack(earlier)).map((earlier) => earlier.name);
      const rest = left.length > 0 ? ` These links could not be taken back: ${left.join(", ")}.` : "";
      return { linked: [], problem: `The agent fleet skill ${name} could not be linked: ${String(error)}.${rest}` };
    }
  }
  return { linked: missing.map(({ path }) => path) };
}
