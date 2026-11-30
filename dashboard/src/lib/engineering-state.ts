// The Engineering page's live state that is not a feed: the CI lanes and the robots' entry state. Pure: no I/O.
// Every input is read defensively, field by field, so an older host (no `ci` block, no `gap_hunter` block) or a
// missing clone document shows "not published" instead of a wrong answer.
import type { Tone } from "./labels";
import type { OptionsClone } from "./options-clone.types";
import type { Snapshot } from "./snapshot.types";
import { ciLanes, type StripCell } from "./wiki";

const isObj = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);

/** GitHub's run states that mean "not finished yet". */
export const RUNNING_STATES = new Set(["in_progress", "queued", "waiting", "pending", "requested"]);

export interface CiLaneRow {
  file: string;
  workflow: string;
  branch: string;
  tone: Tone;
  running: boolean;
  /** The read of this lane failed on the host; the other lanes are still good. */
  error: boolean;
  /** "success", "failure", "in progress", "no run yet", "unreadable". */
  word: string;
  created: string | null;
}

function laneTone(running: boolean, error: boolean, conclusion: string | null): Tone {
  if (error) return "warn";
  if (running) return "info";
  if (conclusion === "success") return "good";
  if (conclusion && ["failure", "timed_out", "startup_failure"].includes(conclusion)) return "bad";
  if (conclusion === "action_required") return "warn";
  return "neutral";
}

/** The `ci.lanes` block (wt.ops.status.CI_LANES), or null when the host sent none. */
export function ciLaneRows(s: Snapshot | null): CiLaneRow[] | null {
  const block = (s as Record<string, unknown> | null)?.ci;
  if (!isObj(block) || !Array.isArray(block.lanes)) return null;
  const rows: CiLaneRow[] = [];
  for (const raw of block.lanes) {
    if (!isObj(raw)) continue;
    const file = str(raw.file);
    const branch = str(raw.branch);
    if (!file || !branch) continue;
    const error = raw.error === true;
    const status = str(raw.status)?.toLowerCase() ?? null;
    const conclusion = str(raw.conclusion)?.toLowerCase() ?? null;
    const running = !error && status !== null && RUNNING_STATES.has(status);
    const created = str(raw.created);
    const word = error ? "unreadable" : running ? "in progress" : conclusion ?? (created ? "no result" : "no run yet");
    rows.push({ file, workflow: str(raw.workflow) ?? file.replace(/\.ya?ml$/, ""), branch, tone: laneTone(running, error, conclusion), running, error, word, created });
  }
  return rows;
}

export interface CiOnMain {
  tone: Tone;
  word: string;
  created: string | null;
  running: boolean;
  /** lanes: the host's per-workflow read; runs: the older 12-run list, which can miss main. */
  source: "lanes" | "runs";
}

/** The newest ci run on main: from the lanes when the host sends them, else from the older run list. */
export function ciOnMain(s: Snapshot | null): CiOnMain | null {
  const lanes = ciLaneRows(s);
  if (lanes) {
    const l = lanes.find((x) => x.file === "ci.yml" && x.branch === "main");
    if (l && (l.created || l.error)) return { tone: l.tone, word: l.word, created: l.created, running: l.running, source: "lanes" };
  }
  const c: StripCell | null | undefined = ciLanes(s?.platform?.runs).find((x) => x.workflow === "ci")?.latestMain;
  return c ? { tone: c.tone, word: c.conclusion, created: c.created, running: c.running, source: "runs" } : null;
}

export type RobotStateName = "entries" | "latched" | "kill" | "paused" | "off" | "unknown";

export interface RobotState {
  robot: string;
  state: RobotStateName;
  tone: Tone;
  word: string;
  detail: string;
}

const ROBOT_TONE: Record<RobotStateName, Tone> = { entries: "good", latched: "bad", kill: "warn", paused: "neutral", off: "warn", unknown: "neutral" };

function robot(robotName: string, state: RobotStateName, word: string, detail: string): RobotState {
  return { robot: robotName, state, tone: ROBOT_TONE[state], word, detail };
}

/** Gap Hunter (the stock robot) from its snapshot block; the lab's root kill file stops it too (#709). */
export function gapHunterState(s: Snapshot | null): RobotState {
  const name = "Gap Hunter";
  const raw = (s as Record<string, unknown> | null)?.gap_hunter;
  const rootKill = s?.kill?.on === true;
  if (rootKill) return robot(name, "kill", "Kill switch on", "the lab's kill file: no new entries; exits are still managed");
  if (!isObj(raw)) return robot(name, "unknown", "Not published", "the host sent no Gap Hunter block");
  if (raw.kill === true) return robot(name, "kill", "Kill switch on", "its own kill file: no new entries; exits are still managed");
  if (raw.latched === true) return robot(name, "latched", "Latched", "a loss limit or its stop rule: no new entries");
  if (raw.enabled === false) return robot(name, "paused", "Paused", "no rule is switched on");
  return robot(name, "entries", "Entries allowed", "kill switch off, latch clear");
}

export type CloneDoc = { status: "ok"; doc: OptionsClone } | { status: "missing" } | { status: "error" };

/** The options clone from its own document (the paper-o runner's), for its session. */
export function cloneState(s: Snapshot | null, clone: CloneDoc): RobotState {
  const name = "Options clone";
  if (s?.kill?.on === true) return robot(name, "kill", "Kill switch on", "the lab's kill file: no new entries; exits are still managed");
  if (clone.status !== "ok") return robot(name, "unknown", clone.status === "missing" ? "Not published" : "Unreadable", "no clone document on file");
  const d = clone.doc;
  const session = typeof d.session === "string" ? `session ${d.session}` : "its last session";
  if (d.latch) return robot(name, "latched", "Latched", `${d.latch} loss limit, ${session}`);
  if (d.flatten_required === true) return robot(name, "off", "Flatten required", `${session}: see the options clone runbook`);
  const off = Array.isArray(d.off) ? d.off.filter((x): x is string => typeof x === "string") : [];
  if (off.length) return robot(name, "off", "Entries off", `${session}: ${off.join(", ")}`);
  return robot(name, "entries", "Entries allowed", `${session}: no latch, nothing switched off`);
}

/** The worst of the robots' tones, for one summary tile. */
export function worstTone(states: RobotState[]): Tone {
  const order: Tone[] = ["bad", "warn", "info", "neutral", "good"];
  for (const t of order) if (states.some((x) => x.tone === t)) return t;
  return "neutral";
}
