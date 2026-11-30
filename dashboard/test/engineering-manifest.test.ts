// The Engineering page's manifest (src/lib/engineering.gen.json, built by scripts/gen_engineering_manifest.py from
// config/cloud_routines.yaml and the repository's own tables) against the feed watch, which is what pages: a routine
// that names a feed must be scheduled exactly as that feed's row expects, and every document feed must be named by a
// routine, so the page and the alerts cannot disagree.
import { describe, expect, it } from "vitest";
import manifest from "@/lib/engineering.gen.json";
import type { EngineeringManifest } from "@/lib/engineering.types";
import { FEEDS, type DocFeed } from "@/lib/feed-watch";

const m = manifest as EngineeringManifest;
const docFeeds = FEEDS.filter((f): f is DocFeed => f.type === "doc");

describe("engineering manifest", () => {
  it("is version 1 and names no other project", () => {
    expect(m.version).toBe(1);
    expect(JSON.stringify(m).toLowerCase()).not.toContain("quantdesk");
  });

  it("schedules every routine that names a feed as that feed's row does", () => {
    const withFeed = m.routines.filter((r) => r.feed);
    expect(withFeed.length).toBeGreaterThan(0);
    for (const r of withFeed) {
      const feed = docFeeds.find((f) => f.id === r.feed);
      expect(feed, `routine ${r.id}: no feed-watch row ${r.feed}`).toBeDefined();
      const match = feed!.schedules.some((s) => s.zone === r.zone && JSON.stringify([...s.times]) === JSON.stringify(r.times));
      expect(match, `routine ${r.id}: ${r.zone} ${r.times.join(",")} is not a schedule of feed ${r.feed}`).toBe(true);
    }
  });

  it("names every document feed and every schedule of it in some routine", () => {
    for (const f of docFeeds) {
      for (const s of f.schedules) {
        const covered = m.routines.some(
          (r) => r.feed === f.id && r.zone === s.zone && JSON.stringify(r.times) === JSON.stringify([...s.times]),
        );
        expect(covered, `feed ${f.id} (${s.zone} ${s.times.join(",")}): add it to config/cloud_routines.yaml`).toBe(true);
      }
    }
  });

  it("marks a routine unverified when the feed watch does", () => {
    for (const r of m.routines.filter((x) => x.feed)) {
      const f = docFeeds.find((x) => x.id === r.feed)!;
      const s = f.schedules.find((x) => x.zone === r.zone && JSON.stringify([...x.times]) === JSON.stringify(r.times))!;
      const feedVerified = f.verified && s.verified !== false;
      expect(r.verified, `routine ${r.id}: verified must be ${feedVerified}, as the feed watch says`).toBe(feedVerified);
    }
  });

  it("lists active host jobs once each, with a cadence", () => {
    const names = m.jobs.filter((j) => j.status === "active").map((j) => j.name);
    expect(new Set(names).size).toBe(names.length);
    for (const j of m.jobs) expect(j.cadence.length).toBeGreaterThan(0);
    expect(m.jobs.find((j) => j.name === "paper-b")?.status).toBe("archived");
  });

  it("requires checks that are jobs of the ci workflow", () => {
    const ci = m.workflows.find((w) => w.name === "ci");
    expect(ci).toBeDefined();
    for (const c of m.required_checks) expect(ci!.jobs).toContain(c);
  });
});
