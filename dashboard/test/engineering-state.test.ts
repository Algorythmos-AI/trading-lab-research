import { describe, expect, it } from "vitest";
import { ciLaneRows, ciOnMain, cloneState, gapHunterState, worstTone, type CloneDoc } from "@/lib/engineering-state";
import type { OptionsClone } from "@/lib/options-clone.types";
import type { Snapshot } from "@/lib/snapshot.types";
import { ciLanes } from "@/lib/wiki";

const snap = (x: Record<string, unknown>) => x as unknown as Snapshot;
const lane = (o: Record<string, unknown>) => ({ file: "ci.yml", branch: "main", workflow: "ci", status: "completed", conclusion: "success", created: "2026-11-30T03:00:00Z", error: false, ...o });

describe("ci lanes", () => {
  it("reads nothing from a host that sends no ci block", () => {
    expect(ciLaneRows(snap({}))).toBeNull();
    expect(ciLaneRows(null)).toBeNull();
    expect(ciLaneRows(snap({ ci: { lanes: "x" } }))).toBeNull();
  });

  it("keeps running, failed reads and results apart", () => {
    const rows = ciLaneRows(
      snap({
        ci: {
          lanes: [
            lane({}),
            lane({ branch: "integration", status: "in_progress", conclusion: null }),
            lane({ file: "registry.yml", workflow: null, error: true, status: null, conclusion: null, created: null }),
            lane({ file: "infra.yml", status: null, conclusion: null, created: null }),
            lane({ file: "dashboard.yml", conclusion: "failure" }),
            { nope: 1 },
            null,
          ],
        },
      }),
    )!;
    expect(rows.map((r) => [r.file, r.branch, r.word, r.tone])).toEqual([
      ["ci.yml", "main", "success", "good"],
      ["ci.yml", "integration", "in progress", "info"],
      ["registry.yml", "main", "unreadable", "warn"],
      ["infra.yml", "main", "no run yet", "neutral"],
      ["dashboard.yml", "main", "failure", "bad"],
    ]);
    expect(rows[2]!.workflow).toBe("registry");
  });

  it("takes ci on main from the lanes, and falls back to the old run list", () => {
    expect(ciOnMain(snap({ ci: { lanes: [lane({ conclusion: "failure" })] } }))).toMatchObject({ word: "failure", tone: "bad", source: "lanes" });
    const old = snap({ platform: { runs: [{ workflow: "ci", conclusion: "success", created: "2026-11-29T00:00:00Z", branch: "main" }] } });
    expect(ciOnMain(old)).toMatchObject({ word: "success", source: "runs" });
    expect(ciOnMain(snap({ platform: { runs: [] } }))).toBeNull();
    // A lanes block with no ci run on main yet still lets the older list answer.
    expect(ciOnMain(snap({ ci: { lanes: [lane({ created: null, conclusion: null, status: null })] }, platform: old.platform }))?.source).toBe("runs");
  });

  it("reads a run the host stored as queued or in progress as running in the old list too", () => {
    for (const c of ["in_progress", "queued", ""]) {
      const [l] = ciLanes([{ workflow: "ci", conclusion: c, created: "2026-11-29T00:00:00Z", branch: "main" }]);
      expect(l!.latestMain).toMatchObject({ running: true, tone: "info", conclusion: "in progress" });
    }
  });
});

describe("robots", () => {
  it("Gap Hunter: root kill first, then its own kill, latch, pause; unknown without a block", () => {
    expect(gapHunterState(snap({})).state).toBe("unknown");
    expect(gapHunterState(snap({ kill: { on: true }, gap_hunter: {} })).state).toBe("kill");
    expect(gapHunterState(snap({ gap_hunter: { kill: true } })).state).toBe("kill");
    expect(gapHunterState(snap({ gap_hunter: { latched: true } })).state).toBe("latched");
    expect(gapHunterState(snap({ gap_hunter: { enabled: false } })).state).toBe("paused");
    expect(gapHunterState(snap({ gap_hunter: { enabled: true, kill: false, latched: false } })).state).toBe("entries");
  });

  it("never reads the retired Robot B's latch", () => {
    const s = snap({ ops: { paper: { virtual: { latched: true } } }, gap_hunter: { enabled: true } });
    expect(gapHunterState(s).state).toBe("entries");
  });

  it("the clone: from its own document, not published when missing", () => {
    const doc = (o: Partial<OptionsClone>): CloneDoc => ({ status: "ok", doc: { session: "2026-11-27", latch: null, off: [], flatten_required: false, ...o } as OptionsClone });
    expect(cloneState(snap({}), { status: "missing" })).toMatchObject({ state: "unknown", word: "Not published" });
    expect(cloneState(snap({}), { status: "error" }).word).toBe("Unreadable");
    expect(cloneState(snap({}), doc({ latch: "day" }))).toMatchObject({ state: "latched", tone: "bad" });
    expect(cloneState(snap({}), doc({ off: ["feed_unfit"] }))).toMatchObject({ state: "off", word: "Entries off" });
    expect(cloneState(snap({}), doc({ flatten_required: true })).word).toBe("Flatten required");
    expect(cloneState(snap({}), doc({})).state).toBe("entries");
    expect(cloneState(snap({ kill: { on: true } }), doc({})).state).toBe("kill");
  });

  it("the summary tone is the worst", () => {
    const ok = gapHunterState(snap({ gap_hunter: {} }));
    const bad = gapHunterState(snap({ gap_hunter: { latched: true } }));
    expect(worstTone([ok, ok])).toBe("good");
    expect(worstTone([ok, bad])).toBe("bad");
  });
});
