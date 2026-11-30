import { describe, expect, it } from "vitest";
import manifest from "@/lib/engineering.gen.json";
import { GEOMETRY, layoutMap, overlaps, wrap } from "@/lib/engineering-layout";
import { scheduleRows, systemColumns } from "@/lib/engineering-model";
import type { EngineeringManifest } from "@/lib/engineering.types";

const m = manifest as EngineeringManifest;
const cols = systemColumns(scheduleRows(m, new Date("2026-11-30T14:00:00Z"), {}, []));
const order = ["sources", "host", "site", "cloud"].map((k) => cols.find((c) => c.id === k)!);

describe("the system map's layout", () => {
  const L = layoutMap(order, ["a", "b", "< c"]);

  it("places every node exactly once, inside its column, with none on another", () => {
    const want = order.reduce((n, c) => n + c.groups.reduce((k, g) => k + g.nodes.length, 0), 0);
    const nodes = L.columns.flatMap((c) => c.nodes);
    expect(nodes).toHaveLength(want);
    expect(new Set(nodes.map((n) => n.item.id)).size).toBe(want);
    expect(overlaps(nodes)).toBe(false);
    expect(overlaps(L.columns)).toBe(false);
    for (const c of L.columns)
      for (const n of c.nodes) {
        expect(n.x).toBeGreaterThanOrEqual(c.x);
        expect(n.x + n.w).toBeLessThanOrEqual(c.x + c.w);
        expect(n.y + n.h).toBeLessThanOrEqual(c.y + c.h);
      }
    expect(L.h).toBeGreaterThanOrEqual(Math.max(...L.columns.map((c) => c.y + c.h)));
  });

  it("draws arrows only in the gaps, and reverses a leftward one", () => {
    expect(L.arrows).toHaveLength(3);
    const [a, , c] = L.arrows;
    expect(a!.x2 - a!.x1).toBe(GEOMETRY.gap);
    expect(c!.x1 - c!.x2).toBe(GEOMETRY.gap);
    expect(c!.label).toBe("c");
  });

  it("keeps arrows off the group labels, level with the first boxes", () => {
    for (const a of L.arrows)
      for (const c of L.columns)
        for (const l of c.labels) expect(Math.abs(l.y - a.y), `arrow at ${a.y} vs label ${l.text}`).toBeGreaterThan(8);
    for (const c of L.columns) {
      const first = c.nodes[0]!;
      expect(L.arrows[0]!.y).toBeGreaterThan(first.y);
      expect(L.arrows[0]!.y).toBeLessThan(first.y + first.h);
    }
  });

  it("fits every group label inside its column", () => {
    for (const c of L.columns) for (const l of c.labels) expect(l.text.length * 6.5, l.text).toBeLessThan(c.w - 20);
  });

  it("is the same layout every time", () => {
    expect(JSON.stringify(layoutMap(order, ["a", "b", "< c"]))).toBe(JSON.stringify(L));
  });

  it("wraps words at the width and never drops one", () => {
    expect(wrap("one two three four", 9)).toEqual(["one two", "three", "four"]);
    expect(wrap("averyveryverylongword x", 5)).toEqual(["averyveryverylongword", "x"]);
    expect(wrap("", 5)).toEqual([]);
  });
});
