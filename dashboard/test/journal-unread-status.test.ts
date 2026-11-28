// A journal the page could not wholly read never yields "OK to trade": the Overview's badge withholds today's
// judgment as Today and Risk do.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import fixtureDoc from "./fixtures/journal.v1.json";
import { AccountHero } from "@/components/overview/home";
import type { JournalDoc } from "@/lib/journal";

const doc = fixtureDoc as unknown as JournalDoc;
const now = new Date(Date.parse(doc.as_of) + 60_000);
const hero = (skipped: number) => renderToStaticMarkup(createElement(AccountHero, { doc, now, skipped }));

describe("a journal with rows left out", () => {
  it("the Overview badge never says OK to trade while rows were skipped", () => {
    expect(hero(1)).not.toContain("OK to trade");
    expect(hero(1)).toContain("Journal not current");
  });

});
