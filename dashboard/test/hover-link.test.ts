// The header's links prefetch on intent only (audit 2026-12-01, F4): AutoRefresh's router.refresh() every minute
// clears the prefetch cache, and a plain <Link> on screen then prefetched again, ~17 server renders a minute per tab.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

const prefetched = vi.hoisted(() => [] as string[]);
vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({ prefetch: (h: string) => prefetched.push(h) }) }));

const { HoverLink } = await import("@/components/client/hover-link");
const ROOT = join(__dirname, "..");

describe("HoverLink", () => {
  it("renders a plain link and prefetches nothing on render", () => {
    const html = renderToString(createElement(HoverLink, { href: "/risk", className: "x" }, "Risk"));
    expect(html).toContain('href="/risk"');
    expect(html).toContain(">Risk</a>");
    expect(prefetched).toEqual([]);
  });

  it("the header's links use it, so none prefetches on sight", () => {
    for (const f of ["src/components/client/nav-tabs.tsx", "src/components/client/desk-switch.tsx", "src/app/layout.tsx"]) {
      const src = readFileSync(join(ROOT, f), "utf8");
      expect(src, f).not.toMatch(/from "next\/link"/);
      expect(src, f).toContain("HoverLink");
    }
  });
});
