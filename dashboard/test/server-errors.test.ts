// The browser tests' server-error check (test/e2e/server-errors.ts): a throw on a request that asked for damaged
// data is the one its test is about; any other fails the run, and so does a line that cannot be read.
import { describe, expect, it } from "vitest";
import { expected, unexpectedServerErrors } from "./e2e/server-errors";

const R = "TypeError: Cannot read properties of null (reading 'r')";
const CLOSED = "TypeError: Cannot read properties of null (reading 'closed_at')";
const line = (fx: string | null, error = R, route = "/options") => JSON.stringify({ path: route, route, fx, error });

describe("unexpectedServerErrors", () => {
  it("passes over throws on requests that damage a document on purpose", () => {
    expect(expected({ fx: "poison", route: "/options", error: R })).toBe(true);
    expect(expected({ fx: "frozen.journal-poison", route: "/", error: CLOSED })).toBe(true);
    expect(unexpectedServerErrors([line("poison"), line("frozen.journal-poison", CLOSED, "/"), ""].join("\n"))).toEqual([]);
  });

  it("keeps every other throw, with no cookie, other flags or a flag that only looks alike", () => {
    expect(expected({ fx: null, route: "/options", error: R })).toBe(false);
    expect(expected({ fx: "calendar-poison", route: "/options", error: R })).toBe(false);
    expect(expected({ fx: "frozen.registry-poison", route: "/options", error: R })).toBe(false);
    const out = unexpectedServerErrors([line(null), line("frozen.gap-flat"), line("poison")].join("\n"));
    expect(out.map((e) => e.fx)).toEqual([null, "frozen.gap-flat"]);
  });

  it("keeps any other throw on a damaged request: another route, another message", () => {
    // A new error hidden by a boundary on a page the damage does not touch still fails the run.
    expect(expected({ fx: "frozen.journal-poison", route: "/calendar", error: CLOSED })).toBe(false);
    expect(expected({ fx: "poison", route: "/options", error: "TypeError: x is not a function" })).toBe(false);
    expect(expected({ fx: "poison", route: "/today", error: R })).toBe(false);
  });

  it("counts a line it cannot read as an error rather than dropping it", () => {
    const out = unexpectedServerErrors("{not json\n");
    expect(out).toHaveLength(1);
    expect(out[0]!.error).toMatch(/^unreadable line/);
  });
});
