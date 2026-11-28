// The feed agreement's runner (docs/runbooks/feed-agreement.md): loads src/lib/feed-agreement-run.ts through Vite's
// module runner (the same "@" alias and server-only stub as the unit tests) and runs it. Reports go to the
// repository's git-ignored var/feed-agreement/ unless --out is given.
//
//   node --env-file-if-exists=.env dashboard/scripts/feed-agreement.mjs --day 2026-11-12 --edition <file>
//   node dashboard/scripts/feed-agreement.mjs --summary
//   node --env-file-if-exists=.env dashboard/scripts/feed-agreement.mjs --save-edition --day 2026-11-12
// (from the repository's root, as the make targets run it: a relative --edition is read from there)
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { runnerImport } from "vite";

// DEC-0064 point 10: IEX is paused, so the comparison asks nothing. A session run and a recheck fetch both feeds and
// are refused here, whoever calls them (make or node directly); --summary and --save-edition read no IEX and still run.
const argv = process.argv.slice(2);
if (!argv.includes("--summary") && !argv.includes("--save-edition")) {
  console.error("paused: IEX is paused (DEC-0064 point 10), so the feed agreement asks nothing. See docs/runbooks/feed-agreement.md.");
  process.exit(3);
}

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const { module } = await runnerImport(join(root, "src/lib/feed-agreement-run.ts"), {
  configFile: false,
  root,
  logLevel: "silent",
  resolve: {
    alias: {
      "@": join(root, "src"),
      // `server-only` throws outside a React server bundle; this runner is a plain Node process.
      "server-only": join(root, "test/server-only-stub.ts"),
    },
  },
});
process.exitCode = await module.main(argv, module.nodeDeps(join(root, "..", "var", "feed-agreement")));
