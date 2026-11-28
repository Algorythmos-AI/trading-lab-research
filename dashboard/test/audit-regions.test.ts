// The audit trail's tables are named regions a keyboard can reach (Table `label`): with older rows folded away, the
// latest and the older table carry distinct names, so landmark navigation can tell them apart.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AuditPanel } from "@/components/v3/audit";
import type { Snapshot } from "@/lib/types";

const snap = (n: number) =>
  ({
    schema_version: 3,
    audit: {
      chain_ok: true,
      events: Array.from({ length: n }, (_, i) => ({ at: new Date(Date.UTC(2026, 9, 1 + i, 12)).toISOString(), kind: "kill_on", source: "host", detail: `row ${i}` })),
    },
  }) as unknown as Snapshot;
const regions = (html: string) => [...html.matchAll(/role="region" aria-label="([^"]*)"/g)].map((m) => m[1]);

describe("the audit trail's regions", () => {
  it("names the latest and the older table apart", () => {
    const names = regions(renderToStaticMarkup(createElement(AuditPanel, { s: snap(20) })));
    expect(names).toEqual(["Audit log, latest 15 rows", "Audit log, 5 older rows"]);
  });

  it("keeps the plain name with no older rows", () => {
    expect(regions(renderToStaticMarkup(createElement(AuditPanel, { s: snap(3) })))).toEqual(["Audit log"]);
  });
});
