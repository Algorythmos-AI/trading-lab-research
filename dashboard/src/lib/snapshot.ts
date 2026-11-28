import "server-only";
import { cache } from "react";
import { LATEST_PATH, listPaths, readText } from "./blob";
import type { CryptoSnapshot } from "./crypto.types";
import type { CalendarDoc } from "./calendar.types";
import { RADAR_RUN_STAGES, validateCalendar, validateRadarRun } from "./validate";
import {
  CALENDAR_PATHS,
  DESK_PATHS,
  JOURNAL_PATHS,
  FUNNEL_PATHS,
  LEDGER_PATHS,
  OPTIONS_CLONE_PATHS,
  OPTIONS_LIVE_PATHS,
  OPTIONS_PATHS,
  PAPER_OPTIONS_PATHS,
  GAP_HUNTER_LIVE_PATHS,
  RADAR_DESK_PATHS,
  RADAR_PATHS,
  RADAR_RUN_PATHS,
  radarRunPath,
} from "./desk";
import {
  fixtureCalendar,
  fixtureGapLive,
  fixtureOptionLot,
  fixtureOptionsClone,
  fixtureOptionsLive,
  fixturePaperOptions,
  FROZEN_NOW,
  parseFlags,
  partialOptions,
  poisonedJournal,
  poisonedOptions,
  focusOptions,
  v2Options,
  VARIANT_COOKIE,
  type VariantFlag,
} from "./fixture-variants";
import type { HftSnapshot } from "./hft.types";
import { readableJournal } from "./journal";
import type { JournalDoc } from "./journal.types";
import type { FunnelDoc } from "./funnel.types";
import type { LedgerEdition } from "./ledger.types";
import { logEvent } from "./log";
import type { OptionsClone } from "./options-clone.types";
import type { OptionsLive } from "./options-live.types";
import type { OptionsEdition } from "./options.types";
import type { PaperOptions } from "./paper-options.types";
import type { GapHunterLive } from "./gap-hunter-live.types";
import { withStoredPremarket } from "./premarket";
import { radarDates } from "./radar";
import type { RadarDeskDoc } from "./radar-desk.types";
import type { RadarRunDoc } from "./radar-run.types";
import type { RadarEdition } from "./radar.types";
import type { Snapshot } from "./types";

export type SnapshotResult =
  | {
      status: "ok";
      snapshot: Snapshot;
      etag: string | null;
      source: "fixture" | "blob";
    }
  | { status: "missing" }
  | { status: "error" };

/** Fixture mode serves the synthetic v3 test snapshot. It is refused on production deployments. */
export function fixtureMode(): boolean {
  return (
    process.env.DASHBOARD_FIXTURE === "1" &&
    process.env.VERCEL_ENV !== "production"
  );
}

/**
 * The fixture variant flags for this request, from the `fx` cookie (see fixture-variants.ts). Always empty outside
 * fixture mode, so production never reads the cookie, and empty where there is no request (a unit test).
 */
export async function fixtureFlags(): Promise<Set<VariantFlag>> {
  if (!fixtureMode()) return new Set();
  try {
    const { cookies } = await import("next/headers");
    return parseFlags((await cookies()).get(VARIANT_COOKIE)?.value);
  } catch {
    return new Set();
  }
}

async function loadFixture(): Promise<Snapshot> {
  const mod = await import("../../test/fixtures/snapshot.v3.json");
  return (mod.default ?? mod) as unknown as Snapshot;
}

/** Reads the latest snapshot. Deduplicated per request; never cached across requests. */
export const loadSnapshot = cache(async (): Promise<SnapshotResult> => {
  if (fixtureMode()) {
    return {
      status: "ok",
      snapshot: await loadFixture(),
      etag: null,
      source: "fixture",
    };
  }
  try {
    const stored = await readText(LATEST_PATH);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      logEvent("snapshot.read", { outcome: "not-an-object" });
      return { status: "error" };
    }
    return {
      status: "ok",
      snapshot: parsed as Snapshot,
      etag: stored.etag,
      source: "blob",
    };
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

/** `{snapshot, etag}` or null, for callers that only care whether a snapshot exists. */
export async function getSnapshot(): Promise<{
  snapshot: Snapshot;
  etag: string | null;
} | null> {
  const r = await loadSnapshot();
  return r.status === "ok" ? { snapshot: r.snapshot, etag: r.etag } : null;
}

export type CryptoResult =
  | { status: "ok"; snapshot: CryptoSnapshot; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/** The crypto desk's latest snapshot (ADR 0005). "missing" until the desk has published for the first time. */
export const loadCryptoSnapshot = cache(async (): Promise<CryptoResult> => {
  if (fixtureMode()) {
    const mod = await import("../../test/fixtures/crypto.v1.json");
    return {
      status: "ok",
      snapshot: (mod.default ?? mod) as unknown as CryptoSnapshot,
      source: "fixture",
    };
  }
  try {
    const stored = await readText(DESK_PATHS.crypto.latest);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      logEvent("snapshot.read", { outcome: "not-an-object", desk: "crypto" });
      return { status: "error" };
    }
    return { status: "ok", snapshot: parsed as CryptoSnapshot, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      desk: "crypto",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

export type HftResult =
  | { status: "ok"; snapshot: HftSnapshot; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * The HFT desk's latest snapshot (ADR 0006). "missing" until the desk has published for the first time. In fixture
 * mode the `empty` and `error` variants stand for that and for unreadable storage, so both states can be looked at.
 */
export const loadHftSnapshot = cache(async (): Promise<HftResult> => {
  if (fixtureMode()) {
    const flags = await fixtureFlags();
    if (flags.has("empty")) return { status: "missing" };
    if (flags.has("error")) return { status: "error" };
    const mod = await import("../../test/fixtures/hft.v1.json");
    return {
      status: "ok",
      snapshot: (mod.default ?? mod) as unknown as HftSnapshot,
      source: "fixture",
    };
  }
  try {
    const stored = await readText(DESK_PATHS.hft.latest);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      logEvent("snapshot.read", { outcome: "not-an-object", desk: "hft" });
      return { status: "error" };
    }
    return { status: "ok", snapshot: parsed as HftSnapshot, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      desk: "hft",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

export type RadarResult =
  | { status: "ok"; edition: RadarEdition; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * A pre-market radar edition: the newest one, or the one for `date` (YYYY-MM-DD). "missing" until the radar has
 * published, or when that date has no edition.
 */
export const loadRadar = cache(async (date?: string): Promise<RadarResult> => {
  if (fixtureMode()) {
    const mod = await import("../../test/fixtures/radar.v1.json");
    return {
      status: "ok",
      edition: (mod.default ?? mod) as unknown as RadarEdition,
      source: "fixture",
    };
  }
  const path =
    date && /^\d{4}-\d{2}-\d{2}$/.test(date)
      ? `${RADAR_PATHS.history}${date}.json`
      : RADAR_PATHS.latest;
  try {
    const stored = await readText(path);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      logEvent("snapshot.read", { outcome: "not-an-object", desk: "radar" });
      return { status: "error" };
    }
    return { status: "ok", edition: parsed as RadarEdition, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      desk: "radar",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

/** Edition dates on file, newest first (at most `max`). An empty list when storage cannot be listed. */
export async function listRadarDates(max = 30): Promise<string[]> {
  if (fixtureMode()) return [];
  try {
    const paths = await listPaths(RADAR_PATHS.history);
    return radarDates(
      paths.map((p) => p.pathname),
      RADAR_PATHS.history,
    ).slice(0, max);
  } catch (e) {
    logEvent("radar.list", {
      outcome: "error",
      error: e instanceof Error ? e.name : "unknown",
    });
    return [];
  }
}

export type OptionsResult =
  | { status: "ok"; edition: OptionsEdition; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * An options levels edition: the newest one, or the one built for session `date` (YYYY-MM-DD). "missing" until
 * the after-close run has published, or when that session has no edition.
 */
export const loadOptions = cache(
  async (date?: string): Promise<OptionsResult> => {
    if (fixtureMode()) {
      const flags = await fixtureFlags();
      if (flags.has("empty")) return { status: "missing" };
      if (flags.has("error")) return { status: "error" };
      const mod = await import("../../test/fixtures/options.v1.json");
      const base = (mod.default ?? mod) as unknown as OptionsEdition;
      const versioned = flags.has("v2") ? v2Options(base) : base;
      const shaped = flags.has("focus") ? focusOptions(versioned, flags.has("quotes-script")) : versioned;
      const edition = flags.has("poison")
        ? poisonedOptions(shaped)
        : flags.has("partial")
          ? partialOptions(shaped)
          : shaped;
      return { status: "ok", edition, source: "fixture" };
    }
    const path =
      date && /^\d{4}-\d{2}-\d{2}$/.test(date)
        ? `${OPTIONS_PATHS.history}${date}.json`
        : OPTIONS_PATHS.latest;
    try {
      const stored = await readText(path);
      if (!stored) return { status: "missing" };
      const parsed: unknown = JSON.parse(stored.text);
      if (
        parsed === null ||
        typeof parsed !== "object" ||
        Array.isArray(parsed)
      ) {
        logEvent("snapshot.read", {
          outcome: "not-an-object",
          desk: "options",
        });
        return { status: "error" };
      }
      const edition = parsed as OptionsEdition;
      return {
        status: "ok",
        edition: await withStoredPremarket(edition, readText, (err) =>
          logEvent("snapshot.read", { outcome: "error", desk: "options-premarket", error: err instanceof Error ? err.name : "unknown" }),
        ),
        source: "blob",
      };
    } catch (e) {
      logEvent("snapshot.read", {
        outcome: "error",
        desk: "options",
        error: e instanceof Error ? e.name : "unknown",
      });
      return { status: "error" };
    }
  },
);

export type OptionsLiveResult =
  | { status: "ok"; doc: OptionsLive; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * The time an Options page is drawn for: now, always, outside fixture mode. In fixture mode the `frozen` flag
 * stands it still, for screenshots.
 */
export async function pageTime(): Promise<Date> {
  return (await fixtureFlags()).has("frozen")
    ? new Date(FROZEN_NOW)
    : new Date();
}

/**
 * The options live document: the paper account's open option positions and open interest. "missing" until the
 * options-live job has published once.
 */
export const loadOptionsLive = cache(async (): Promise<OptionsLiveResult> => {
  if (fixtureMode()) {
    const flags = await fixtureFlags();
    if (flags.has("positions-off") || flags.has("empty") || flags.has("error"))
      return { status: "missing" };
    const mod = await import("../../test/fixtures/options.v1.json");
    return {
      status: "ok",
      doc: fixtureOptionsLive(
        (mod.default ?? mod) as unknown as OptionsEdition,
        flags.has("frozen") ? new Date(FROZEN_NOW) : new Date(),
        flags,
      ),
      source: "fixture",
    };
  }
  try {
    const stored = await readText(OPTIONS_LIVE_PATHS.latest);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      logEvent("snapshot.read", {
        outcome: "not-an-object",
        desk: "options-live",
      });
      return { status: "error" };
    }
    return { status: "ok", doc: parsed as OptionsLive, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      desk: "options-live",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

export type OptionsCloneResult =
  | { status: "ok"; doc: OptionsClone; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/** The options clone's document (DEC-0030). "missing" until the paper-o runner has published once. */
export const loadOptionsClone = cache(async (): Promise<OptionsCloneResult> => {
  if (fixtureMode()) {
    const flags = await fixtureFlags();
    if (flags.has("clone-off") || flags.has("empty"))
      return { status: "missing" };
    if (flags.has("error")) return { status: "error" };
    const mod = await import("../../test/fixtures/options-clone.v1.json");
    return {
      status: "ok",
      doc: fixtureOptionsClone(
        (mod.default ?? mod) as unknown as OptionsClone,
        flags,
      ),
      source: "fixture",
    };
  }
  try {
    const stored = await readText(OPTIONS_CLONE_PATHS.latest);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      logEvent("snapshot.read", {
        outcome: "not-an-object",
        desk: "options-clone",
      });
      return { status: "error" };
    }
    return { status: "ok", doc: parsed as OptionsClone, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      desk: "options-clone",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

export type PaperOptionsResult =
  | { status: "ok"; doc: PaperOptions; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/** The paper options history (DEC-0057). "missing" until the trading host has published it once. */
export const loadPaperOptions = cache(async (): Promise<PaperOptionsResult> => {
  if (fixtureMode()) {
    const flags = await fixtureFlags();
    if (flags.has("paper-off") || flags.has("empty")) return { status: "missing" };
    if (flags.has("error")) return { status: "error" };
    const mod = await import("../../test/fixtures/paper-options.v2.json");
    return { status: "ok", doc: fixturePaperOptions((mod.default ?? mod) as unknown as PaperOptions, flags), source: "fixture" };
  }
  try {
    const stored = await readText(PAPER_OPTIONS_PATHS.latest);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      logEvent("snapshot.read", { outcome: "not-an-object", desk: "paper-options" });
      return { status: "error" };
    }
    return { status: "ok", doc: parsed as PaperOptions, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", { outcome: "error", desk: "paper-options", error: e instanceof Error ? e.name : "unknown" });
    return { status: "error" };
  }
});

export type GapHunterLiveResult =
  | { status: "ok"; doc: GapHunterLive; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * Gap Hunter's live state (DEC-0078): the snapshot's `gap_hunter` block, every minute in session. "missing" until
 * the trading host has sent it once. In fixture mode it is the fixture snapshot's own block, so the two agree.
 */
export const loadGapHunterLive = cache(async (): Promise<GapHunterLiveResult> => {
  if (fixtureMode()) {
    const flags = await fixtureFlags();
    if (flags.has("gap-live-off") || flags.has("empty")) return { status: "missing" };
    if (flags.has("error")) return { status: "error" };
    const mod = await import("../../test/fixtures/snapshot.v3.json");
    const snap = (mod.default ?? mod) as unknown as { as_of?: string; gap_hunter?: GapHunterLive["gap_hunter"] };
    if (!snap.gap_hunter) return { status: "missing" };
    const doc: GapHunterLive = { schema: "stocksdelta/gap-hunter-live", schema_version: 1, run_id: "fixture-gap-live", as_of: snap.gap_hunter.as_of ?? snap.as_of ?? FROZEN_NOW, paper: true, gap_hunter: snap.gap_hunter };
    return { status: "ok", doc: fixtureGapLive(doc, flags), source: "fixture" };
  }
  try {
    const stored = await readText(GAP_HUNTER_LIVE_PATHS.latest);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      logEvent("snapshot.read", { outcome: "not-an-object", desk: "gap-hunter-live" });
      return { status: "error" };
    }
    return { status: "ok", doc: parsed as GapHunterLive, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", { outcome: "error", desk: "gap-hunter-live", error: e instanceof Error ? e.name : "unknown" });
    return { status: "error" };
  }
});

export type JournalResult =
  // `skipped`: the rows left out when it was read (readableJournal); absent means none.
  | { status: "ok"; doc: JournalDoc; source: "fixture" | "blob"; skipped?: number }
  | { status: "missing" }
  | { status: "error" };

/**
 * The journal with only the rows every page can read, and how many were left out. The stored journal is checked only
 * for being an object, so one row written wrong (a null trade, a piece with no closed_at) would otherwise throw in
 * every page that reads the trades. Each page that shows the journal's record says how many rows were left out.
 */
function readJournal(doc: JournalDoc, source: "fixture" | "blob"): JournalResult {
  const { doc: clean, skipped } = readableJournal(doc);
  if (skipped > 0) logEvent("snapshot.read", { outcome: "rows-skipped", desk: "journal", count: skipped });
  return { status: "ok", doc: clean, source, skipped };
}

/** The owner's trade journal. "missing" until it has been published once. */
export const loadJournal = cache(async (): Promise<JournalResult> => {
  if (fixtureMode()) {
    const flags = await fixtureFlags();
    if (flags.has("empty") || flags.has("error")) return { status: "missing" };
    const mod = await import("../../test/fixtures/journal.v1.json");
    let doc = (mod.default ?? mod) as unknown as JournalDoc;
    // `journal-option-lot`: one open QQQ call bought at the scripted morning's second step, read 5 minutes later.
    // `journal-option-stop`: the same call, one contract at $17.00, so the sample bid is under its −25% stop.
    if (flags.has("journal-option-lot") || flags.has("journal-option-stop")) {
      const opts = await import("../../test/fixtures/options.v1.json");
      const e = (opts.default ?? opts) as unknown as OptionsEdition;
      const { stepInstant } = await import("./fixture-script");
      const at = stepInstant(e.session, 2);
      const lot = fixtureOptionLot(e, new Date(), at, flags.has("journal-option-stop") ? { qty: 1, entry: 17 } : undefined);
      if (lot) doc = { ...doc, open: [...(doc.open ?? []), lot], as_of: new Date(at + 5 * 60_000).toISOString() };
    }
    // Under the stood-still clock the journal was read ten minutes earlier, as the live sync would have: a picture
    // shows a current journal, not one stamped days after the clock.
    if (flags.has("journal-poison"))
      return readJournal(poisonedJournal(doc), "fixture");
    if (flags.has("frozen"))
      return readJournal({ ...doc, as_of: new Date(Date.parse(FROZEN_NOW) - 10 * 60_000).toISOString() }, "fixture");
    return readJournal(doc, "fixture");
  }
  try {
    const stored = await readText(JOURNAL_PATHS.latest);
    if (!stored) return { status: "missing" };
    const parsed: unknown = JSON.parse(stored.text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      logEvent("snapshot.read", { outcome: "not-an-object", desk: "journal" });
      return { status: "error" };
    }
    // A trades field that is not a list is an unread journal, never an empty history: no page may read "OK to
    // trade" from it.
    if (!Array.isArray((parsed as { trades?: unknown }).trades)) {
      logEvent("snapshot.read", { outcome: "trades-not-a-list", desk: "journal" });
      return { status: "error" };
    }
    return readJournal(parsed as JournalDoc, "blob");
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      desk: "journal",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

/** Session dates with an options edition, newest first (at most `max`). Empty when storage cannot be listed. */
export async function listOptionsDates(max = 30): Promise<string[]> {
  if (fixtureMode()) return [];
  try {
    const paths = await listPaths(OPTIONS_PATHS.history);
    return radarDates(
      paths.map((p) => p.pathname),
      OPTIONS_PATHS.history,
    ).slice(0, max);
  } catch (e) {
    logEvent("options.list", {
      outcome: "error",
      error: e instanceof Error ? e.name : "unknown",
    });
    return [];
  }
}

export type LedgerResult =
  | { status: "ok"; edition: LedgerEdition; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * A focus card ledger edition: the newest scored session, or the one for `date` (YYYY-MM-DD). "missing" until the
 * ledger has published, or when that session was not scored.
 */
export const loadLedger = cache(
  async (date?: string): Promise<LedgerResult> => {
    if (fixtureMode()) {
      const flags = await fixtureFlags();
      if (flags.has("empty")) return { status: "missing" };
      if (flags.has("error")) return { status: "error" };
      const mod = await import("../../test/fixtures/ledger.v1.json");
      const edition = (mod.default ?? mod) as unknown as LedgerEdition;
      // The fixture holds one scored day; any other date asked for has none, as on the live site.
      if (date && date !== edition.session) return { status: "missing" };
      return { status: "ok", edition, source: "fixture" };
    }
    const path =
      date && /^\d{4}-\d{2}-\d{2}$/.test(date)
        ? `${LEDGER_PATHS.history}${date}.json`
        : LEDGER_PATHS.latest;
    try {
      const stored = await readText(path);
      if (!stored) return { status: "missing" };
      const parsed: unknown = JSON.parse(stored.text);
      if (
        parsed === null ||
        typeof parsed !== "object" ||
        Array.isArray(parsed)
      ) {
        logEvent("snapshot.read", { outcome: "not-an-object", desk: "ledger" });
        return { status: "error" };
      }
      return { status: "ok", edition: parsed as LedgerEdition, source: "blob" };
    } catch (e) {
      logEvent("snapshot.read", {
        outcome: "error",
        desk: "ledger",
        error: e instanceof Error ? e.name : "unknown",
      });
      return { status: "error" };
    }
  },
);

export type CalendarResult =
  | { status: "ok"; doc: CalendarDoc; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * The economic calendar (stocksdelta/calendar): the release dates the Calendar page shows. "missing" until the
 * econ-calendar job has published once. Checked against its schema again on the way out, so a stored copy that
 * no longer matches it reads as an error, never as dates.
 */
export const loadCalendar = cache(async (): Promise<CalendarResult> => {
  if (fixtureMode()) {
    const flags = await fixtureFlags();
    if (flags.has("calendar-off") || flags.has("empty"))
      return { status: "missing" };
    if (flags.has("error") || flags.has("calendar-poison"))
      return { status: "error" };
    const mod = await import("../../test/fixtures/calendar.v1.json");
    return {
      status: "ok",
      doc: fixtureCalendar(
        (mod.default ?? mod) as unknown as CalendarDoc,
        flags.has("frozen") ? new Date(FROZEN_NOW) : new Date(),
        flags,
      ),
      source: "fixture",
    };
  }
  try {
    const stored = await readText(CALENDAR_PATHS.latest);
    if (!stored) return { status: "missing" };
    const checked = validateCalendar(JSON.parse(stored.text));
    if (!checked.ok) {
      logEvent("snapshot.read", { outcome: "invalid", desk: "calendar" });
      return { status: "error" };
    }
    return { status: "ok", doc: checked.doc, source: "blob" };
  } catch (e) {
    logEvent("snapshot.read", {
      outcome: "error",
      desk: "calendar",
      error: e instanceof Error ? e.name : "unknown",
    });
    return { status: "error" };
  }
});

export type FunnelResult =
  | { status: "ok"; doc: FunnelDoc; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * The selection funnel's health document (trading-options-funnel): the newest, or the one for `date` (YYYY-MM-DD).
 * "missing" until the funnel has published.
 */
export const loadFunnel = cache(
  async (date?: string): Promise<FunnelResult> => {
    if (fixtureMode()) {
      const flags = await fixtureFlags();
      if (flags.has("empty")) return { status: "missing" };
      if (flags.has("error")) return { status: "error" };
      const mod = await import("../../test/fixtures/funnel.v1.json");
      const doc = (mod.default ?? mod) as unknown as FunnelDoc;
      if (date && date !== doc.session) return { status: "missing" };
      return { status: "ok", doc, source: "fixture" };
    }
    const path = date && /^\d{4}-\d{2}-\d{2}$/.test(date) ? `${FUNNEL_PATHS.history}${date}.json` : FUNNEL_PATHS.latest;
    try {
      const stored = await readText(path);
      if (!stored) return { status: "missing" };
      const parsed: unknown = JSON.parse(stored.text);
      if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
        logEvent("snapshot.read", { outcome: "not-an-object", desk: "funnel" });
        return { status: "error" };
      }
      return { status: "ok", doc: parsed as FunnelDoc, source: "blob" };
    } catch (e) {
      logEvent("snapshot.read", { outcome: "error", desk: "funnel", error: e instanceof Error ? e.name : "unknown" });
      return { status: "error" };
    }
  },
);

export type RadarDeskResult =
  | { status: "ok"; doc: RadarDeskDoc; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * The Radar desk file (trading-options-funnel): the newest, or the one for `date` (YYYY-MM-DD). "missing" until the
 * desk step has published, or when no file was sent for that session.
 */
export const loadRadarDesk = cache(
  async (date?: string): Promise<RadarDeskResult> => {
    if (fixtureMode()) {
      const flags = await fixtureFlags();
      if (flags.has("empty")) return { status: "missing" };
      if (flags.has("error")) return { status: "error" };
      const mod = await import("../../test/fixtures/radar-desk.v1.json");
      const doc = (mod.default ?? mod) as unknown as RadarDeskDoc;
      if (date && date !== doc.session) return { status: "missing" };
      return { status: "ok", doc, source: "fixture" };
    }
    const path = date && /^\d{4}-\d{2}-\d{2}$/.test(date) ? `${RADAR_DESK_PATHS.history}${date}.json` : RADAR_DESK_PATHS.latest;
    try {
      const stored = await readText(path);
      if (!stored) return { status: "missing" };
      const parsed: unknown = JSON.parse(stored.text);
      if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
        logEvent("snapshot.read", { outcome: "not-an-object", desk: "radar-desk" });
        return { status: "error" };
      }
      return { status: "ok", doc: parsed as RadarDeskDoc, source: "blob" };
    } catch (e) {
      logEvent("snapshot.read", { outcome: "error", desk: "radar-desk", error: e instanceof Error ? e.name : "unknown" });
      return { status: "error" };
    }
  },
);

const SESSION_RE = /^\d{4}-\d{2}-\d{2}$/;

/** A stored beacon, read defensively: the text must be a valid beacon, and of the session and stage it is filed under. */
export function parseRadarRun(text: string, session?: string, stage?: string): RadarRunDoc | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return null;
  }
  const r = validateRadarRun(parsed);
  if (!r.ok) return null;
  if ((session !== undefined && r.doc.session !== session) || (stage !== undefined && r.doc.stage !== stage)) return null;
  return r.doc;
}

async function fixtureRadarRun(): Promise<RadarRunDoc> {
  const mod = await import("../../test/fixtures/radar-run.v1.json");
  return (mod.default ?? mod) as unknown as RadarRunDoc;
}

export type RadarRunResult =
  | { status: "ok"; session: string; stages: RadarRunDoc[]; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/**
 * The Radar run of one session (YYYY-MM-DD, New York): the newest beacon of each stage that has sent one, in the
 * routine's order (build, send, evidence, desk). A stage with no beacon, or whose file cannot be read as one, is left
 * out. "missing" when no stage has one (or the session is not a date); "error" only when nothing could be read and
 * the store failed for at least one stage.
 */
export const loadRadarRun = cache(
  async (session: string): Promise<RadarRunResult> => {
    if (typeof session !== "string" || !SESSION_RE.test(session)) return { status: "missing" };
    if (fixtureMode()) {
      const flags = await fixtureFlags();
      if (flags.has("empty")) return { status: "missing" };
      if (flags.has("error")) return { status: "error" };
      const doc = await fixtureRadarRun();
      if (session !== doc.session) return { status: "missing" };
      return { status: "ok", session, stages: [doc], source: "fixture" };
    }
    let failed = false;
    const read = await Promise.all(
      RADAR_RUN_STAGES.map(async (stage) => {
        try {
          const stored = await readText(radarRunPath(session, stage));
          if (!stored) return null;
          const doc = parseRadarRun(stored.text, session, stage);
          if (!doc) logEvent("snapshot.read", { outcome: "not-a-beacon", desk: "radar-run", stage });
          return doc;
        } catch (e) {
          failed = true;
          logEvent("snapshot.read", { outcome: "error", desk: "radar-run", stage, error: e instanceof Error ? e.name : "unknown" });
          return null;
        }
      }),
    );
    const stages = read.filter((d): d is RadarRunDoc => d !== null);
    if (stages.length === 0) return failed ? { status: "error" } : { status: "missing" };
    return { status: "ok", session, stages, source: "blob" };
  },
);

export type RadarRunLatestResult =
  | { status: "ok"; doc: RadarRunDoc; source: "fixture" | "blob" }
  | { status: "missing" }
  | { status: "error" };

/** The newest Radar run beacon of any session and stage, for /api/health. "missing" until the routine has sent one. */
export const loadRadarRunLatest = cache(
  async (): Promise<RadarRunLatestResult> => {
    if (fixtureMode()) {
      const flags = await fixtureFlags();
      if (flags.has("empty")) return { status: "missing" };
      if (flags.has("error")) return { status: "error" };
      return { status: "ok", doc: await fixtureRadarRun(), source: "fixture" };
    }
    try {
      const stored = await readText(RADAR_RUN_PATHS.latest);
      if (!stored) return { status: "missing" };
      const doc = parseRadarRun(stored.text);
      if (!doc) {
        logEvent("snapshot.read", { outcome: "not-a-beacon", desk: "radar-run" });
        return { status: "error" };
      }
      return { status: "ok", doc, source: "blob" };
    } catch (e) {
      logEvent("snapshot.read", { outcome: "error", desk: "radar-run", error: e instanceof Error ? e.name : "unknown" });
      return { status: "error" };
    }
  },
);
