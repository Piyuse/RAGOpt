import { spawnSync } from "node:child_process";
import { cp, mkdir } from "node:fs/promises";
import { createRequire } from "node:module";
import { build } from "vite";

const require = createRequire(import.meta.url);

function run(args) {
  const child = spawnSync(process.execPath, args, {
    stdio: "inherit",
    env: { ...process.env, VITE_RAGOPT_HOSTED: "1" },
  });
  if (child.error) throw child.error;
  if (child.status !== 0) process.exit(child.status ?? 1);
}

run([require.resolve("typescript/bin/tsc"), "-b"]);
process.env.VITE_RAGOPT_HOSTED = "1";
await build({ publicDir: false });
await mkdir("public/_ragopt", { recursive: true });
await cp("dist/index.html", "public/_ragopt/index.html");
await cp("dist/assets", "public/_ragopt/assets", { recursive: true });
run([require.resolve("next/dist/bin/next"), "build"]);
