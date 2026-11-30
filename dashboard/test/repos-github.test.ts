// The Trading Lab repository map (repos-github.ts). Synthetic names only: no private repository name is committed.
import { afterEach, describe, expect, it, vi } from "vitest";
import { areaOf, forgetRepos, isLabRepo, labRepos, labReposFrom, REPOS_TTL_MS } from "@/lib/repos-github";

const gh = (name: string, o: Record<string, unknown> = {}) => ({ name, private: false, archived: false, description: null, pushed_at: "2026-11-01T00:00:00Z", ...o });

describe("which repositories are the lab's", () => {
  it("takes trading-*, hft-lab and crypto-lab, and never QuantDesk", () => {
    for (const n of ["trading-lab-research", "trading-example-a", "hft-lab", "crypto-lab"]) expect(isLabRepo(n), n).toBe(true);
    for (const n of ["quantdesk-core", "trading-quantdesk-x", "Trading-lab", "hft-lab-2", "other", "trading-"]) expect(isLabRepo(n), n).toBe(false);
  });

  it("groups by area from the name, then the description", () => {
    expect(areaOf("hft-lab", null)).toBe("hft");
    expect(areaOf("crypto-lab", null)).toBe("crypto");
    expect(areaOf("trading-example-docs", null)).toBe("docs");
    expect(areaOf("trading-example-kb", null)).toBe("knowledge");
    expect(areaOf("trading-example-options-x", null)).toBe("options");
    expect(areaOf("trading-lab-research", null)).toBe("research");
    expect(areaOf("trading-example-b", "a gap scanner")).toBe("stocks");
    expect(areaOf("trading-example-c", null)).toBe("other");
  });

  it("keeps the lab's, live before archived, newest push first", () => {
    const repos = labReposFrom([
      gh("quantdesk-api"),
      gh("trading-example-old", { archived: true, pushed_at: "2026-11-29T00:00:00Z" }),
      gh("trading-example-a", { pushed_at: "2026-11-02T00:00:00Z", visibility: "private" }),
      gh("trading-example-b", { pushed_at: "2026-11-03T00:00:00Z", description: "  words  " }),
      null,
      { name: 3 },
    ]);
    expect(repos.map((r) => r.name)).toEqual(["trading-example-b", "trading-example-a", "trading-example-old"]);
    expect(repos[1]!.private).toBe(true);
    expect(repos[0]!.description).toBe("words");
    expect(repos[0]!.url).toBe("https://github.com/Algorythmos-AI/trading-example-b");
    expect(labReposFrom({})).toEqual([]);
  });
});

describe("reading GitHub", () => {
  afterEach(() => {
    forgetRepos();
    vi.unstubAllEnvs();
  });

  const answer = (body: unknown, status = 200) =>
    vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }));

  it("says not configured without a token, and calls nothing", async () => {
    vi.stubEnv("GITHUB_REPOS_TOKEN", "");
    const f = answer([]);
    expect(await labRepos(0, f as unknown as typeof fetch)).toEqual({ status: "not-configured" });
    expect(f).not.toHaveBeenCalled();
  });

  it("reads, keeps the list for the TTL, and serves the kept list when a later read fails", async () => {
    vi.stubEnv("GITHUB_REPOS_TOKEN", "t");
    const ok = answer([gh("trading-example-a"), gh("quantdesk-core")]);
    const first = await labRepos(1_000, ok as unknown as typeof fetch);
    expect(first).toMatchObject({ status: "ok", at: 1_000 });
    expect(first.status === "ok" && first.repos.map((r) => r.name)).toEqual(["trading-example-a"]);
    const init = (ok.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect((init.headers as Record<string, string>).authorization).toBe("Bearer t");
    expect(await labRepos(2_000, answer([], 500) as unknown as typeof fetch)).toMatchObject({ status: "ok", at: 1_000 });
    const late = await labRepos(1_000 + REPOS_TTL_MS + 1, answer({}, 401) as unknown as typeof fetch);
    expect(late).toMatchObject({ status: "unavailable", reason: "unauthorized" });
    expect(late.status === "unavailable" && late.kept?.repos.length).toBe(1);
  });

  it("follows pages and never throws on a network fault", async () => {
    vi.stubEnv("GITHUB_REPOS_TOKEN", "t");
    const page1 = Array.from({ length: 100 }, (_, i) => gh(`other-${i}`));
    const f = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(page1)))
      .mockResolvedValueOnce(new Response(JSON.stringify([gh("trading-example-z")])));
    const v = await labRepos(0, f as unknown as typeof fetch);
    expect(f).toHaveBeenCalledTimes(2);
    expect(v.status === "ok" && v.repos.map((r) => r.name)).toEqual(["trading-example-z"]);
    forgetRepos();
    const boom = vi.fn(async () => {
      throw new TypeError("network");
    });
    expect(await labRepos(0, boom as unknown as typeof fetch)).toMatchObject({ status: "unavailable", reason: "unreachable", kept: null });
  });
});
