// The Trading Lab's repositories, read from GitHub on the server for the Engineering page's map. The token
// (GITHUB_REPOS_TOKEN, Vercel production only, fine-grained with Metadata read) never leaves this file: no answer
// carries it, no log line names it, the browser never sees it. One call: the organisation's repository list.
//
// Which repositories count is decided here, by name, and nowhere else: names starting `trading-`, plus `hft-lab` and
// `crypto-lab`. QuantDesk is a separate project and is excluded explicitly, even under a `trading-` name. No
// repository name is committed anywhere for this: the list is whatever GitHub answers today.
import "server-only";
import { logEvent } from "./log";

export const REPOS_ORG = "Algorythmos-AI";
const API = "https://api.github.com";
/**
 * One page of the org's repositories is about 200 KB. From a fresh instance in syd1 the first read took longer than
 * 3 s (seen 2026-12-02), so the page said "could not be read"; 8 s leaves room and still bounds the render.
 */
const TIMEOUT_MS = 8_000;
/** How long one read is shared on this instance. */
export const REPOS_TTL_MS = 10 * 60_000;
const MAX_PAGES = 5;

const INCLUDE = /^(trading-[a-z0-9-]+|hft-lab|crypto-lab)$/;
const EXCLUDE = /quantdesk/i;

/** Is this repository part of the Trading Lab? */
export function isLabRepo(name: string): boolean {
  return INCLUDE.test(name) && !EXCLUDE.test(name);
}

export interface LabRepo {
  name: string;
  private: boolean;
  archived: boolean;
  description: string | null;
  pushedAt: string | null;
  url: string;
  /** Which part of the lab it serves, for grouping: from its name and description, "other" when neither says. */
  area: "research" | "stocks" | "options" | "knowledge" | "docs" | "hft" | "crypto" | "other";
}

export type ReposView =
  | { status: "ok"; repos: LabRepo[]; at: number }
  | { status: "not-configured" }
  | { status: "unavailable"; reason: string; kept: { repos: LabRepo[]; at: number } | null };

/** The area a repository serves, by name first, then by its description. */
export function areaOf(name: string, description: string | null): LabRepo["area"] {
  const n = name.toLowerCase();
  const d = (description ?? "").toLowerCase();
  if (n === "hft-lab") return "hft";
  if (n === "crypto-lab" || /crypto|kraken/.test(n)) return "crypto";
  if (n.endsWith("-docs")) return "docs";
  if (/(^|-)kb$|knowledge|source$/.test(n) || /knowledge base|source material/.test(d)) return "knowledge";
  if (/options|focus-card|funnel/.test(n)) return "options";
  if (n === "trading-lab-research") return "research";
  if (/news|archive/.test(n)) return "research";
  if (/stock|gap|scanner|paper-trading/.test(d) || n === "trading-lab") return "stocks";
  return "other";
}

/** The repositories in a GitHub list answer that are the lab's, newest push first, then by name. */
export function labReposFrom(body: unknown): LabRepo[] {
  if (!Array.isArray(body)) return [];
  const out: LabRepo[] = [];
  for (const r of body) {
    if (r === null || typeof r !== "object") continue;
    const x = r as Record<string, unknown>;
    const name = typeof x.name === "string" ? x.name : "";
    if (!isLabRepo(name)) continue;
    const description = typeof x.description === "string" && x.description.trim() ? x.description.trim().slice(0, 240) : null;
    out.push({
      name,
      private: x.private === true || x.visibility === "private",
      archived: x.archived === true,
      description,
      pushedAt: typeof x.pushed_at === "string" ? x.pushed_at : null,
      url: `https://github.com/${REPOS_ORG}/${name}`,
      area: areaOf(name, description),
    });
  }
  const t = (s: string | null) => (s ? Date.parse(s) || 0 : 0);
  return out.sort((a, b) => Number(a.archived) - Number(b.archived) || t(b.pushedAt) - t(a.pushedAt) || a.name.localeCompare(b.name));
}

type Fetch = typeof fetch;
const g = globalThis as { __labReposKept?: { at: number; repos: LabRepo[] } | null };

/** For tests: forget the kept read. */
export function forgetRepos(): void {
  g.__labReposKept = null;
}

function token(): string | null {
  const t = process.env.GITHUB_REPOS_TOKEN;
  return t && t.trim() ? t.trim() : null;
}

/**
 * The lab's repositories. Never throws: without a token it says so; a failed read answers "unavailable" with the
 * last good list (and its time) when this instance has one.
 */
export async function labRepos(now = Date.now(), f: Fetch = fetch): Promise<ReposView> {
  const t = token();
  if (!t) return { status: "not-configured" };
  const kept = g.__labReposKept ?? null;
  if (kept && now - kept.at < REPOS_TTL_MS) return { status: "ok", repos: kept.repos, at: kept.at };
  try {
    const all: unknown[] = [];
    for (let page = 1; page <= MAX_PAGES; page++) {
      const res = await f(`${API}/orgs/${REPOS_ORG}/repos?per_page=100&type=all&sort=pushed&page=${page}`, {
        headers: {
          accept: "application/vnd.github+json",
          "x-github-api-version": "2022-11-28",
          "user-agent": "trading-lab-dashboard",
          authorization: `Bearer ${t}`,
        },
        signal: AbortSignal.timeout(TIMEOUT_MS),
        cache: "no-store",
      });
      if (!res.ok) {
        const reason = res.status === 401 ? "unauthorized" : res.status === 403 ? "forbidden" : res.status === 404 ? "not-found" : "unreachable";
        logEvent("repos.read", { outcome: reason, status: res.status });
        return { status: "unavailable", reason, kept };
      }
      const body: unknown = await res.json();
      if (!Array.isArray(body)) return { status: "unavailable", reason: "bad-answer", kept };
      all.push(...body);
      if (body.length < 100) break;
    }
    const repos = labReposFrom(all);
    g.__labReposKept = { at: now, repos };
    logEvent("repos.read", { outcome: "ok", count: repos.length });
    return { status: "ok", repos, at: now };
  } catch (e) {
    logEvent("repos.read", { outcome: "error", error: e instanceof Error ? e.name : "unknown" });
    return { status: "unavailable", reason: "unreachable", kept };
  }
}
