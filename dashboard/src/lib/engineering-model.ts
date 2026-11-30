// The Engineering page's model: everything it draws, computed from the generated manifest (engineering.gen.json, built
// by scripts/gen_engineering_manifest.py from the code's own tables) and the live documents. Pure: no I/O; the clock
// is passed in. Nothing here names a job, a time or a source by hand except the outside sources the lab reads
// (SOURCES), which no file in the repository lists as data.
//
// Times. A schedule says its own zone. Every instant is computed with Intl in that zone (both clock changes are
// right), then shown in New York and in Sydney. A "next run" is when the timer or the routine fires; it does not know
// market holidays: on a holiday a job starts and stands down by itself.
import type { EngineeringJob, EngineeringManifest, EngineeringRoutine, EngineeringUnit } from "./engineering.types";
import type { FeedView } from "./feed-watch";
import type { Tone } from "./labels";

// ---- zones ----------------------------------------------------------------------------------------------------------

export const NY = "America/New_York";
export const SYD = "Australia/Sydney";
const DAY_MS = 86_400_000;
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;

const parts = new Map<string, Intl.DateTimeFormat>();
function fmt(zone: string): Intl.DateTimeFormat {
  let f = parts.get(zone);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", weekday: "short" });
    parts.set(zone, f);
  }
  return f;
}

/** The wall clock of an instant in a zone: its date, weekday (Monday = 0) and minute of the day. */
export function wall(ms: number, zone: string): { day: string; weekday: number; minute: number } {
  const p: Record<string, string> = {};
  for (const x of fmt(zone).formatToParts(new Date(ms))) p[x.type] = x.value;
  const weekday = WEEKDAYS.indexOf(p.weekday as (typeof WEEKDAYS)[number]);
  return { day: `${p.year}-${p.month}-${p.day}`, weekday, minute: Number(p.hour) * 60 + Number(p.minute) };
}

/** The instant a wall-clock time names in a zone (a time skipped by a clock change resolves to an hour later). */
export function instantIn(zone: string, day: string, minute: number): number {
  const base = Date.parse(`${day}T00:00:00Z`) + minute * 60_000;
  let guess = base;
  for (let i = 0; i < 3; i++) {
    const w = wall(guess, zone);
    const seen = (Date.parse(`${w.day}T00:00:00Z`) + w.minute * 60_000 - base) / 60_000;
    if (seen === 0) return guess;
    guess -= seen * 60_000;
  }
  return guess;
}

export const hhmm = (minute: number) => `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;

/** "Tue 07:30" in a zone. */
export function clockIn(ms: number, zone: string): string {
  const w = wall(ms, zone);
  return `${WEEKDAYS[w.weekday]} ${hhmm(w.minute)}`;
}

// ---- schedules ------------------------------------------------------------------------------------------------------

/** A fixed-time schedule: these weekdays (Monday = 0), these minutes of the day, in this zone. */
export interface Fixed {
  zone: string;
  days: readonly number[];
  minutes: readonly number[];
}

/** Weekdays of an OnCalendar day spec ("Mon..Fri", "Sat", "Mon,Wed"); all seven for "*" or an empty spec. */
export function daysOf(spec: string | undefined): number[] {
  if (!spec || spec === "*") return [0, 1, 2, 3, 4, 5, 6];
  const out = new Set<number>();
  for (const part of spec.split(",")) {
    const [a, b] = part.split("..");
    const ia = WEEKDAYS.indexOf(a as (typeof WEEKDAYS)[number]);
    const ib = b === undefined ? ia : WEEKDAYS.indexOf(b as (typeof WEEKDAYS)[number]);
    if (ia < 0 || ib < 0) return [];
    for (let d = ia; d <= ib; d++) out.add(d);
  }
  return [...out].sort((x, y) => x - y);
}

const ZONES = new Set([NY, "UTC", SYD]);
const TIME = /^(\d{1,2}):(\d{2})(?::\d{2})?$/;

/**
 * A systemd OnCalendar line as a fixed schedule, when it is one: "[days] [*-*-*] HH:MM[:SS] Zone". Null for a
 * repeating one ("07..17:03/5:00", "*:35:00"): those are described in words instead.
 */
export function fixedOnCalendar(spec: string): Fixed | null {
  const words = spec.trim().split(/\s+/);
  const zone = ZONES.has(words[words.length - 1]!) ? words.pop()! : "UTC";
  const time = words.pop();
  const m = time ? TIME.exec(time) : null;
  if (!m) return null;
  const rest = words.filter((w) => w !== "*-*-*");
  if (rest.length > 1) return null;
  const days = daysOf(rest[0]);
  if (!days.length) return null;
  return { zone, days, minutes: [Number(m[1]) * 60 + Number(m[2])] };
}

/** The fixed schedule of a host job: its `et`, or calendars that are all fixed times in one zone. */
export function jobFixed(j: EngineeringJob): Fixed | null {
  if (j.et) return fixedOnCalendar(`${j.et} ${NY}`);
  const fixed = j.calendars.map(fixedOnCalendar);
  if (!fixed.length || fixed.some((f) => f === null)) return null;
  const all = fixed as Fixed[];
  if (new Set(all.map((f) => `${f.zone}|${f.days.join()}`)).size !== 1) return null;
  return { zone: all[0]!.zone, days: all[0]!.days, minutes: [...new Set(all.flatMap((f) => f.minutes))].sort((a, b) => a - b) };
}

export function routineFixed(r: EngineeringRoutine): Fixed | null {
  if (!r.times.length) return null;
  const days = daysOf(r.days);
  if (!days.length) return null;
  return { zone: r.zone, days, minutes: r.times.map((t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))) };
}

export function unitFixed(u: EngineeringUnit): Fixed | null {
  if (!u.on_calendar.length) return null;
  const all = u.on_calendar.map(fixedOnCalendar);
  return all.length === 1 ? all[0]! : null;
}

/** The fire times of a fixed schedule strictly after `fromMs`, for up to `days` days, in order. */
export function firesAfter(f: Fixed, fromMs: number, days = 8): number[] {
  const out: number[] = [];
  const start = wall(fromMs, f.zone).day;
  for (let i = 0; i <= days; i++) {
    const day = new Date(Date.parse(`${start}T00:00:00Z`) + i * DAY_MS).toISOString().slice(0, 10);
    const weekday = (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7;
    if (!f.days.includes(weekday)) continue;
    for (const m of f.minutes) {
      const t = instantIn(f.zone, day, m);
      if (t > fromMs) out.push(t);
    }
  }
  return out.sort((a, b) => a - b);
}

const dayWords = (days: readonly number[]) => {
  if (days.length === 7) return "Daily";
  if (days.join() === "0,1,2,3,4") return "Mon–Fri";
  if (days.length === 1) return WEEKDAYS[days[0]!]!;
  return days.map((d) => WEEKDAYS[d]).join(", ");
};

/** "Mon–Fri 07:30 New York" from a fixed schedule. */
export function fixedWords(f: Fixed): string {
  const zone = f.zone === NY ? "New York" : f.zone === SYD ? "Sydney" : "UTC";
  const times = f.minutes.length > 4 ? `${hhmm(f.minutes[0]!)} to ${hhmm(f.minutes[f.minutes.length - 1]!)}, ${f.minutes.length} runs` : f.minutes.map(hhmm).join(", ");
  return `${dayWords(f.days)} ${times} ${zone}`;
}

const ZONE_WORD = (z: string) => (z === NY ? "New York" : z === SYD ? "Sydney" : "UTC");

/** One OnCalendar line in words: a fixed time, or "every 2 min 09:00–16:59 New York" for a stepped hour range. */
export function calendarWords(spec: string): string {
  const fixed = fixedOnCalendar(spec);
  if (fixed) return fixedWords(fixed);
  const words = spec.trim().split(/\s+/).filter((w) => w !== "*-*-*");
  const zone = ZONES.has(words[words.length - 1]!) ? words.pop()! : "UTC";
  const time = words.pop() ?? "";
  const days = words.length ? dayWords(daysOf(words[0])) + " " : "";
  const range = /^(\d\d)\.\.(\d\d):(\d\d)\/(\d+)(?::\d\d)?$/.exec(time);
  if (range) return `${days}every ${range[4]} min ${range[1]}:${range[3]}–${range[2]}:59 ${ZONE_WORD(zone)}`;
  const hourly = /^\*:(\d\d)(?::\d\d)?$/.exec(time);
  if (hourly) return `${days}hourly at :${hourly[1]} ${ZONE_WORD(zone)}`.trim();
  return spec;
}

/** A five-field cron (Vercel's, UTC) in words. Unknown shapes are returned as written. */
export function cronWords(expr: string): string {
  const f = expr.trim().split(/\s+/);
  if (f.length !== 5) return expr;
  const [min, hour, dom, mon, dow] = f as [string, string, string, string, string];
  if (dom !== "*" || mon !== "*") return `${expr} UTC`;
  const every = /^\*\/(\d+)$/.exec(min);
  const rate = min === "*" ? "every minute" : every ? `every ${every[1]} min` : /^\d+$/.test(min) ? `at :${min.padStart(2, "0")}` : null;
  if (!rate) return `${expr} UTC`;
  const hours = hour === "*" ? "" : /^\d+-\d+$/.test(hour) ? ` ${hour.replace("-", "–")}h UTC` : /^\d+$/.test(hour) ? ` at ${hour}h UTC` : null;
  if (hours === null) return `${expr} UTC`;
  const days = dow === "*" ? "" : dow === "1-5" ? ", Mon–Fri" : null;
  if (days === null) return `${expr} UTC`;
  return `${rate}${hours}${days}${hour === "*" && !days ? ", all day" : ""}`;
}

// ---- the schedule table ---------------------------------------------------------------------------------------------

export type Place = "host-job" | "host-service" | "cloud" | "site";

export interface ScheduleRow {
  id: string;
  place: Place;
  name: string;
  /** What it does, in the source's own words. */
  what: string;
  desk: string;
  /** The schedule in words, in its own zone. */
  when: string;
  /** Next fire (ms), when it has fixed times. */
  next: number | null;
  /** First fire time in New York, minute of the day (for ordering and the day timeline). */
  nyMinute: number | null;
  /** The live word and tone: the job's last run, the feed watch's state, "no live record". */
  status: { tone: Tone; word: string; pulse?: boolean };
  deadline_min: number | null;
  runbook: string | null;
  trading: boolean;
}

export interface JobLast {
  status?: string | null;
  exit?: number | null;
  ended?: string | null;
}

function jobStatus(last: JobLast | undefined): ScheduleRow["status"] {
  if (!last) return { tone: "neutral", word: "no run recorded" };
  const s = String(last.status ?? "").toLowerCase();
  if (s === "running") return { tone: "info", word: "running now", pulse: true };
  if (s === "ok" || s === "success") return { tone: "good", word: "last run ok" };
  if (s === "refused") return { tone: "warn", word: "refused (preflight)" };
  if (s === "timeout") return { tone: "warn", word: "hit its deadline" };
  if (s === "failed" || s === "error") return { tone: "bad", word: `failed${last.exit != null ? ` (exit ${last.exit})` : ""}` };
  return { tone: "neutral", word: s || "unknown" };
}

const FEED_WORD: Record<FeedView["state"], { tone: Tone; word: string }> = {
  on_time: { tone: "good", word: "arrived on time" },
  waiting: { tone: "info", word: "due now" },
  late: { tone: "warn", word: "late" },
  failed: { tone: "bad", word: "refused" },
  not_expected: { tone: "neutral", word: "not due" },
  unknown: { tone: "neutral", word: "unknown" },
};

/** The runbook each row points to, by name: from the manifest's runbook index, when a file is about it. */
const RUNBOOK_FOR: Record<string, string> = {
  "paper-s": "gap-hunter-live.md",
  "gap-hunter-publish": "gap-hunter-live.md",
  "paper-o": "options-clone.md",
  "options-review": "options-clone.md",
  "options-live": "options-positions.md",
  "lab-tape": "lab-tape.md",
  "lab-archive-check": "lab-tape.md",
  "options-select": "options-select.md",
  "news-archive": "news-archive.md",
  dashboard: "dashboard-late.md",
  "deploy-auto": "gcp-host.md",
  "deploy-notify": "gcp-host.md",
  "wt-backup": "backups-and-lease.md",
  "wt-restore-test": "backups-and-lease.md",
  "wt-webull-pull": "webull-readonly.md",
  "wt-webull-publish": "webull-readonly.md",
  "wt-secrets": "secret-rotation.md",
  "wt-tunnel": "gcp-host.md",
  "wt-alert@": "dead-man-switches.md",
  "wt-boot-reconcile": "gcp-host.md",
};

export function scheduleRows(m: EngineeringManifest, now: Date, lastRuns: Record<string, JobLast | undefined>, feeds: readonly FeedView[]): ScheduleRow[] {
  const nowMs = now.getTime();
  const runbooks = new Set(m.runbooks.map((r) => r.file));
  const book = (key: string, fallback: string | null) => {
    const f = RUNBOOK_FOR[key] ?? fallback;
    return f && runbooks.has(f) ? f : null;
  };
  const nyMinuteOf = (f: Fixed | null) => {
    if (!f) return null;
    const next = firesAfter(f, nowMs - DAY_MS, 9)[0];
    return next === undefined ? null : wall(next, NY).minute;
  };
  const rows: ScheduleRow[] = [];
  for (const j of m.jobs.filter((x) => x.status === "active")) {
    const f = jobFixed(j);
    rows.push({
      id: `job-${j.name}`,
      place: "host-job",
      name: j.unit,
      what: j.what,
      desk: j.desk,
      when: f ? fixedWords(f) : j.cadence,
      next: f ? (firesAfter(f, nowMs)[0] ?? null) : null,
      nyMinute: nyMinuteOf(f),
      status: jobStatus(lastRuns[j.name]),
      deadline_min: j.deadline_min,
      runbook: book(j.name, null),
      trading: j.trading,
    });
  }
  for (const u of m.units.filter((x) => x.unit !== "wt-alert@")) {
    const f = unitFixed(u);
    const when = f
      ? fixedWords(f)
      : u.on_calendar.length
        ? u.on_calendar.map(calendarWords).join("; ")
        : u.on_success
          ? `after each ${u.on_success.replace(/\.service$/, "")} run`
          : u.on_boot
            ? "at boot"
            : "always on";
    rows.push({
      id: `unit-${u.unit}`,
      place: "host-service",
      name: u.unit,
      what: u.description,
      desk: "ops",
      when,
      next: f ? (firesAfter(f, nowMs)[0] ?? null) : null,
      nyMinute: nyMinuteOf(f),
      status: { tone: "neutral", word: "not in the snapshot" },
      deadline_min: null,
      runbook: book(u.unit, null),
      trading: false,
    });
  }
  const byFeed = new Map(feeds.map((v) => [v.id, v]));
  for (const r of m.routines) {
    const f = routineFixed(r);
    const v = r.feed ? byFeed.get(r.feed) : undefined;
    const status = r.status !== "active" ? { tone: "neutral" as Tone, word: r.status === "unknown" ? "may not be enabled" : r.status } : v ? FEED_WORD[v.state] : { tone: "neutral" as Tone, word: "no live record" };
    rows.push({
      id: `routine-${r.id}`,
      place: "cloud",
      name: r.name,
      what: r.writes,
      desk: r.kind?.startsWith("options") || r.kind === "ledger" || r.kind === "funnel" || r.kind === "radar-desk" ? "options" : r.kind === "journal" ? "trades" : r.kind?.startsWith("radar") ? "radar" : "ops",
      when: f ? fixedWords(f) + (r.verified ? "" : " (assumed)") : "times not recorded",
      next: f ? (firesAfter(f, nowMs)[0] ?? null) : null,
      nyMinute: nyMinuteOf(f),
      status,
      deadline_min: null,
      runbook: book(r.id, "cloud-routines.md"),
      trading: false,
    });
  }
  for (const c of m.site_crons) {
    const name = c.path.replace(/^\/api\/cron\//, "");
    rows.push({
      id: `cron-${name}`,
      place: "site",
      name: `${name} (Vercel cron)`,
      what: c.path,
      desk: "ops",
      when: cronWords(c.schedule),
      next: null,
      nyMinute: null,
      status: { tone: "neutral", word: "no live record" },
      deadline_min: null,
      runbook: book(name, name === "watchdog" ? "dashboard-late.md" : null),
      trading: false,
    });
  }
  return rows;
}

export const PLACE_WORD: Record<Place, string> = {
  "host-job": "Trading host · jobs",
  "host-service": "Trading host · services",
  cloud: "Scheduled tasks · Claude, in the cloud",
  site: "This site · Vercel",
};

/** Rows grouped by place, each group by its first New York time (rows without one last, by name). */
export function groupedRows(rows: readonly ScheduleRow[]): { place: Place; rows: ScheduleRow[] }[] {
  const order: Place[] = ["host-job", "host-service", "cloud", "site"];
  return order
    .map((place) => ({
      place,
      rows: rows
        .filter((r) => r.place === place)
        .sort((a, b) => (a.nyMinute ?? 1e9) - (b.nyMinute ?? 1e9) || a.name.localeCompare(b.name)),
    }))
    .filter((g) => g.rows.length);
}

// ---- the day ---------------------------------------------------------------------------------------------------------

export interface DayMark {
  id: string;
  name: string;
  desk: string;
  /** Minutes of the New York day it runs at, in order. */
  at: number[];
  tone: Tone;
}

/** The New York weekday the timeline shows: today, or the next weekday when today is a weekend. */
export function timelineDay(now: Date): string {
  let ms = now.getTime();
  for (let i = 0; i < 4; i++) {
    const w = wall(ms, NY);
    if (w.weekday < 5) return w.day;
    ms += DAY_MS;
  }
  return wall(now.getTime(), NY).day;
}

/**
 * The fixed-time runs of one New York weekday (`timelineDay`), in New York minutes, inside [from, to]. A UTC schedule
 * lands where it lands that day, so both clock changes are right. Interval jobs are in the table only.
 */
export function dayMarks(rows: readonly ScheduleRow[], m: EngineeringManifest, now: Date, from = 5 * 60, to = 21 * 60): DayMark[] {
  const day = timelineDay(now);
  const start = instantIn(NY, day, 0) - 1;
  const jobs = new Map(m.jobs.map((j) => [`job-${j.name}`, j]));
  const routines = new Map(m.routines.map((r) => [`routine-${r.id}`, r]));
  const out: DayMark[] = [];
  for (const r of rows) {
    const j = jobs.get(r.id);
    const rt = routines.get(r.id);
    const f = j ? jobFixed(j) : rt ? routineFixed(rt) : null;
    if (!f) continue;
    const at = firesAfter(f, start, 2)
      .map((t) => wall(t, NY))
      .filter((w) => w.day === day && w.minute >= from && w.minute <= to)
      .map((w) => w.minute);
    if (at.length) out.push({ id: r.id, name: r.name, desk: r.desk, at, tone: r.status.tone });
  }
  return out.sort((a, b) => a.at[0]! - b.at[0]! || a.name.localeCompare(b.name));
}

// ---- the system map --------------------------------------------------------------------------------------------------

export interface MapNode {
  id: string;
  title: string;
  sub: string;
  /** The schedule table row it links to, or null. */
  href: string | null;
  dot?: { tone: Tone; title: string; pulse?: boolean };
}

export interface MapGroup {
  label: string;
  nodes: MapNode[];
}

export interface MapColumn {
  id: string;
  title: string;
  note: string;
  groups: MapGroup[];
}

/**
 * The outside sources the lab reads. The one hand-written list on the page: no file in the repository holds the
 * sources as data. Paper or read only, every one (AGENTS.md rule 1).
 */
export const SOURCES: readonly MapNode[] = [
  { id: "src-alpaca-data", title: "Alpaca market data", sub: "SIP stock bars and quotes, OPRA options", href: null },
  { id: "src-alpaca-paper", title: "Alpaca paper accounts", sub: "Gap Hunter, Options clone: paper orders", href: null },
  { id: "src-ibkr", title: "IBKR", sub: "bars and implied vol, read only", href: null },
  { id: "src-webull", title: "Webull Australia", sub: "your trades, read only", href: null },
  { id: "src-public", title: "Public data", sub: "news, SEC EDGAR, FRED, Fed, BLS, BEA", href: null },
];

const DESK_WORD: Record<string, string> = { stocks: "Stocks desk", options: "Options desk", ops: "Operations", trades: "Trades", radar: "Radar" };

/**
 * The host's boxes by role, not by desk: the trading jobs (the deploy gate waits for them), the jobs that repeat every
 * few minutes (publishers and upkeep), the once-a-day research and data jobs, then the static services.
 */
export function hostGroups(rows: readonly ScheduleRow[]): { label: string; rows: ScheduleRow[] }[] {
  const jobs = groupedRows(rows).find((g) => g.place === "host-job")?.rows ?? [];
  const services = groupedRows(rows).find((g) => g.place === "host-service")?.rows ?? [];
  return [
    { label: "Trading · the deploy gate waits for these", rows: jobs.filter((r) => r.trading) },
    { label: "Every few minutes · publishers, upkeep", rows: jobs.filter((r) => !r.trading && r.nyMinute === null) },
    { label: "Once a day · research and data", rows: jobs.filter((r) => !r.trading && r.nyMinute !== null) },
    { label: "Services", rows: services },
  ].filter((g) => g.rows.length);
}

export function systemColumns(rows: readonly ScheduleRow[]): MapColumn[] {
  const node = (r: ScheduleRow): MapNode => ({
    id: r.id,
    title: r.name.replace(/^wt-/, ""),
    sub: r.when.length > 40 ? `${r.when.slice(0, 38)}…` : r.when,
    href: `#${r.id}`,
    dot: { tone: r.status.tone, title: `${r.name}: ${r.status.word}`, pulse: r.status.pulse },
  });
  const group = (place: Place, label: (desk: string) => string) => {
    const byDesk = new Map<string, MapNode[]>();
    for (const g of groupedRows(rows)) {
      if (g.place !== place) continue;
      for (const r of g.rows) byDesk.set(r.desk, [...(byDesk.get(r.desk) ?? []), node(r)]);
    }
    return [...byDesk.entries()].map(([desk, nodes]) => ({ label: label(desk), nodes }));
  };
  return [
    { id: "sources", title: "Sources", note: "paper or read only: no real order is placed from here", groups: [{ label: "Outside the lab", nodes: [...SOURCES] }] },
    {
      id: "host",
      title: "Trading host · cloud VM",
      note: "systemd timers start each job through the job runner: lock, preflight, deadline",
      groups: hostGroups(rows).map((g) => ({ label: g.label, nodes: g.rows.map(node) })),
    },
    { id: "cloud", title: "Scheduled tasks · cloud", note: "Claude routines and other repositories' senders; none can place an order", groups: group("cloud", (d) => DESK_WORD[d] ?? d) },
    {
      id: "site",
      title: "This site · Vercel",
      note: "one signed ingest; every document checked against its schema",
      groups: [
        { label: "Crons", nodes: rows.filter((r) => r.place === "site").map(node) },
        { label: "Alerts", nodes: [{ id: "phone", title: "Your phone", sub: "ntfy alerts, healthchecks.io", href: null }] },
      ],
    },
  ];
}

/** An age in minutes as people say it: "12 min", "5 hours", "61 days". */
export function ageText(min: number): string {
  if (min < 120) return `${Math.max(0, Math.floor(min))} min`;
  if (min < 2880) return `${Math.floor(min / 60)} hours`;
  return `${Math.floor(min / 1440)} days`;
}

// ---- the headline ----------------------------------------------------------------------------------------------------

export interface Concern {
  tone: Tone;
  text: string;
}

/** The single most urgent thing, then the rest: what the page leads with. Empty when all is well. */
export function concerns(input: {
  feeds: readonly FeedView[];
  rows: readonly ScheduleRow[];
  robots: readonly { robot: string; tone: Tone; word: string; state: string }[];
  hostStuck: boolean;
  ciMain: { tone: Tone; word: string } | null;
  snapshotLateMin: number | null;
}): Concern[] {
  const out: Concern[] = [];
  if (input.snapshotLateMin !== null) {
    const age = ageText(input.snapshotLateMin);
    out.push({ tone: "bad", text: `The host's status is ${age} old: the publisher may be down` });
  }
  for (const r of input.robots) if (r.tone === "bad" || r.tone === "warn") out.push({ tone: r.tone, text: `${r.robot}: ${r.word}` });
  for (const r of input.rows) if (r.place === "host-job" && r.status.tone === "bad") out.push({ tone: "bad", text: `${r.name}: ${r.status.word}` });
  for (const v of input.feeds) if (v.type === "doc" && (v.state === "late" || v.state === "failed")) out.push({ tone: v.state === "failed" ? "bad" : "warn", text: `${v.name}: ${v.state === "failed" ? "refused" : "late"}` });
  if (input.ciMain?.tone === "bad") out.push({ tone: "bad", text: `ci on main: ${input.ciMain.word}` });
  if (input.hostStuck) out.push({ tone: "warn", text: "The host is running old code: a release waits for a deploy" });
  const rank: Record<Tone, number> = { bad: 0, warn: 1, info: 2, neutral: 3, good: 4 };
  return out.sort((a, b) => rank[a.tone] - rank[b.tone]);
}
