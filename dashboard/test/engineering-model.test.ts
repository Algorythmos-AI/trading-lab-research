import { describe, expect, it } from "vitest";
import manifest from "@/lib/engineering.gen.json";
import {
  calendarWords,
  clockIn,
  concerns,
  cronWords,
  dayMarks,
  firesAfter,
  fixedOnCalendar,
  groupedRows,
  hostGroups,
  instantIn,
  jobFixed,
  NY,
  scheduleRows,
  SYD,
  systemColumns,
  timelineDay,
  wall,
} from "@/lib/engineering-model";
import type { EngineeringManifest } from "@/lib/engineering.types";
import type { FeedView } from "@/lib/feed-watch";

const m = manifest as EngineeringManifest;
const iso = (ms: number) => new Date(ms).toISOString();

describe("zones", () => {
  it("names the right instant on both sides of New York's clock changes", () => {
    expect(iso(instantIn(NY, "2026-10-30", 7 * 60 + 30))).toBe("2026-10-30T11:30:00.000Z"); // EDT
    expect(iso(instantIn(NY, "2026-11-02", 7 * 60 + 30))).toBe("2026-11-02T12:30:00.000Z"); // EST
    expect(iso(instantIn(NY, "2027-03-12", 7 * 60 + 30))).toBe("2027-03-12T12:30:00.000Z"); // EST
    expect(iso(instantIn(NY, "2027-03-15", 7 * 60 + 30))).toBe("2027-03-15T11:30:00.000Z"); // EDT
    expect(iso(instantIn("UTC", "2026-11-30", 21 * 60 + 52))).toBe("2026-11-30T21:52:00.000Z");
  });

  it("reads Sydney across its own clock change", () => {
    expect(clockIn(instantIn(NY, "2027-04-02", 450), SYD)).toBe("Fri 22:30"); // AEDT
    expect(clockIn(instantIn(NY, "2027-04-05", 450), SYD)).toBe("Mon 21:30"); // AEST
    expect(wall(Date.parse("2026-11-30T03:00:00Z"), NY)).toEqual({ day: "2026-11-29", weekday: 6, minute: 22 * 60 });
  });
});

describe("schedules", () => {
  it("parses fixed OnCalendar lines and refuses repeating ones", () => {
    expect(fixedOnCalendar("Mon..Fri 07:30 America/New_York")).toEqual({ zone: NY, days: [0, 1, 2, 3, 4], minutes: [450] });
    expect(fixedOnCalendar("*-*-* 19:30 America/New_York")).toEqual({ zone: NY, days: [0, 1, 2, 3, 4, 5, 6], minutes: [1170] });
    expect(fixedOnCalendar("Sat 12:00 America/New_York")?.days).toEqual([5]);
    expect(fixedOnCalendar("Mon..Fri 07..17:03/5:00 America/New_York")).toBeNull();
    expect(fixedOnCalendar("*:35:00 UTC")).toBeNull();
  });

  it("the next fire skips the weekend and follows the clock", () => {
    const routine = jobFixed(m.jobs.find((j) => j.name === "routine")!)!;
    const fri = Date.parse("2026-11-27T20:00:00Z");
    expect(iso(firesAfter(routine, fri)[0]!)).toBe("2026-11-30T12:30:00.000Z");
    const pipeline = jobFixed(m.jobs.find((j) => j.name === "pipeline-check")!)!;
    expect(pipeline.minutes).toEqual([535, 1110]);
    expect(jobFixed(m.jobs.find((j) => j.name === "dashboard")!)).toBeNull();
  });

  it("says crons and stepped calendars in words", () => {
    expect(cronWords("*/10 * * * *")).toBe("every 10 min, all day");
    expect(cronWords("* 13-21 * * 1-5")).toBe("every minute 13–21h UTC, Mon–Fri");
    expect(cronWords("*/10 11-13 * * 1-5")).toBe("every 10 min 11–13h UTC, Mon–Fri");
    expect(cronWords("0 0 1 * *")).toBe("0 0 1 * * UTC");
    expect(calendarWords("Mon..Fri *-*-* 09..16:00/2 America/New_York")).toBe("Mon–Fri every 2 min 09:00–16:59 New York");
    expect(calendarWords("*-*-* 17:40 America/New_York")).toBe("Daily 17:40 New York");
  });
});

const view = (id: string, state: FeedView["state"]): FeedView =>
  ({ id, type: "doc", name: id, short: id, state, reason: "arrived", age_min: null, late_min: null, due: null, deadline: null, for_session: null, next_due: null, misses: 0, episode: null, severity: "alert", verified: true, assumed: false, alerting: false }) as FeedView;

describe("the schedule table", () => {
  const now = new Date("2026-11-30T14:00:00Z");
  const rows = scheduleRows(m, now, { routine: { status: "ok" }, forward: { status: "failed", exit: 2 }, "paper-s": { status: "running" } }, [view("radar", "late")]);

  it("has every active job, service, routine and cron once", () => {
    const ids = rows.map((r) => r.id);
    expect(new Set(ids).size).toBe(ids.length);
    const active = m.jobs.filter((j) => j.status === "active");
    expect(rows.filter((r) => r.place === "host-job")).toHaveLength(active.length);
    expect(rows.filter((r) => r.place === "host-service")).toHaveLength(m.units.length - 1); // the alert template is not a service
    expect(rows.filter((r) => r.place === "cloud")).toHaveLength(m.routines.length);
    expect(rows.filter((r) => r.place === "site")).toHaveLength(m.site_crons.length);
    expect(ids).not.toContain("job-paper-b");
  });

  it("carries the live word: last run, running, failed, the feed watch's state", () => {
    const by = Object.fromEntries(rows.map((r) => [r.id, r]));
    expect(by["job-routine"]!.status).toMatchObject({ tone: "good" });
    expect(by["job-forward"]!.status).toMatchObject({ tone: "bad", word: "failed (exit 2)" });
    expect(by["job-paper-s"]!.status).toMatchObject({ tone: "info", pulse: true });
    expect(by["job-weekly"]!.status.word).toBe("no run recorded");
    expect(by["routine-radar-send"]!.status).toMatchObject({ tone: "warn", word: "late" });
    expect(by["routine-weekly-supervisor"]!.status.word).toBe("may not be enabled");
  });

  it("links only runbooks that exist", () => {
    const files = new Set(m.runbooks.map((r) => r.file));
    for (const r of rows) if (r.runbook) expect(files.has(r.runbook), `${r.id} → ${r.runbook}`).toBe(true);
    expect(rows.find((r) => r.id === "job-paper-s")!.runbook).toBe("gap-hunter-live.md");
  });

  it("orders each group by its New York time", () => {
    const host = groupedRows(rows).find((g) => g.place === "host-job")!.rows;
    const times = host.map((r) => r.nyMinute).filter((x): x is number => x !== null);
    expect(times).toEqual([...times].sort((a, b) => a - b));
    expect(host[0]!.name).toBe("wt-options-select"); // 06:45, the earliest fixed job
  });
});

describe("the day", () => {
  it("puts a UTC routine where it lands that day: 06:12 in winter, 07:12 in summer", () => {
    const winter = dayMarks(scheduleRows(m, new Date("2026-11-30T14:00:00Z"), {}, []), m, new Date("2026-11-30T14:00:00Z"));
    expect(winter.find((x) => x.id === "routine-radar-send")?.at).toEqual([6 * 60 + 12]);
    const june = new Date("2027-06-15T14:00:00Z");
    const summer = dayMarks(scheduleRows(m, june, {}, []), m, june);
    expect(summer.find((x) => x.id === "routine-radar-send")?.at).toEqual([7 * 60 + 12]);
    expect(summer.find((x) => x.id === "job-routine")?.at).toEqual([7 * 60 + 30]);
    expect(summer.find((x) => x.id === "routine-webull-live")?.at).toHaveLength(7);
    expect(summer.find((x) => x.id === "job-pipeline-check")?.at).toEqual([535, 1110]);
  });

  it("shows the next weekday on a weekend, and leaves Saturday jobs out", () => {
    expect(timelineDay(new Date("2026-11-28T15:00:00Z"))).toBe("2026-11-30");
    const now = new Date("2026-11-28T15:00:00Z");
    const marks = dayMarks(scheduleRows(m, now, {}, []), m, now);
    expect(marks.some((x) => x.id.startsWith("job-lab-archive-check"))).toBe(false);
    expect(marks.some((x) => x.id.startsWith("job-routine"))).toBe(true);
  });
});

describe("the system map and the headline", () => {
  const now = new Date("2026-11-30T14:00:00Z");
  const rows = scheduleRows(m, now, {}, []);

  it("draws every row once, and names no other project", () => {
    const cols = systemColumns(rows);
    const linked = cols.flatMap((c) => c.groups.flatMap((g) => g.nodes)).filter((n) => n.href).map((n) => n.href!.slice(1));
    expect(linked.sort()).toEqual(rows.map((r) => r.id).sort());
    expect(JSON.stringify(cols).toLowerCase()).not.toContain("quantdesk");
    expect(JSON.stringify(cols)).not.toMatch(/\bIEX\b/);
  });

  it("groups the host's jobs by role, each job once", () => {
    const groups = hostGroups(rows);
    expect(groups.map((g) => g.label.split(" ·")[0])).toEqual(["Trading", "Every few minutes", "Once a day", "Services"]);
    const names = groups.flatMap((g) => g.rows.map((r) => r.id));
    expect(new Set(names).size).toBe(names.length);
    expect(groups[0]!.rows.map((r) => r.name)).toContain("wt-paper-s");
    expect(groups[1]!.rows.map((r) => r.name)).toContain("wt-dashboard");
    expect(groups[2]!.rows.map((r) => r.name)).toContain("wt-news-archive");
  });

  it("leads with the worst concern, and is empty when all is well", () => {
    const base = { feeds: [], rows: [], robots: [], hostStuck: false, ciMain: null, snapshotLateMin: null };
    expect(concerns(base)).toEqual([]);
    const c = concerns({ ...base, hostStuck: true, robots: [{ robot: "Gap Hunter", tone: "bad", word: "Latched", state: "latched" }], feeds: [view("radar", "late")] });
    expect(c.map((x) => x.tone)).toEqual(["bad", "warn", "warn"]);
    expect(c[0]!.text).toBe("Gap Hunter: Latched");
  });
});
