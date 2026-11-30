import { NoSnapshot } from "@/components/no-snapshot";
import { PageHeading } from "@/components/page-heading";
import { DaySection, DecisionsSection, FreshnessSection, ScheduleSection, SystemMapSection } from "@/components/wiki/engineering";
import { LAB_PLATFORM_TOC, LabPlatform } from "@/components/wiki/lab-platform";
import { WikiLayout, type TocGroup } from "@/components/wiki/kit";
import { GatesSection, GlanceSection, hostCode, OrdersSection, STOCKS_TOC } from "@/components/wiki/stocks";
import { JOURNAL_PATHS, OPTIONS_PATHS, RADAR_PATHS } from "@/lib/desk";
import manifestJson from "@/lib/engineering.gen.json";
import { ageText, concerns, dayMarks, scheduleRows, systemColumns, type JobLast } from "@/lib/engineering-model";
import { ciOnMain, cloneState, gapHunterState } from "@/lib/engineering-state";
import type { EngineeringManifest } from "@/lib/engineering.types";
import { evaluateStamped, FEEDS } from "@/lib/feed-watch";
import { loadPageFeeds } from "@/lib/feed-watch-run";
import { requestTime } from "@/lib/now";
import { labRepos } from "@/lib/repos-github";
import { loadJournal, loadOptions, loadOptionsClone, loadRadar, loadSnapshot } from "@/lib/snapshot";

export const dynamic = "force-dynamic";
export const metadata = { title: "Engineering" };

const TOC: TocGroup[] = [STOCKS_TOC, LAB_PLATFORM_TOC];
const manifest = manifestJson as EngineeringManifest;
/** The host publishes every 5 minutes in the session and every 15 otherwise: past this its status is stale. */
const SNAPSHOT_LATE_MIN = 35;

export default async function EngineeringPage() {
  const [result, options, radar, journal, clone, repos] = await Promise.all([loadSnapshot(), loadOptions(), loadRadar(), loadJournal(), loadOptionsClone(), labRepos()]);
  const s = result.status === "ok" ? result.snapshot : null;
  const now = requestTime();
  // The feed watch's view of the same documents: the evaluator the Operations page and the alerts use.
  const stamped = await loadPageFeeds(
    { ids: FEEDS.map((f) => f.id), loaded: { [OPTIONS_PATHS.latest]: options, [JOURNAL_PATHS.latest]: journal, [RADAR_PATHS.latest]: radar } },
    now,
  );
  const feeds = evaluateStamped(stamped, now.getTime());
  const lastRuns = (s?.jobs?.last ?? {}) as Record<string, JobLast | undefined>;
  const rows = scheduleRows(manifest, now, lastRuns, feeds);
  const robots = [gapHunterState(s), cloneState(s, clone)];
  const asOf = s?.as_of ? Date.parse(s.as_of) : NaN;
  const ageMin = Number.isFinite(asOf) ? Math.floor((now.getTime() - asOf) / 60_000) : null;
  const headline = concerns({
    feeds,
    rows,
    robots,
    hostStuck: hostCode(s, now).stuck,
    ciMain: ciOnMain(s),
    snapshotLateMin: ageMin !== null && ageMin > SNAPSHOT_LATE_MIN ? ageMin : null,
  });
  // The same fallback /api/health uses: CI inlines BUILD_SHA; a Vercel git deploy has only its own variable.
  const siteSha = process.env.BUILD_SHA || process.env.VERCEL_GIT_COMMIT_SHA || null;
  return (
    <>
      <PageHeading
        title="Engineering"
        intro="How the Trading Lab works, drawn from the code that runs it: what is wired to what, whether the data is on time, what runs when, how the robots stay safe, and the platform underneath. The dots are live, and the page follows the code as it changes."
      />
      {result.status !== "ok" ? <NoSnapshot status={result.status} /> : null}
      <WikiLayout toc={TOC}>
        <GlanceSection s={s} feeds={feeds} now={now} siteSha={siteSha} clone={clone} concerns={headline} />
        <SystemMapSection columns={systemColumns(rows)} />
        <FreshnessSection views={feeds} />
        <DaySection marks={dayMarks(rows, manifest, now)} now={now} />
        <ScheduleSection rows={rows} />
        {s ? (
          <>
            <OrdersSection s={s} guards={manifest.guards} />
            <GatesSection s={s} />
          </>
        ) : null}
        <DecisionsSection m={manifest} />
        <LabPlatform s={s} repos={repos} now={now} manifest={manifest} />
      </WikiLayout>
      <p className="text-muted-foreground mt-10 text-xs">
        Site commit {siteSha ? siteSha.slice(0, 7) : "unknown"} · host status {ageMin === null ? "not received" : `${ageText(ageMin)} old`} ·{" "}
        {repos.status === "ok" ? `repositories read ${Math.max(0, Math.floor((now.getTime() - repos.at) / 60_000))} min ago` : "repositories not read"} · the
        page&apos;s facts are generated from the code by <code className="font-mono">make schema</code> and checked by CI.
      </p>
    </>
  );
}
