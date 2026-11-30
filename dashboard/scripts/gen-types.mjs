// Regenerates the TypeScript types from the Python-owned contracts:
//   src/lib/snapshot.schema.json -> src/lib/snapshot.types.ts   (root type Snapshot)
//   src/lib/crypto.schema.json   -> src/lib/crypto.types.ts     (root type CryptoSnapshot)
//   src/lib/radar.schema.json    -> src/lib/radar.types.ts      (root type RadarEdition; owned here, not by Python)
//   src/lib/options.schema.json  -> src/lib/options.types.ts    (root type OptionsEdition; owned here, not by Python)
//   src/lib/options-live.schema.json -> src/lib/options-live.types.ts (root type OptionsLive; owned here; the
//                                                                 Python publisher is tested against it)
//   src/lib/options-clone.schema.json -> src/lib/options-clone.types.ts (root type OptionsClone; owned here; the
//                                                                 Python publisher is tested against it)
//   src/lib/paper-options.schema.json -> src/lib/paper-options.types.ts (root type PaperOptions; owned here; the
//                                                                 Python publisher is tested against it)
//   src/lib/journal.schema.json  -> src/lib/journal.types.ts    (root type JournalDoc; owned here)
//   src/lib/calendar.schema.json -> src/lib/calendar.types.ts   (root type CalendarDoc; owned here; the Python
//                                                                 econ-calendar job is tested against it)
//   src/lib/ledger.schema.json   -> src/lib/ledger.types.ts     (root type LedgerEdition; owned here; the
//                                                                 focus-card-ledger publisher builds to it)
//   src/lib/funnel.schema.json   -> src/lib/funnel.types.ts     (root type FunnelDoc; owned here; the
//                                                                 trading-options-funnel publisher builds to it)
//   src/lib/radar-desk.schema.json -> src/lib/radar-desk.types.ts (root type RadarDeskDoc; owned here; the
//                                                                 trading-options-funnel desk step builds to it)
//   src/lib/radar-run.schema.json -> src/lib/radar-run.types.ts (root type RadarRunDoc; owned here; the pre-market
//                                                                 Radar routine's run beacon is built to it)
//   src/lib/registry.schema.json -> src/lib/registry.types.ts   (root type RegistryIndex; owned here; the CI builder
//                                                                 scripts/build_registry.py is tested against it)
//   src/lib/engineering.schema.json -> src/lib/engineering.types.ts (root type EngineeringManifest; written with
//                                                                 engineering.gen.json by scripts/gen_engineering_manifest.py)
//   src/lib/hft.schema.json      -> src/lib/hft.types.ts        (root type HftSnapshot; vendored from hft-lab and
//                                                                 pinned by hft.contract.lock.json, not by Python)
// Run with `pnpm gen:types` after `make schema` changes a schema. The output is committed.
//
// snapshot.types.ts is inside the frozen signal code's import closure (scripts/gen-signal.mjs, signal-freeze.test.ts):
// a new snapshot key typed there would move SIGNAL_CODE_HASH. Keys added to the snapshot after the freeze are typed
// apart instead, in snapshot-extra.types.ts (root type SnapshotExtra), which nothing in that closure imports.
//   POST_FREEZE_KEYS: gap_hunter (Gap Hunter's block, 2026-11-20), ci (the CI lanes, 2026-11-30).
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "json-schema-to-typescript";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const POST_FREEZE_KEYS = ["gap_hunter", "ci"];

/** The snapshot schema split in two: the frozen part, and the keys added after the freeze. */
function splitSnapshot(schema) {
  const frozen = structuredClone(schema);
  const extra = { type: "object", additionalProperties: false, properties: {} };
  for (const k of POST_FREEZE_KEYS) {
    if (!(k in (frozen.properties ?? {}))) throw new Error(`snapshot.schema.json has no ${k}`);
    extra.properties[k] = frozen.properties[k];
    delete frozen.properties[k];
    frozen.required = (frozen.required ?? []).filter((r) => r !== k);
  }
  return { frozen, extra };
}

for (const [file, out, name, options = {}] of [
  ["snapshot.schema.json", "snapshot.types.ts", "Snapshot"],
  ["crypto.schema.json", "crypto.types.ts", "CryptoSnapshot"],
  ["radar.schema.json", "radar.types.ts", "RadarEdition"],
  ["options.schema.json", "options.types.ts", "OptionsEdition"],
  ["options-live.schema.json", "options-live.types.ts", "OptionsLive"],
  ["options-clone.schema.json", "options-clone.types.ts", "OptionsClone", { maxItems: -1 }],
  ["paper-options.schema.json", "paper-options.types.ts", "PaperOptions", { maxItems: -1 }],
  ["gap-hunter-live.schema.json", "gap-hunter-live.types.ts", "GapHunterLive", { maxItems: -1 }],
  ["registry.schema.json", "registry.types.ts", "RegistryIndex", { maxItems: -1 }],
  ["journal.schema.json", "journal.types.ts", "JournalDoc", { maxItems: -1 }],
  ["calendar.schema.json", "calendar.types.ts", "CalendarDoc", { maxItems: -1 }],
  ["ledger.schema.json", "ledger.types.ts", "LedgerEdition", { maxItems: -1 }],
  ["funnel.schema.json", "funnel.types.ts", "FunnelDoc", { maxItems: -1 }],
  ["radar-desk.schema.json", "radar-desk.types.ts", "RadarDeskDoc", { maxItems: -1 }],
  ["radar-run.schema.json", "radar-run.types.ts", "RadarRunDoc"],
  ["engineering.schema.json", "engineering.types.ts", "EngineeringManifest", { maxItems: -1 }],
  // Its lists are capped at 8 to 40 items; without this each would be typed as a union of every tuple length.
  ["hft.schema.json", "hft.types.ts", "HftSnapshot", { maxItems: -1 }],
]) {
  const full = JSON.parse(readFileSync(join(root, "src/lib", file), "utf8"));
  // Name the root type explicitly instead of deriving it from the long schema title.
  delete full.title;
  delete full.$id;
  const parts = file === "snapshot.schema.json" ? splitSnapshot(full) : { frozen: full, extra: null };
  if (parts.extra) await write(parts.extra, "snapshot-extra.types.ts", "SnapshotExtra", file, options);
  await write(parts.frozen, out, name, file, options);
}

async function write(schema, out, name, file, options) {
  const ts = await compile(schema, name, {
    bannerComment: `/* Generated by \`pnpm gen:types\` from ${file}. Do not edit by hand. */`,
    additionalProperties: false,
    strictIndexSignatures: true,
    unreachableDefinitions: false,
    format: true,
    style: { semi: true, singleQuote: false, printWidth: 100 },
    ...options,
  });
  writeFileSync(join(root, "src/lib", out), ts);
  console.log(`wrote src/lib/${out}`);
}
