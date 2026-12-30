/** The writer of a producer log, run against the canonical vectors that the Python writer meets. */
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  type ColumnKind,
  type Finding,
  type Outcome,
  type Properties,
  ProfileError,
  type Tool,
  buildLog,
  logText,
} from "../src/index.js";
import { writeLog } from "../src/node.js";

interface CanonicalVector {
  readonly case: string;
  readonly input: {
    readonly tool: Tool;
    readonly findings: Finding[];
    readonly outcome: Outcome;
    readonly columnKind: ColumnKind;
    readonly properties?: Properties;
  };
  readonly log: unknown;
  readonly text: string;
}

interface UriVector {
  readonly case: string;
  readonly path: string;
  readonly uri: string;
}

function load<T>(name: string): T[] {
  const url = new URL(`../../../specs/vectors/${name}`, import.meta.url);
  return JSON.parse(readFileSync(url, "utf8")) as T[];
}

const canonical = load<CanonicalVector>("canonical.json");
const uris = load<UriVector>("uris.json");

const TOOL: Tool = {
  name: "lab",
  version: "0.0.0",
  rules: [{ id: "example/broken", description: "the rule example/broken", level: "error" }],
};

function built(vector: CanonicalVector): unknown {
  const { tool, findings, outcome, columnKind, properties } = vector.input;
  return buildLog(tool, findings, {
    outcome,
    columnKind,
    ...(properties === undefined ? {} : { properties }),
  });
}

describe.each(canonical)("the canonical vector $case", (vector) => {
  it("is the log that the writer builds from its input", () => {
    expect(built(vector)).toEqual(vector.log);
  });
  it("is the text that the writer writes, byte for byte", () => {
    expect(logText(built(vector))).toBe(vector.text);
  });
});

describe.each(uris)("the URI vector $case", (vector) => {
  it("is the URI that the writer writes for its path", () => {
    const log = buildLog(TOOL, [
      { ruleId: "example/broken", message: "x", resource: `path:${vector.path}` },
    ]);
    const runs = log["runs"] as {
      results: { locations: { physicalLocation: { artifactLocation: { uri: string } } }[] }[];
    }[];
    expect(runs[0]?.results[0]?.locations[0]?.physicalLocation.artifactLocation.uri).toBe(
      vector.uri,
    );
  });
});

describe("writeLog", () => {
  it("writes the UTF-8 bytes of the canonical text and creates the folder", async () => {
    const vector = canonical[0];
    if (vector === undefined) throw new Error("no canonical vector");
    const path = join(
      mkdtempSync(join(tmpdir(), "elenchos-profile-")),
      "build",
      "logs",
      "lab.sarif",
    );
    await writeLog(path, built(vector));
    expect(readFileSync(path)).toEqual(Buffer.from(vector.text, "utf8"));
  });
});

describe("the writer", () => {
  const at = (extra: Partial<Finding> = {}): Finding => ({
    ruleId: "example/broken",
    message: "x",
    resource: "path:a.md",
    ...extra,
  });

  it("takes the default level of the rule when a finding states none", () => {
    const log = buildLog(TOOL, [at()]);
    expect(JSON.stringify(log)).toContain('"level":"error"');
  });

  it.each<[string, () => unknown, string]>([
    [
      "an unknown rule",
      () => buildLog(TOOL, [at({ ruleId: "example/unknown" })]),
      "which the tool lacks",
    ],
    [
      "an unprefixed resource",
      () => buildLog(TOOL, [at({ resource: "docs/a.md" })]),
      "breaks the profile",
    ],
    ["a file beside a path", () => buildLog(TOOL, [at({ file: "a.md" })]), "beside its path"],
    [
      "a region without a file",
      () => buildLog(TOOL, [at({ resource: "id:item-ab12", region: { startLine: 3 } })]),
      "no file",
    ],
    [
      "an unprefixed result property",
      () => buildLog(TOOL, [at({ properties: { detail: 1 } })]),
      "does not open on lab/",
    ],
    [
      "an unprefixed run property",
      () => buildLog(TOOL, [], { properties: { scope: [] } }),
      "of the run does not open on lab/",
    ],
    [
      "an incomplete run without a reason",
      () => buildLog(TOOL, [], { outcome: { kind: "incomplete", reasons: [] } }),
      "at least one reason",
    ],
    [
      "findings before the analysis",
      () =>
        buildLog(TOOL, [at()], {
          outcome: { kind: "incomplete", reasons: ["stopped"], begun: false },
        }),
      "never began",
    ],
    ["an empty message", () => buildLog(TOOL, [at({ message: "" })]), "breaks the profile"],
    [
      "two rules with one id",
      () => buildLog({ ...TOOL, rules: [...TOOL.rules, ...TOOL.rules] }, []),
      "share an id",
    ],
    [
      "the driver of the gate",
      () => buildLog({ ...TOOL, name: "elenchos" }, []),
      "breaks the profile",
    ],
    ["NaN", () => buildLog(TOOL, [at({ properties: { "lab/value": Number.NaN } })]), "not finite"],
    [
      "an infinity",
      () => buildLog(TOOL, [at({ properties: { "lab/value": -Infinity } })]),
      "not finite",
    ],
    [
      "a lone surrogate in a value",
      () => buildLog(TOOL, [at({ properties: { "lab/value": "a\uD800b" } })]),
      "lone surrogate",
    ],
    [
      "a lone surrogate in a message",
      () => buildLog(TOOL, [at({ message: "a\uDFFFb" })]),
      "lone surrogate",
    ],
    [
      "a lone surrogate in a path",
      () => buildLog(TOOL, [at({ resource: "path:a\uD800.md" })]),
      "lone surrogate",
    ],
    [
      "undefined",
      () => buildLog(TOOL, [at({ properties: { "lab/value": undefined } })]),
      "is not JSON",
    ],
    ["a bigint", () => buildLog(TOOL, [at({ properties: { "lab/value": 1n } })]), "is not JSON"],
  ])("refuses %s", (_, build, fragment) => {
    expect(build).toThrow(ProfileError);
    expect(build).toThrow(fragment);
  });
});
