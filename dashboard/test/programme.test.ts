import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { OptionsClone } from "@/lib/options-clone.types";
import { ARMS_STATE, CLONE_MIN_SESSIONS, CLONE_MIN_TRADES, cloneRow, gapHunterRow, programme, retiredRuleRow, robotLines, stoppedRow } from "@/lib/programme";
import type { Snapshot } from "@/lib/types";

const snap = (paper: Record<string, unknown>) => ({ ops: { paper } }) as unknown as Snapshot;
const G2 = { trades: 4, trades_needed: 50, sessions: 14, sessions_needed: 30, incident_free_streak: 3, incident_free_needed: 20, agreement_level: "bar", agreement_days: 5, agreement_agree: 4 };
const RULE = { present: true, decision: "DEC-0037", cum_r: -2.94, cum_r_max_loss: -6, trades: 4, review_at_trades: 30, stop_date: "2027-01-30", fired: null };

describe("the programme", () => {
  it("holds the clone's verdict thresholds equal to wt.options.review", () => {
    const py = readFileSync(path.join(__dirname, "../../src/wt/options/review.py"), "utf8");
    const m = py.match(/^MIN_TRADES, MIN_SESSIONS = (\d+), (\d+)$/m);
    expect(m && [Number(m[1]), Number(m[2])]).toEqual([CLONE_MIN_TRADES, CLONE_MIN_SESSIONS]);
  });

  it("reads Gap Hunter from its session job and the registry, and never calls it trading on a job's word", () => {
    const s = { jobs: { last: { "paper-s": { status: "ok", started: "2026-11-19T13:30:00Z" } } }, research: { decisions: [{ id: "DEC-0068", status: "ACCEPTED", date: "2026-11-20" }], hypotheses: [{ id: "HYP-0071", status: "pre-registered" }] } } as unknown as Snapshot;
    expect(gapHunterRow(s)).toEqual({
      desk: "Gap Hunter",
      state: "Session runs",
      tone: "neutral",
      lines: ["Last session finished normally", "Rule DEC-0068: ACCEPTED", "Hypothesis HYP-0071: pre-registered"],
      record: "DEC-0068",
    });
    expect(gapHunterRow({} as Snapshot)).toMatchObject({ state: "No session reported yet", lines: ["No session reported yet", "Rule DEC-0068: not in this snapshot's registry", "Hypothesis HYP-0071: not in this snapshot's registry"] });
    expect(gapHunterRow(null)).toMatchObject({ state: "No data", tone: "neutral" });
  });

  it("sums the robots up as exactly three, in one order: the options clone, Gap Hunter, the research arms", () => {
    const lines = robotLines(null, null);
    expect(lines.map((r) => r.name)).toEqual(["Options clone", "Gap Hunter", "Research arms"]);
    expect(lines.map((r) => r.href)).toEqual(["/paper#clone-bot", "/gap-hunter", "/paper#research-arms"]);
    expect(lines[2]).toMatchObject({ state: ARMS_STATE, tone: "neutral" });
    expect(JSON.stringify(lines)).not.toMatch(/Robot B|QQQ|sleeve/i);
  });

  it("keeps the retired rule's paper desk readable for the retired section: G2 and the stop rule, each against its line", () => {
    const r = retiredRuleRow(snap({ g2: G2, stop_rule: RULE }));
    expect(r).toMatchObject({ desk: "QQQ rule (retired)", state: "Retired", tone: "neutral", record: "DEC-0037" });
    expect(r.lines).toEqual([
      "G2a, the desk runs the rule: 14 of 30 clean sessions · 3 of 20 incident-free in a row · agreement at the bar 4 of 5 (90% needed)",
      "G2b, the rule earns: 4 of 50 trades",
      "Stop rule: −2.94R against the −6.00R line · 4 of 30 trades to the review · ends 30 January 2027",
    ]);
  });

  it("says when the stop rule fired, and when no rule exists, loudly; an older snapshot without it stays quiet", () => {
    const fired = retiredRuleRow(snap({ g2: G2, stop_rule: { ...RULE, cum_r: -6.1, fired: "cum_r" } }));
    expect(fired).toMatchObject({ tone: "bad", state: "Stopped by its rule" });
    expect(fired.lines.at(-1)).toMatch(/^The stop rule fired \(cum_r\)/);
    expect(retiredRuleRow(snap({ g2: G2, stop_rule: { present: false } }))).toMatchObject({ tone: "bad" });
    const old = retiredRuleRow(snap({ g2: { ...G2, agreement_level: "day" } }));
    expect(old.tone).toBe("neutral");
    expect(old.lines).toContain("Stop rule: not in this snapshot");
    expect(old.lines[0]).toMatch(/agreement at the bar not readable yet$/);
  });

  it("counts the clone toward its verdict and names a hypothesis that got one", () => {
    const doc = { setups: [{ hyp: "HYP-0029", trades: 4, sessions: 3, verdict: "none" }, { hyp: "all", trades: 6, sessions: 3, verdict: "none" }] } as unknown as OptionsClone;
    expect(cloneRow(doc)).toMatchObject({ state: "Paper trading", lines: ["Current trial window: 6 of 30 trades · 3 of 20 sessions"] });
    const done = { setups: [{ hyp: "HYP-0029", trades: 31, sessions: 21, verdict: "falsified" }, { hyp: "all", trades: 31, sessions: 21, verdict: "falsified" }] } as unknown as OptionsClone;
    expect(cloneRow(done)).toMatchObject({ state: "Falsified", tone: "bad" });
    expect(cloneRow(done).lines).toContain("HYP-0029: falsified");
    expect(cloneRow(null)).toMatchObject({ state: "No document", tone: "neutral" });
    // DEC-0084: the trade bar met and the session bar not is still no verdict (31 of 30, 18 of 20 on 2026-11-30)
    const half = { setups: [{ hyp: "all", trades: 31, sessions: 18, verdict: "none" }] } as unknown as OptionsClone;
    expect(cloneRow(half)).toMatchObject({ state: "Paper trading", lines: ["Current trial window: 31 of 30 trades · 18 of 20 sessions"] });
  });

  it("takes the stopped desks from desks.json, with their records", () => {
    expect(stoppedRow("crypto", "Crypto")).toMatchObject({ state: "Closed", record: "DEC-0036", lines: ["Closed since 24 October 2026: no trial runs and nothing is scheduled"] });
    expect(stoppedRow("hft", "HFT (forex)")).toMatchObject({ state: "Parked", record: "HFT-DEC-0005" });
    expect(programme(null, null).map((r) => r.desk)).toEqual(["Options clone", "Gap Hunter", "Crypto", "HFT (forex)"]);
  });
});
