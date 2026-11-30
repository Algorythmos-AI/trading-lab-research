// The Lab platform: what every desk stands on. Live parts come from the snapshot (the CI runs, the host's deploy
// record) and GitHub (the repositories); names of checks and workflows come from the manifest.
import { Empty } from "@/components/empty";
import { KeyValues } from "@/components/kv";
import { Meter } from "@/components/meter";
import { StatusBadge } from "@/components/status";
import { num, shortSha, sydney, txt } from "@/lib/format";
import type { EngineeringManifest } from "@/lib/engineering.types";
import type { LabRepo, ReposView } from "@/lib/repos-github";
import { list, type Snapshot } from "@/lib/types";
import { ciLanes, diskTone, hostTone, laneTone, stampIso, TONE_VAR, type Lane } from "@/lib/wiki";
import { Diagram, Dot, Edge, EdgeLabel, Figure, Node, T, WikiPart, WikiSection, Why, Zone, type TocGroup } from "./kit";

export const LAB_PLATFORM_TOC: TocGroup = {
  title: "Lab platform",
  items: [
    { id: "ship", label: "How a change ships" },
    { id: "runs", label: "Recent check runs" },
    { id: "publish", label: "What leaves the host" },
    { id: "host", label: "The trading host" },
    { id: "repos", label: "Trading Lab repositories" },
  ],
};

/** The shared section. `s` is the stocks snapshot, or null when it is missing. */
export function LabPlatform({ s, repos, now, manifest }: { s: Snapshot | null; repos: ReposView; now: Date; manifest: EngineeringManifest }) {
  const lanes = ciLanes(s?.platform?.runs);
  return (
    <>
      <WikiPart
        id="lab-platform"
        title="Lab platform"
        intro="What the whole lab stands on: the road every change takes, what is allowed to leave the host, the machine the jobs run on, and the repositories."
      />
      <ShipSection s={s} lanes={lanes} manifest={manifest} />
      <RunsSection lanes={lanes} />
      <PublishSection />
      <HostSection s={s} />
      <ReposSection view={repos} now={now} />
    </>
  );
}

const AREA_WORD: Record<LabRepo["area"], string> = {
  research: "Research",
  stocks: "Stocks",
  options: "Options research",
  knowledge: "Knowledge",
  docs: "Docs",
  hft: "HFT",
  crypto: "Crypto",
  other: "Other",
};

function pushedWord(iso: string | null, now: Date): string {
  const t = iso ? Date.parse(iso) : NaN;
  if (!Number.isFinite(t)) return "no push recorded";
  const days = Math.floor((now.getTime() - t) / 86_400_000);
  return days <= 0 ? "pushed today" : days === 1 ? "pushed yesterday" : `pushed ${days} days ago`;
}

function ReposSection({ view, now }: { view: ReposView; now: Date }) {
  const kept = view.status === "ok" ? { repos: view.repos, at: view.at } : view.status === "unavailable" ? view.kept : null;
  return (
    <WikiSection
      id="repos"
      eyebrow="Lab platform"
      title="Trading Lab repositories"
      lede="Every repository of the lab, as GitHub lists it now: what each is for, whether it is public, and when it last moved. Read on the server; nothing here is typed by hand."
    >
      {view.status === "not-configured" ? (
        <Empty title="The repository map is not set up: the site has no GitHub read token (GITHUB_REPOS_TOKEN)" />
      ) : !kept ? (
        <Empty title="GitHub could not be read just now; the map will return on a later visit" />
      ) : (
        <>
          {view.status === "unavailable" ? (
            <p className="text-muted-foreground text-sm">GitHub could not be read just now; this is the list from {sydney(new Date(kept.at).toISOString())} Sydney.</p>
          ) : null}
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Trading Lab repositories">
            {kept.repos.map((r) => (
              <li key={r.name} className={`bg-card grid content-start gap-1.5 rounded-lg border p-3.5 ${r.archived ? "opacity-70" : ""}`}>
                <div className="flex flex-wrap items-center gap-1.5">
                  <a href={r.url} className="font-mono text-sm font-medium hover:underline" rel="noreferrer" target="_blank">
                    {r.name}
                  </a>
                  <StatusBadge tone="neutral">{r.private ? "Private" : "Public"}</StatusBadge>
                  {r.archived ? <StatusBadge tone="neutral">Archived</StatusBadge> : null}
                </div>
                <p className="text-muted-foreground text-xs">
                  {AREA_WORD[r.area]} · {pushedWord(r.pushedAt, now)}
                </p>
                {r.description ? <p className="text-sm">{r.description}</p> : null}
              </li>
            ))}
          </ul>
        </>
      )}
    </WikiSection>
  );
}

function ShipSection({ s, lanes, manifest }: { s: Snapshot | null; lanes: Lane[]; manifest: EngineeringManifest }) {
  const id = "dg-ship";
  const required = s?.platform?.required_checks;
  const checks = manifest.required_checks;
  const ciFile = manifest.workflows.find((w) => w.name === "ci");
  const release = manifest.workflows.find((w) => w.name === "release");
  const dashboard = manifest.workflows.find((w) => w.name === "dashboard");
  const ciMain = laneTone(lanes, "ci");
  const site = laneTone(lanes, "dashboard");
  const host = hostTone({ behind: s?.ops?.deployed?.behind, smoke_ok: s?.deploy?.smoke_ok });
  const autoDeploy = manifest.jobs.some((j) => j.name === "deploy-auto" && j.status === "active");
  const zoneH = 34 + checks.length * 34;
  const label = `How a change ships. A branch gets a pull request into integration; the ${ciFile?.name ?? "ci"} workflow runs the required checks (${checks.join(", ")}); it is squash-merged to integration, which deploys the staging site with test data. A release pull request from integration to main passes ${release?.jobs.join(", ") ?? "its checks"} and is merged by the owner with a merge commit. Main deploys the site through the ${dashboard?.name ?? "dashboard"} workflow, and reaches the trading host only through the gated deploy${autoDeploy ? ", which the host can run itself where the owner switched it on" : ""} (host: ${host.word}).`;
  return (
    <WikiSection
      id="ship"
      eyebrow="Lab platform"
      title="How a change ships"
      lede="Work lands on integration first and reaches production only in a release the owner merges. Then two ways out of main: the site deploys itself, the trading host only when the gate is open."
    >
      <Figure
        caption={
          <>
            <b className="text-foreground font-medium">The road every change takes.</b> The check names come from the workflows and the
            branch rules; dots show the newest run on main and the host&apos;s last deploy. The moving line is code on its way out.
          </>
        }
      >
        <Diagram id={id} w={960} h={Math.max(360, 230 + zoneH)} label={label}>
          <T x={20} y={22} caps>
            Every change
          </T>
          <Node x={20} y={34} w={140} h={56} title="Branch" sub={["from integration;", "pre-commit hooks"]} />
          <Node
            x={186}
            y={34}
            w={150}
            h={56}
            title="Pull request"
            sub={required === true ? "required checks on" : required === false ? "required checks off" : "into integration"}
            dot={
              required === true
                ? { tone: "good", title: "Required checks are on: a red check blocks the merge" }
                : required === false
                  ? { tone: "warn", title: "Required checks are off in this snapshot" }
                  : undefined
            }
          />
          <Zone x={360} y={14} w={230} h={zoneH} label={`${ciFile?.name ?? "ci"} workflow · required`} />
          <Dot cx={574} cy={30} tone={ciMain} title={`ci on main: ${lanes.find((l) => l.workflow === "ci")?.latestMain?.conclusion ?? "no run in the snapshot"}`} />
          {checks.map((c, i) => (
            <Node key={c} x={372} y={40 + i * 34} w={206} h={28} title={c} />
          ))}
          <Node x={614} y={34} w={150} h={56} title="integration" sub={["squash-merge;", "staging, test data"]} tone="info" />
          <Node x={790} y={34} w={150} h={56} title="Release PR" sub={[`${release?.jobs.join(", ") ?? "release-source"} check`, "after the US close"]} dashed />
          <Edge diagram={id} d="M160 62 H186" />
          <Edge diagram={id} d="M336 62 H360" />
          <Edge diagram={id} d="M590 62 H614" tone="good" />
          <Edge diagram={id} d="M764 62 H790" />

          <T x={20} y={zoneH + 60} caps>
            Production
          </T>
          <Node x={790} y={zoneH + 72} w={150} h={56} title="main" sub={["the owner merges,", "merge commit"]} tone="good" />
          <Edge diagram={id} d={`M865 90 V${zoneH + 72}`} />
          <Node
            x={470}
            y={zoneH + 72}
            w={200}
            h={52}
            title={`${dashboard?.name ?? "dashboard"} workflow`}
            sub="checks, build, deploy, health"
            tone="info"
            dot={{ tone: site, title: `dashboard workflow on main: ${lanes.find((l) => l.workflow === "dashboard")?.latestMain?.conclusion ?? "no run in the snapshot"}` }}
          />
          <Node x={220} y={zoneH + 72} w={200} h={52} title="Vercel · this site" sub="health reports the new commit" />
          <Node
            x={470}
            y={zoneH + 148}
            w={200}
            h={52}
            title={autoDeploy ? "wt-deploy, or deploy-auto" : "wt-deploy (gated)"}
            sub="tag, fast-forward, smoke test"
            tone="warn"
          />
          <Node x={220} y={zoneH + 148} w={200} h={52} title="Trading host" sub={host.word} dot={{ tone: host.tone, title: `Trading host: ${host.word}` }} />
          <Edge diagram={id} d={`M790 ${zoneH + 98} H670`} tone="info" flow />
          <Edge diagram={id} d={`M470 ${zoneH + 98} H420`} tone="info" flow />
          <Edge diagram={id} d={`M730 ${zoneH + 98} V${zoneH + 174} H670`} tone="warn" />
          <Edge diagram={id} d={`M470 ${zoneH + 174} H420`} tone="warn" />
          <EdgeLabel x={730} y={zoneH + 140}>
            the gate
          </EdgeLabel>
          <T x={20} y={zoneH + 230} muted>
            The site is safe to ship any time: it cannot trade. The host changes only outside the trading window, never while a job
          </T>
          <T x={20} y={zoneH + 245} muted>
            holds its lock, always with a tag to roll back to. A release that changes the host&apos;s units waits for the owner.
          </T>
        </Diagram>
      </Figure>
      <Why title="Why integration first.">
        A merge to main is a deploy: the site within minutes, the host within the hour where the automatic deploy is on. So work
        lands on integration, where it is checked against test data on staging, and goes to production together in one release
        that the owner merges after the US close (ADR 0009).
      </Why>
    </WikiSection>
  );
}

function RunsSection({ lanes }: { lanes: Lane[] }) {
  const id = "dg-runs";
  const X0 = 190;
  const STEP = 25;
  const ROW = 34;
  const max = Math.max(1, ...lanes.map((l) => l.cells.length));
  // A fixed width, so the strip keeps the same scale as the other diagrams however few runs there are.
  const W = Math.max(960, X0 + max * STEP + 20);
  const H = 44 + lanes.length * ROW + 34;
  const total = lanes.reduce((n, l) => n + l.cells.length, 0);
  const failed = lanes.reduce((n, l) => n + l.cells.filter((c) => c.tone === "bad").length, 0);
  return (
    <WikiSection
      id="runs"
      eyebrow="Lab platform"
      title="Recent check runs"
      lede="Every run the snapshot carries, one row per workflow, newest on the right. Solid squares ran on main; faint ones on a branch or pull request."
    >
      {lanes.length === 0 ? (
        <Empty title="No check runs in this snapshot" />
      ) : (
        <Figure
          caption={
            <>
              <b className="text-foreground font-medium">
                {num(total)} runs, {failed === 0 ? "none failed" : `${num(failed)} failed`}.
              </b>{" "}
              Hover a square for its workflow, branch, result and time (Sydney).
            </>
          }
        >
          <Diagram id={id} w={W} h={H} label={`Recent check runs: ${lanes.map((l) => `${l.label} ${l.cells.map((c) => c.conclusion).join(", ")}`).join("; ")}.`}>
            <T x={X0} y={24} caps>
              older
            </T>
            <T x={X0 + max * STEP - 6} y={24} caps anchor="end">
              newer
            </T>
            {lanes.map((l, i) => {
              const y = 44 + i * ROW;
              return (
                <g key={l.workflow}>
                  <T x={20} y={y + 12} weight={500}>
                    {l.label}
                  </T>
                  {l.what ? (
                    <T x={20} y={y + 26} muted size={10.5}>
                      {l.what}
                    </T>
                  ) : null}
                  {l.cells.map((c, j) => (
                    <rect
                      key={j}
                      x={X0 + j * STEP}
                      y={y}
                      width={18}
                      height={18}
                      rx={3}
                      className={c.running ? "wiki-pulse" : undefined}
                      style={{ fill: TONE_VAR[c.tone], fillOpacity: c.main ? 0.95 : 0.3, stroke: TONE_VAR[c.tone] }}
                      strokeWidth={c.main ? 0 : 1}
                    >
                      <title>{`${l.label} · ${c.branch || "unknown branch"} · ${c.conclusion} · ${sydney(c.created)}`}</title>
                    </rect>
                  ))}
                </g>
              );
            })}
            <g transform={`translate(${X0}, ${H - 16})`}>
              <rect x={0} y={-10} width={12} height={12} rx={2} style={{ fill: TONE_VAR.good }} />
              <T x={18} y={0} muted>
                main
              </T>
              <rect x={64} y={-10} width={12} height={12} rx={2} style={{ fill: TONE_VAR.good, fillOpacity: 0.3, stroke: TONE_VAR.good }} />
              <T x={82} y={0} muted>
                branch or PR
              </T>
              <rect x={170} y={-10} width={12} height={12} rx={2} style={{ fill: TONE_VAR.bad }} />
              <T x={188} y={0} muted>
                failed
              </T>
              <rect x={238} y={-10} width={12} height={12} rx={2} style={{ fill: TONE_VAR.info }} />
              <T x={256} y={0} muted>
                running
              </T>
            </g>
          </Diagram>
        </Figure>
      )}
    </WikiSection>
  );
}

function PublishSection() {
  const id = "dg-publish";
  const host = [
    { t: "collect", s: "jobs, journals, state" },
    { t: "allowlist", s: "named, typed fields only" },
    { t: "leak check", s: "8-word overlap test" },
    { t: "schema", s: "generated contract" },
    { t: "sign", s: "HMAC + timestamp" },
  ];
  const site = [
    { t: "/api/ingest", s: "signature, ±5 min" },
    { t: "validate", s: "same schema" },
    { t: "private Blob", s: "only if newer" },
    { t: "these pages", s: "read the latest" },
  ];
  return (
    <WikiSection
      id="publish"
      eyebrow="Lab platform"
      title="What leaves the host"
      lede="Everything the host sends this site is signed and checked against its schema on arrival. The status snapshot, the largest, also passes an allowlist and a leak check before it leaves."
    >
      <Figure
        caption={
          <>
            <b className="text-foreground font-medium">Default-deny publishing.</b> A field reaches these pages only if it is named in the
            allowlist; free text is also checked against the private research so none of it can leak. The site checks the
            signature and the schema again before it stores anything.
          </>
        }
      >
        <Diagram
          id={id}
          w={960}
          h={250}
          label="What leaves the host: the collector's output passes an allowlist, a leak check, the schema and an HMAC signature; the site checks the signature and the schema again, stores the snapshot in private Blob only if it is newer, and these pages read the latest one."
        >
          <T x={20} y={26} caps>
            On the host · every 5 to 15 minutes, per desk
          </T>
          {host.map((n, i) => (
            <Node key={n.t} x={20 + i * 188} y={38} w={166} h={52} title={n.t} sub={n.s} tone={i === 2 ? "bad" : i === 1 ? "warn" : undefined} />
          ))}
          {host.slice(1).map((_, i) => (
            <Edge key={i} diagram={id} d={`M${186 + i * 188} 64 H${208 + i * 188}`} tone="info" flow />
          ))}
          <T x={20} y={140} caps>
            On this site
          </T>
          {site.map((n, i) => (
            <Node key={n.t} x={208 + i * 188} y={152} w={166} h={52} title={n.t} sub={n.s} tone={i === 2 ? "info" : undefined} />
          ))}
          {site.slice(1).map((_, i) => (
            <Edge key={i} diagram={id} d={`M${374 + i * 188} 178 H${396 + i * 188}`} tone="info" flow />
          ))}
          <Edge diagram={id} d="M855 90 V120 H291 V152" tone="info" flow />
          <EdgeLabel x={560} y={116}>
            signed POST, retried, never pulled
          </EdgeLabel>
          <T x={20} y={234} muted>
            Anything unknown is dropped on the host; anything that fails a check on the site is refused and the page keeps the last good snapshot.
          </T>
        </Diagram>
      </Figure>
    </WikiSection>
  );
}

function HostSection({ s }: { s: Snapshot | null }) {
  const h = s?.ops?.host;
  const dep = s?.ops?.deployed;
  const d = s?.deploy;
  const checks = list(s?.preflight);
  const passing = checks.filter((c) => c.ok === true).length;
  const disk = diskTone(h?.disk_free_gb, h?.disk_floor_gb, h?.disk_target_gb);
  const host = hostTone({ behind: dep?.behind, smoke_ok: d?.smoke_ok });
  return (
    <WikiSection
      id="host"
      eyebrow="Lab platform"
      title="The trading host"
      lede="The machine every desk's jobs run on, as its last snapshot reported it. The Operations page has the full detail."
    >
      {!s ? (
        <Empty title="The stocks snapshot is missing, so the host has not reported" />
      ) : (
        <div className="bg-card grid gap-4 rounded-lg border p-4">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge tone={host.tone}>{host.word}</StatusBadge>
            {checks.length > 0 ? (
              <StatusBadge tone={passing === checks.length ? "good" : "warn"}>
                Preflight {passing} of {checks.length} passing
              </StatusBadge>
            ) : null}
          </div>
          <KeyValues
            items={[
              { label: "Running commit", value: shortSha(dep?.head), mono: true },
              { label: "Behind main", value: num(dep?.behind) },
              { label: "Last deploy (Sydney)", value: sydney(stampIso(d?.at)) },
              { label: "Rollback tag", value: txt(d?.rollback_tag), mono: true },
              { label: "Smoke test", value: d?.smoke_ok === true ? "passed" : d?.smoke_ok === false ? "failed" : "—" },
            ]}
          />
          <Meter
            label="Free disk (jobs refuse below the floor)"
            value={h?.disk_free_gb}
            max={h?.disk_total_gb}
            threshold={h?.disk_floor_gb}
            thresholdLabel="floor"
            tone={disk}
            valueText={`${num(h?.disk_free_gb, 1)} GB free, floor ${num(h?.disk_floor_gb, 1)} GB`}
          />
        </div>
      )}
    </WikiSection>
  );
}
