// The Engineering page's generated sections: the headline, the system map, the feeds, the day, the schedule and the
// decisions. Every name, time and link here comes from the manifest (engineering.gen.json, built from the code by
// `make schema`) or from the live documents; none is typed by hand, so the page follows the project as it changes.
import { StatusBadge } from "@/components/status";
import type { EngineeringManifest } from "@/lib/engineering.types";
import { layoutMap } from "@/lib/engineering-layout";
import { clockIn, type Concern, type DayMark, groupedRows, hhmm, type MapColumn, NY, PLACE_WORD, type ScheduleRow, SYD, timelineDay, wall } from "@/lib/engineering-model";
import type { FeedView } from "@/lib/feed-watch";
import type { Tone } from "@/lib/labels";
import { TONE_VAR } from "@/lib/wiki";
import { Diagram, Dot, Edge, EdgeLabel, Figure, T, ToneDot, WikiSection, Why, Zone } from "./kit";

const REPO_DOCS = "https://github.com/Algorythmos-AI/trading-lab-research/blob/main/docs";
const TEXT: Record<Tone, string> = { good: "text-good", warn: "text-warn", bad: "text-bad", info: "text-info", neutral: "text-foreground" };

// ---- the headline ----------------------------------------------------------------------------------------------------

export function Headline({ items }: { items: Concern[] }) {
  if (!items.length)
    return (
      <p className="border-good-fill bg-good-soft rounded-r-md border-l-2 px-3.5 py-2.5 text-sm" role="status">
        <b className="text-good font-semibold">All systems normal.</b> Every feed, job, robot and check below is where it should be.
      </p>
    );
  const [first, ...rest] = items;
  const tone = first!.tone;
  const box = tone === "bad" ? "border-bad-fill bg-bad-soft" : tone === "warn" ? "border-warn-fill bg-warn-soft" : "border-info-fill bg-info-soft";
  return (
    <div className={`rounded-r-md border-l-2 px-3.5 py-2.5 text-sm ${box}`} role="status">
      <b className={`font-semibold ${TEXT[tone]}`}>{first!.text}.</b>
      {rest.length ? (
        <span className="text-muted-foreground">
          {" "}
          Also: {rest.slice(0, 5).map((c) => c.text).join("; ")}
          {rest.length > 5 ? `; and ${rest.length - 5} more below` : ""}.
        </span>
      ) : null}
    </div>
  );
}

// ---- the system map --------------------------------------------------------------------------------------------------

// Short words: each sits in the gap between two columns.
const FLOWS = ["data, orders", "snapshot", "< editions"];
const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export function SystemMapSection({ columns }: { columns: MapColumn[] }) {
  const id = "dg-map";
  // Sources → host → site ← cloud: every arrow points at the site, none crosses a column.
  const order = ["sources", "host", "site", "cloud"].map((k) => columns.find((c) => c.id === k)!).filter(Boolean);
  const L = layoutMap(order, FLOWS);
  const count = order.reduce((n, c) => n + c.groups.reduce((m, g) => m + g.nodes.length, 0), 0);
  const label = `How the lab is wired: ${order.map((c) => `${c.title}: ${c.groups.flatMap((g) => g.nodes.map((n) => n.title)).join(", ")}`).join(". ")}.`;
  return (
    <WikiSection
      id="map"
      eyebrow="The system"
      title="How it is wired"
      lede={`Everything the lab runs, drawn from the code's own tables: ${count} boxes, each with its live state. Select a box to jump to its row in the schedule.`}
    >
      <Figure
        minWidth={880}
        caption={
          <>
            <b className="text-foreground font-medium">Sources on the left, the site in the middle, the cloud tasks on the right.</b> Every
            arrow ends at the site&apos;s one signed ingest. A dot is a box&apos;s live state: green ok, amber attention, red failed, blue
            running, grey no live record. Nothing on this page is typed by hand except the outside sources.
          </>
        }
      >
        <Diagram id={id} w={L.w} h={L.h} label={label} interactive>
          {L.columns.map((c) => (
            <g key={c.title}>
              <Zone x={c.x} y={c.y} w={c.w} h={c.h} />
              <T x={c.x + 12} y={c.y + 18} caps>
                {c.title}
              </T>
              {c.note.map((line, i) => (
                <T key={i} x={c.x + 12} y={c.y + 34 + i * 14} muted size={10.5}>
                  {line}
                </T>
              ))}
              {c.labels.map((l) => (
                <T key={`${l.text}-${l.y}`} x={l.x} y={l.y} caps size={9.5}>
                  {l.text}
                </T>
              ))}
              {c.nodes.map(({ x, y, w, h, item }) => {
                const box = (
                  <g>
                    <rect x={x} y={y} width={w} height={h} rx={6} style={{ fill: "var(--card)", stroke: "var(--border)" }} />
                    {item.dot ? <Dot cx={x + 13} cy={y + 12} tone={item.dot.tone} pulse={item.dot.pulse} title={item.dot.title} r={4} /> : null}
                    <T x={x + (item.dot ? 24 : 10)} y={y + 16} size={11.5}>
                      {clip(item.title, 28)}
                    </T>
                    <T x={x + (item.dot ? 24 : 10)} y={y + 30} muted size={10}>
                      {clip(item.sub, 34)}
                    </T>
                  </g>
                );
                return item.href ? (
                  <a key={item.id} href={item.href} className="focus-visible:outline-ring focus-visible:outline-2">
                    {box}
                  </a>
                ) : (
                  <g key={item.id}>{box}</g>
                );
              })}
            </g>
          ))}
          {L.arrows.map((a) => (
            <g key={a.label}>
              <Edge diagram={id} d={`M${a.x1} ${a.y} H${a.x2}`} tone="info" flow />
              <EdgeLabel x={(a.x1 + a.x2) / 2} y={a.y - 8}>
                {a.label}
              </EdgeLabel>
            </g>
          ))}
        </Diagram>
      </Figure>
      <Why title="Why two places do the work.">
        The trading host runs everything that touches a broker or must keep time to the second, under one job runner with a lock, a
        preflight check and a deadline. The cloud tasks do the research that needs a model and the owner&apos;s own data, and can
        never place an order. Both only ever push to this site; the site pulls from nothing it does not own.
      </Why>
    </WikiSection>
  );
}

// ---- is the data fresh -----------------------------------------------------------------------------------------------

const VIEW_WORD: Record<FeedView["state"], { tone: Tone; word: string }> = {
  on_time: { tone: "good", word: "On time" },
  waiting: { tone: "info", word: "Due now" },
  late: { tone: "warn", word: "Late" },
  failed: { tone: "bad", word: "Refused" },
  not_expected: { tone: "neutral", word: "Not due" },
  unknown: { tone: "neutral", word: "Unknown" },
};

const ageWords = (min: number | null) => (min === null ? "no copy yet" : min < 60 ? `${min} min old` : min < 2880 ? `${Math.floor(min / 60)} h old` : `${Math.floor(min / 1440)} days old`);

export function FreshnessSection({ views }: { views: readonly FeedView[] }) {
  const shown = views.filter((v) => v.type !== "refusal" || v.state === "failed");
  return (
    <WikiSection
      id="feeds"
      eyebrow="The system"
      title="Is the data fresh?"
      lede="Every document the pages are built from, judged by the feed watch: the same table and rules the Operations page and the phone alerts use, so they can never disagree."
    >
      <ul className="bg-card divide-border grid divide-y rounded-lg border" aria-label="Feeds">
        {shown.map((v) => {
          const w = VIEW_WORD[v.state];
          return (
            <li key={v.id} className="grid gap-1 px-4 py-2.5 text-sm sm:grid-cols-[minmax(0,1.4fr)_minmax(0,0.8fr)_minmax(0,1.2fr)] sm:items-center">
              <span className="flex items-center gap-2">
                <ToneDot tone={w.tone} />
                <span className="font-medium">{v.name}</span>
                {v.assumed ? <span className="text-muted-foreground text-xs">(assumed time)</span> : null}
              </span>
              <span className={TEXT[w.tone]}>{w.word}</span>
              <span className="text-muted-foreground text-xs">
                {ageWords(v.age_min)}
                {v.next_due ? ` · next ${clockIn(v.next_due, NY)} New York, ${clockIn(v.next_due, SYD)} Sydney` : ""}
              </span>
            </li>
          );
        })}
      </ul>
    </WikiSection>
  );
}

// ---- a trading day ---------------------------------------------------------------------------------------------------

const DAY_FROM = 5 * 60;
const DAY_TO = 21 * 60;

export function DaySection({ marks, now }: { marks: readonly DayMark[]; now: Date }) {
  const id = "dg-day";
  const day = timelineDay(now);
  const W = 1000;
  const left = 230;
  const right = 20;
  const rowH = 20;
  const top = 34;
  const H = top + marks.length * rowH + 30;
  const x = (min: number) => left + ((min - DAY_FROM) / (DAY_TO - DAY_FROM)) * (W - left - right);
  const nowWall = wall(now.getTime(), NY);
  const showNow = nowWall.day === day && nowWall.minute >= DAY_FROM && nowWall.minute <= DAY_TO;
  const hours = Array.from({ length: (DAY_TO - DAY_FROM) / 60 + 1 }, (_, i) => DAY_FROM + i * 60);
  const label = `A trading day in New York, ${day}: ${marks.map((m) => `${m.at.map(hhmm).join(" and ")} ${m.name}`).join(", ")}.`;
  return (
    <WikiSection
      id="day"
      eyebrow="The system"
      title="A trading day"
      lede={`Every job and task with a fixed time on ${day}, in New York time (Sydney in the schedule below). The shaded band is the cash session; a task that runs several times has a dot for each run.`}
    >
      <Figure minWidth={820} caption={<>A UTC task is drawn where it lands on this day, so the picture is right on both sides of a clock change. Jobs that repeat every few minutes are in the schedule only.</>}>
        <Diagram id={id} w={W} h={H} label={label}>
          <rect x={x(9 * 60 + 30)} y={top - 10} width={x(16 * 60) - x(9 * 60 + 30)} height={marks.length * rowH + 14} style={{ fill: "var(--muted)" }} />
          {hours.map((h) => (
            <g key={h}>
              <line x1={x(h)} x2={x(h)} y1={top - 10} y2={top + marks.length * rowH + 4} style={{ stroke: "var(--chart-grid)" }} />
              <T x={x(h)} y={top - 16} muted size={10} anchor="middle">
                {hhmm(h)}
              </T>
            </g>
          ))}
          {marks.map((m, i) => {
            const y = top + i * rowH + rowH / 2;
            return (
              <g key={m.id}>
                <T x={left - 10} y={y + 4} size={11} anchor="end">
                  {clip(m.name.replace(/^wt-/, ""), 30)}
                </T>
                {m.at.length > 1 ? (
                  <line x1={x(m.at[0]!)} x2={x(m.at[m.at.length - 1]!)} y1={y} y2={y} strokeWidth={2} style={{ stroke: `color-mix(in srgb, ${TONE_VAR[m.tone]} 35%, transparent)` }} />
                ) : null}
                {m.at.map((at) => (
                  <Dot key={at} cx={x(at)} cy={y} tone={m.tone} title={`${hhmm(at)} New York: ${m.name}`} r={4} />
                ))}
              </g>
            );
          })}
          {showNow ? (
            <g>
              <line x1={x(nowWall.minute)} x2={x(nowWall.minute)} y1={top - 10} y2={top + marks.length * rowH + 4} strokeDasharray="4 3" style={{ stroke: "var(--info-fill)" }} />
              <T x={x(nowWall.minute) + 4} y={H - 10} size={10.5}>
                now {hhmm(nowWall.minute)}
              </T>
            </g>
          ) : null}
        </Diagram>
      </Figure>
    </WikiSection>
  );
}

// ---- the schedule ----------------------------------------------------------------------------------------------------

export function ScheduleSection({ rows }: { rows: readonly ScheduleRow[] }) {
  const groups = groupedRows(rows);
  return (
    <WikiSection
      id="schedule"
      eyebrow="The system"
      title="Everything that runs, and when"
      lede={`All ${rows.length} jobs, services, cloud tasks and site crons, from the code that defines them. Next runs are when the timer fires; on a market holiday a job starts and stands down by itself.`}
    >
      {groups.map((g) => (
        <div key={g.place} className="bg-card min-w-0 overflow-x-auto rounded-lg border">
          <table className="w-full min-w-[720px] text-sm">
            <caption className="text-muted-foreground px-4 pt-3 pb-1 text-left text-[0.6875rem] tracking-wider uppercase">
              {PLACE_WORD[g.place]} · {g.rows.length}
            </caption>
            <thead>
              <tr className="text-muted-foreground border-b text-left text-xs">
                <th scope="col" className="px-4 py-2 font-medium">Name</th>
                <th scope="col" className="px-2 py-2 font-medium">When</th>
                <th scope="col" className="px-2 py-2 font-medium">Next (New York · Sydney)</th>
                <th scope="col" className="px-2 py-2 font-medium">State</th>
                <th scope="col" className="px-4 py-2 font-medium">Runbook</th>
              </tr>
            </thead>
            <tbody className="divide-border divide-y">
              {g.rows.map((r) => (
                <tr key={r.id} id={r.id} className="target:bg-info-soft scroll-mt-32 align-top">
                  <th scope="row" className="px-4 py-2 text-left font-normal">
                    <span className="font-mono text-xs font-medium">{r.name}</span>
                    {r.trading ? <span className="text-warn ml-1.5 text-[0.6875rem]">trading</span> : null}
                    <span className="text-muted-foreground block text-xs">{r.what}</span>
                  </th>
                  <td className="px-2 py-2 text-xs">
                    {r.when}
                    {r.deadline_min ? <span className="text-muted-foreground block">deadline {r.deadline_min} min</span> : null}
                  </td>
                  <td className="px-2 py-2 font-mono text-xs whitespace-nowrap">{r.next ? `${clockIn(r.next, NY)} · ${clockIn(r.next, SYD)}` : "—"}</td>
                  <td className="px-2 py-2 text-xs">
                    <span className="flex items-center gap-1.5">
                      <ToneDot tone={r.status.tone} pulse={r.status.pulse} />
                      <span className={TEXT[r.status.tone]}>{r.status.word}</span>
                    </span>
                  </td>
                  <td className="px-4 py-2 text-xs">
                    {r.runbook ? (
                      <a className="hover:underline" href={`${REPO_DOCS}/runbooks/${r.runbook}`} rel="noreferrer" target="_blank">
                        {r.runbook.replace(/\.md$/, "")}
                      </a>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </WikiSection>
  );
}

// ---- runbooks and decisions ------------------------------------------------------------------------------------------

const adrTone = (status: string): Tone => (/superseded|not used|—/.test(status) ? "neutral" : /accepted/.test(status) ? "good" : "info");

export function DecisionsSection({ m }: { m: EngineeringManifest }) {
  const groups = [...new Set(m.runbooks.map((r) => r.group))];
  return (
    <WikiSection
      id="runbooks"
      eyebrow="The system"
      title="Runbooks and decisions"
      lede={`What to open when something pages, and the ${m.adrs.length} architecture decisions the design rests on, read from the indexes in docs/. A new runbook or ADR appears here with the next release.`}
    >
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <div className="bg-card grid content-start gap-4 rounded-lg border p-4">
          {groups.map((g) => (
            <div key={g} className="grid gap-1.5">
              <p className="text-muted-foreground text-[0.6875rem] tracking-wider uppercase max-sm:text-xs">{g}</p>
              <ul className="grid gap-1.5 text-sm">
                {m.runbooks
                  .filter((r) => r.group === g)
                  .map((r) => (
                    <li key={r.file} className="grid gap-0.5">
                      <a className="font-medium hover:underline" href={`${REPO_DOCS}/runbooks/${r.file}`} rel="noreferrer" target="_blank">
                        {r.title}
                      </a>
                      <span className="text-muted-foreground text-xs">{r.when}</span>
                    </li>
                  ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="bg-card content-start rounded-lg border p-4">
          <p className="text-muted-foreground mb-2 text-[0.6875rem] tracking-wider uppercase max-sm:text-xs">Architecture decisions</p>
          <ul className="grid gap-3 text-sm">
            {m.adrs.map((a) => (
              <li key={a.id} className="grid gap-0.5">
                <span className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                  <span className="font-mono text-xs font-semibold">ADR {a.id}</span>
                  {a.file ? (
                    <a className="min-w-0 flex-1 hover:underline" href={`${REPO_DOCS}/adr/${a.file}`} rel="noreferrer" target="_blank">
                      {a.title}
                    </a>
                  ) : (
                    <span className="text-muted-foreground min-w-0 flex-1">{a.title}</span>
                  )}
                  <StatusBadge tone={adrTone(a.status)}>{a.status.split(" ")[0] ?? a.status}</StatusBadge>
                </span>
                {a.now && a.now !== "—" ? <span className="text-muted-foreground text-xs">Now: {a.now}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </WikiSection>
  );
}
