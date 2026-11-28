// The browser tests' check on the server's own errors (src/instrumentation.ts writes them down). A throw that a
// pane's boundary catches still lets the page pass, so without this a new one would only ever show in the log.
// A request whose `fx` cookie asks for damaged data on purpose is expected to throw in the pane it damages: those
// tests assert that the pane fails alone (states.spec.ts, desk.spec.ts). Only those throws are passed over, each by its
// flag, its route and its exact message; every other server error fails the run, on a damaged request too.
import { readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

/** The throws asked for on purpose: the fixture flag that damages the document, the route, and the pane's message. */
export const EXPECTED_THROWS: readonly { flag: string; route: string; error: string }[] = [
  // `poison`: the options edition's paper record holds a null row; the Rule replay pane reads its R.
  { flag: "poison", route: "/options", error: "TypeError: Cannot read properties of null (reading 'r')" },
  // `journal-poison`: the journal holds a null trade; Overview's trade panes read its close. Gone once the journal is
  // read without unreadable rows (loadJournal); then this entry matches nothing.
  { flag: "journal-poison", route: "/", error: "TypeError: Cannot read properties of null (reading 'closed_at')" },
];

export interface ServerError {
  path: string;
  route?: string;
  fx: string | null;
  error: string;
}

/** Where the server writes them: one file per port, so the config, the server and the teardown agree. */
export const serverErrorFile = (port: number) => join(tmpdir(), `dashboard-e2e-server-errors-${port}.jsonl`);

/** Whether this is one of the throws asked for on purpose: its flag on the request, on its route, with its message. */
export function expected(e: Pick<ServerError, "fx" | "route" | "error">): boolean {
  const flags = new Set((e.fx ?? "").split("."));
  return EXPECTED_THROWS.some((x) => flags.has(x.flag) && e.route === x.route && e.error === x.error);
}

/** The errors in the file's text that no fixture flag explains. A line that cannot be read counts as one. */
export function unexpectedServerErrors(text: string): ServerError[] {
  const out: ServerError[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    let e: ServerError;
    try {
      e = JSON.parse(line) as ServerError;
    } catch {
      out.push({ path: "?", fx: null, error: `unreadable line: ${line.slice(0, 200)}` });
      continue;
    }
    if (!expected(e)) out.push(e);
  }
  return out;
}

export function clearServerErrors(port: number): void {
  rmSync(serverErrorFile(port), { force: true });
}

/** The unexpected errors written so far; none when the server wrote nothing (or was not started by this run). */
export function readServerErrors(port: number): ServerError[] {
  let text = "";
  try {
    text = readFileSync(serverErrorFile(port), "utf8");
  } catch {
    return [];
  }
  return unexpectedServerErrors(text);
}
