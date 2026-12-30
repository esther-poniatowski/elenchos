/**
 * The file of a producer log, for producers that run in Node. This entry, `@elenchos/profile/node`,
 * is the only module of the package that imports a Node module, so that the main entry loads in a
 * browser or in Obsidian.
 */
import { mkdir, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { logText } from "./text.js";

/**
 * Write the canonical text of a log to a file, in UTF-8, creating its folder. The file is replaced
 * when it exists.
 */
export async function writeLog(path: string, log: unknown): Promise<void> {
  const text = logText(log);
  await mkdir(dirname(path), { recursive: true });
  await writeFile(path, text, "utf8");
}
