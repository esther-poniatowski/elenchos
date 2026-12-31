// Fails unless `package-lock.json` records the name and the version that `package.json` declares.
// `npm ci` already refuses dependencies that differ between the two files, but accepts a root
// name or version that differs. The release stamps both files through `npm version`.
import { readFileSync } from "node:fs";

const read = (name) => JSON.parse(readFileSync(new URL(`../${name}`, import.meta.url), "utf8"));
const manifest = read("package.json");
const lock = read("package-lock.json");
const declared = `${manifest.name}@${manifest.version}`;
const recorded = [
  ["the lock file", `${lock.name}@${lock.version}`],
  ["its root package", `${lock.packages?.[""]?.name}@${lock.packages?.[""]?.version}`],
];
const stale = recorded.filter(([, value]) => value !== declared);
for (const [place, value] of stale) {
  console.error(`package-lock.json: ${place} records ${value}; package.json declares ${declared}`);
}
process.exit(stale.length === 0 ? 0 : 1);
