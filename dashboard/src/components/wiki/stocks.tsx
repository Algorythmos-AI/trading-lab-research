// The Engineering page's live tiles, the robots' safety and the research gates. The generated sections (the map, the
// feeds, the day, the schedule, the decisions) are in ./engineering.tsx.
// Software only: no spec text, setup names or decision prose (the repo is restricted); gates and decisions appear
// by id, name and status.
import { StatusBadge } from "@/components/status";
import type { Concern } from "@/lib/engineering-model";
import { ciOnMain, cloneState, gapHunterState, worstTone, type CloneDoc } from "@/lib/engineering-state";
import type { EngineeringGuard } from "@/lib/engineering.types";
import type { FeedView } from "@/lib/feed-watch";
import { describeAge } from "@/lib/freshness";
import { dayIn, num, shortDate, shortSha, SYDNEY, txt } from "@/lib/format";
import type { Tone } from "@/lib/labels";
import { entries, list, type Snapshot } from "@/lib/types";
import { currentGate, daysSince, gateTone, jobDot, jobsHealthy, TONE_VAR } from "@/lib/wiki";
import { Headline } from "./engineering";
import { Diagram, Dot, Edge, EdgeLabel, Figure, T, WikiSection, Why, Zone, type TocGroup } from "./kit";

export const STOCKS_TOC: TocGroup = {
  title: "The system",
  items: [
    { id: "glance", label: "At a glance" },
    { id: "map", label: "How it is wired" },
    { id: "feeds", label: "Is the data fresh?" },
    { id: "day", label: "A trading day" },
    { id: "schedule", label: "Everything that runs" },
    { id: "orders", label: "The robots' safety" },
    { id: "gates", label: "Research gates" },
    { id: "runbooks", label: "Runbooks and decisions" },
  ],
};

// ---- at a glance ----------------------------------------------------------------------------------------------------

const TILE_TEXT: Record<Tone, string> = { good: "text-good", warn: "text-warn", bad: "text-bad", info: "text-info", neutral: "text-foreground" };

function Tile({ label, value, sub, tone, className = "" }: { label: string; value: string; sub?: string; tone: Tone; className?: string }) {
  return (
    <li className={`bg-card grid min-w-0 gap-0.5 rounded-lg border px-3.5 py-3 ${className}`}>
      <span className="text-muted-foreground text-[0.6875rem] tracking-wider uppercase max-sm:text-xs">{label}</span>
      <span className={`text-base font-semibold ${TILE_TEXT[tone]}`}>{value}</span>
      {sub ? <span className="text-muted-foreground text-xs">{sub}</span> : null}
    </li>
  );
}

/** How the host's code stands against main: the deploy the owner may need to run. */
export function hostCode(s: Snapshot | null, now: Date): { sha: string; sub: string; tone: Tone; stuck: boolean } {
  const dep = s?.ops?.deployed;
  const behind = dep?.behind;
  const days = daysSince(dep?.committed, now);
  const day = dayIn(dep?.committed, SYDNEY);
  const from = day ? `from ${shortDate(day)}` : "date not reported";
  if (typeof behind !== "number") return { sha: shortSha(dep?.head), sub: `${from} · compare with main unavailable`, tone: "neutral", stuck: false };
  if (behind === 0) return { sha: shortSha(dep?.head), sub: `${from} · level with main`, tone: "good", stuck: false };
  // Main moves several times a day; a gap only matters once the host's code is more than a day old.
  const stuck = days !== null && days >= 1;
  return {
    sha: shortSha(dep?.head),
    sub: `${from} · main is ${num(behind)} commit${behind === 1 ? "" : "s"} ahead`,
    tone: stuck ? "warn" : "neutral",
    stuck,
  };
}

export function GlanceSection({
  s,
  feeds,
  now,
  siteSha,
  clone,
  concerns,
}: {
  s: Snapshot | null;
  feeds: readonly FeedView[];
  now: Date;
  siteSha: string | null;
  clone: CloneDoc;
  concerns: Concern[];
}) {
  const last = entries(s?.jobs?.last);
  const jobs = jobsHealthy(last.map(([, r]) => r));
  const failed = last.filter(([, r]) => jobDot(r).tone !== "good").map(([k]) => k);
  const robots = [gapHunterState(s), cloneState(s, clone)];
  const robotsOk = robots.every((r) => r.state === "entries");
  const ci = ciOnMain(s);
  const ciAt = ci?.created ? Date.parse(ci.created) : NaN;
  const ciAge = Number.isFinite(ciAt) ? Math.max(0, Math.round((now.getTime() - ciAt) / 60_000)) : null;
  const docs = feeds.filter((f) => f.type === "doc");
  const bad = docs.filter((f) => f.state === "late" || f.state === "failed");
  const fine = docs.length - bad.length;
  const feedTone: Tone = bad.some((f) => f.state === "failed") ? "bad" : bad.length ? "warn" : "good";
  const host = hostCode(s, now);
  return (
    <WikiSection
      id="glance"
      eyebrow="The system"
      title="At a glance"
      lede="Is everything that feeds this site arriving, and does anything need you? Read from the stored data on every visit."
    >
      <Headline items={concerns} />
      <ul className="grid grid-cols-2 gap-3 lg:grid-cols-3" aria-label="The lab at a glance">
        <Tile
          label="Data feeds"
          value={`${fine} of ${docs.length} on time`}
          sub={bad.length ? bad.map((f) => `${f.short}: ${f.state === "failed" ? "refused" : "late"}`).join(", ") : "every page's data arrived when it should"}
          tone={feedTone}
        />
        <Tile
          label="Host jobs"
          value={jobs.total ? `${jobs.ok} of ${jobs.total} ok` : "—"}
          sub={failed.length ? `needs a look: ${failed.join(", ")}` : "every job's last run ended well"}
          tone={jobs.tone}
        />
        <Tile label="Code on the host" value={host.sha} sub={host.sub} tone={host.tone} />
        <Tile
          label="Code on this site"
          value={siteSha ? siteSha.slice(0, 7) : "—"}
          sub="a release to main deploys the site within minutes"
          tone="neutral"
        />
        <Tile
          label="Paper robots"
          value={robotsOk ? "Entries allowed" : robots.filter((r) => r.state !== "entries").map((r) => `${r.robot}: ${r.word}`).join(" · ")}
          sub={robots.map((r) => `${r.robot}: ${r.state === "entries" ? "kill switch off, latch clear" : r.detail}`).join(" · ")}
          tone={worstTone(robots)}
        />
        <Tile
          label="Checks on main"
          value={ci ? ci.word : "—"}
          sub={ci ? `newest ci run${ciAge !== null ? `, ${describeAge(ciAge)}` : ""}` : "the host has not sent a ci run on main"}
          tone={ci ? ci.tone : "neutral"}
        />
      </ul>
      {host.stuck ? (
        <aside className="border-warn-fill bg-warn-soft max-w-prose rounded-r-md border-l-2 px-3.5 py-2.5 text-sm" aria-label="Needs you">
          <b className="text-warn font-semibold">Needs you: the host is running old code.</b> Its jobs still run commit {host.sha}{" "}
          ({host.sub.split(" · ")[0]}). The site already has everything newer, but changes to the host&apos;s own jobs wait for a deploy, and a
          release that adds or changes the host&apos;s services always waits for you. Where the owner has switched on the
          automatic deploy (ADR 0008) the host takes an ordinary release by itself within the hour; otherwise, or for a release that
          changes units, run <code className="font-mono text-xs">sudo -u wt /usr/local/bin/wt-deploy deploy</code> after 18:00 New York,
          then <code className="font-mono text-xs">sudo wt-install-units</code> (docs/runbooks/gcp-host.md).
        </aside>
      ) : null}
    </WikiSection>
  );
}

const GUARD_ROW = 17;

export function OrdersSection({ s, guards }: { s: Snapshot; guards: readonly EngineeringGuard[] }) {
  const id = "dg-orders";
  const guardH = Math.max(330, 64 + guards.length * GUARD_ROW);
  // Gap Hunter is the stocks desk's paper robot (the QQQ rule's virtual account is an archive: DEC-0069).
  const gh = gapHunterState(s);
  const kill = gh.state === "kill";
  const latched = gh.state === "latched";
  const live: Record<string, { tone: Tone; word: string }> = {
    "kill switch off": kill ? { tone: "warn", word: "kill switch is ON: entries refused" } : { tone: "good", word: "kill switch off" },
    "loss latch clear": latched ? { tone: "bad", word: "loss latch is SET: entries refused" } : { tone: "good", word: "loss latch clear" },
  };
  const states: { k: string; x: number; y: number; tone?: Tone }[] = [
    { k: "planned", x: 380, y: 52 },
    { k: "submitting", x: 560, y: 52 },
    { k: "entry working", x: 740, y: 52 },
    { k: "in position", x: 740, y: 150, tone: "good" },
    { k: "exiting", x: 560, y: 150 },
    { k: "closed", x: 380, y: 150, tone: "good" },
    { k: "aborted", x: 650, y: 248, tone: "bad" },
  ];
  return (
    <WikiSection
      id="orders"
      eyebrow="The system"
      title="The robots' safety"
      lede="Only the paper robots place orders, and only on Alpaca's paper accounts. Every order passes the pre-trade guard, read here from the code that runs it, and every plan moves through one small state machine that survives a restart."
    >
      <Figure
        caption={
          <>
            <b className="text-foreground font-medium">The guard and the plan.</b> The checks are read from src/wt/risk/pretrade.py. Starred
            ones apply to entries only; exits and stops skip them, so a risk-reducing order always gets through. Advisory checks are
            recorded but never block. The kill switch and latch dots are Gap Hunter&apos;s, live.
          </>
        }
      >
        <Diagram
          id={id}
          w={960}
          h={guardH}
          label={`Order safety. Every order passes the pre-trade guard: ${guards.map((g) => `${g.name}${g.entry_only ? " (entries only)" : ""}${g.blocking ? "" : " (advisory)"}`).join(", ")}. Kill switch ${kill ? "on" : "off"}, loss latch ${latched ? "set" : "clear"}. A plan moves planned, submitting, entry working, in position, exiting, closed; an entry that never fills is aborted.`}
        >
          <Zone x={20} y={14} w={320} h={guardH - 28} label="Pre-trade guard" />
          {guards.map((g, i) => {
            const l = live[g.name];
            const y = 50 + i * GUARD_ROW;
            return (
              <g key={g.name}>
                <Dot cx={42} cy={y - 4} tone={l?.tone ?? "neutral"} title={l?.word ?? `${g.name}: checked on every ${g.entry_only ? "entry" : "order"}${g.blocking ? "" : ", advisory"}`} r={3.5} />
                <T x={56} y={y} size={11.5} muted={!g.blocking}>
                  {`${g.name}${g.entry_only ? " *" : ""}${g.blocking ? "" : " (advisory)"}`}
                </T>
              </g>
            );
          })}
          <Edge diagram={id} d="M340 72 H380" tone="good" />
          {states.map((st) => (
            <g key={st.k}>
              <rect
                x={st.x}
                y={st.y}
                width={140}
                height={40}
                rx={20}
                style={{
                  fill: st.tone ? `color-mix(in srgb, ${TONE_VAR[st.tone]} 12%, var(--card))` : "var(--card)",
                  stroke: st.tone ? TONE_VAR[st.tone] : "var(--border)",
                }}
              />
              <T x={st.x + 70} y={st.y + 25} anchor="middle">
                {st.k}
              </T>
            </g>
          ))}
          <Edge diagram={id} d="M520 72 H560" />
          <Edge diagram={id} d="M700 72 H740" />
          <Edge diagram={id} d="M850 92 V150" tone="good" />
          <EdgeLabel x={858} y={126} anchor="start">
            first fill
          </EdgeLabel>
          <Edge diagram={id} d="M740 170 H700" />
          <Edge diagram={id} d="M560 170 H520" tone="good" />
          <Edge diagram={id} d="M630 92 C 630 190, 700 200, 712 248" tone="bad" dash />
          <Edge diagram={id} d="M770 92 C 780 190, 760 220, 742 248" tone="bad" dash />
          <EdgeLabel x={700} y={232}>
            no fill, or refused
          </EdgeLabel>
          <T x={380} y={226} muted>
            Every transition is saved, so a restart
          </T>
          <T x={380} y={241} muted>
            resumes the plan instead of re-entering.
          </T>
          <T x={380} y={290} muted>
            A server-side GTC stop rests at the broker from the first fill;
          </T>
          <T x={380} y={305} muted>
            an exit cancels it, confirms the cancel, then sells.
          </T>
        </Diagram>
      </Figure>
      <div className="flex flex-wrap gap-2">
        <StatusBadge tone={kill ? "warn" : "good"}>{kill ? "Kill switch on: entries refused" : "Kill switch off"}</StatusBadge>
        <StatusBadge tone={latched ? "bad" : "good"}>{latched ? "Loss latch set" : "Loss latch clear"}</StatusBadge>
      </div>
      <Why title="Why the broker is the source of truth.">
        Each order has its own client id, so after a timeout it is found by id rather than sent twice. Reconciliation
        protects any unprotected position and cancels this strategy&apos;s stray orders, never another&apos;s.
      </Why>
    </WikiSection>
  );
}

export function GatesSection({ s }: { s: Snapshot }) {
  const id = "dg-gates";
  const gates = list(s.overview?.gates);
  if (gates.length === 0) return null;
  const X0 = 80;
  const step = Math.min(130, 800 / Math.max(1, gates.length - 1));
  const cur = currentGate(gates);
  return (
    <WikiSection
      id="gates"
      eyebrow="Research"
      title="Research gates"
      lede="A strategy reaches real money only by clearing each gate in order. The current gate is ringed; the Research page has the evidence."
    >
      <Figure caption={<><b className="text-foreground font-medium">The gate rail.</b> Green passed, red failed, blue in progress, grey not started.</>}>
        <Diagram
          id={id}
          w={960}
          h={170}
          label={`Research gates: ${gates.map((g) => `${g.id} ${g.name} ${String(g.status ?? "").replace(/_/g, " ")}${g.progress ? ` (${g.progress})` : ""}`).join("; ")}.`}
        >
          <line x1={X0} y1={56} x2={X0 + step * (gates.length - 1)} y2={56} style={{ stroke: "var(--border)" }} strokeWidth={2} />
          {gates.map((g, i) => {
            const cx = X0 + i * step;
            const tone = gateTone(g.status);
            const isCur = cur?.id === g.id;
            return (
              <g key={`${g.id}-${i}`}>
                {isCur ? <circle cx={cx} cy={56} r={17} className="wiki-pulse" style={{ fill: "none", stroke: TONE_VAR[tone] }} strokeWidth={2} /> : null}
                <circle cx={cx} cy={56} r={11} style={{ fill: TONE_VAR[tone] }}>
                  <title>{`${g.id} ${g.name}: ${String(g.status ?? "").replace(/_/g, " ")}`}</title>
                </circle>
                <T x={cx} y={98} anchor="middle" weight={600}>
                  {txt(g.id)}
                </T>
                <T x={cx} y={116} anchor="middle" muted>
                  {txt(g.name)}
                </T>
                <T x={cx} y={134} anchor="middle" muted size={10.5}>
                  {String(g.status ?? "").replace(/_/g, " ")}
                </T>
                {g.progress ? (
                  <T x={cx} y={152} anchor="middle" size={10.5}>
                    {g.progress}
                  </T>
                ) : null}
              </g>
            );
          })}
        </Diagram>
      </Figure>
    </WikiSection>
  );
}
