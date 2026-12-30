/**
 * The writer of a producer log in the canonical form of section 7 of the profile. A producer
 * describes its run by plain records: its tool and the rules of the tool, its findings, and the
 * outcome of its run. `buildLog` converts the records into a log, and returns the log only when the
 * log conforms to the profile and `logText` can write it. The records take the names of the inputs
 * of the canonical vectors, so that the Python and TypeScript writers read one input.
 */
import { ProfileError } from "./errors.js";
import { locationName } from "./locations.js";
import { logText } from "./text.js";
import { violations } from "./violations.js";

/** A level of a result admitted by the profile. */
export type Level = "error" | "warning" | "note";

/** The unit in which a producer counts the columns of a region: UTF-16 code units in TypeScript. */
export type ColumnKind = "unicodeCodePoints" | "utf16CodeUnits";

/** A property bag: each name opens on the name of the tool and `/`. */
export type Properties = Readonly<Record<string, unknown>>;

/** One rule that the tool can report. */
export interface Rule {
  /** The `ruleId` of the results of the rule. */
  readonly id: string;
  /** The short description of the rule. */
  readonly description: string;
  /** The default level of the results of the rule. */
  readonly level: Level;
  /** The property bag of the rule. */
  readonly properties?: Properties;
}

/** The producer: its name, its version and its complete list of rules. */
export interface Tool {
  /** The driver name, first component of each identity. */
  readonly name: string;
  /** The version of the producer. */
  readonly version: string;
  /** Every rule that the tool can report, whether or not the run reports it. */
  readonly rules: readonly Rule[];
}

/** The part of a file in which a finding was detected, its lines and columns counted from 1. */
export interface Region {
  /** The first line of the part. */
  readonly startLine: number;
  /** The first column of the part; absent for the whole line. */
  readonly startColumn?: number;
  /** The last line of the part; absent for the start line. */
  readonly endLine?: number;
  /** The column after the part; absent for the end of the line. */
  readonly endColumn?: number;
}

/** One finding of the run, located at a resource and a locus. */
export interface Finding {
  /** The `id` of the rule that the finding breaks. */
  readonly ruleId: string;
  /** The explanation of the finding. */
  readonly message: string;
  /** The resource, `path:<path>` or `id:<identifier>`. */
  readonly resource: string;
  /** The locus within the resource; absent or empty for the whole resource. */
  readonly locus?: string;
  /** The repository-relative path of the file holding an `id:` resource; absent otherwise. */
  readonly file?: string;
  /** The part of the file in which the finding was detected; absent for the whole file. */
  readonly region?: Region;
  /** The level of the finding; absent for the default level of its rule. */
  readonly level?: Level;
  /** The content separating two findings at one locus; absent or empty when none is needed. */
  readonly discriminator?: string;
  /** The property bag of the result. */
  readonly properties?: Properties;
}

/**
 * The outcome of a run: complete when its analysis covered every rule on every target, else
 * incomplete with the reasons of the stop. `begun` is false when the analysis never began.
 */
export type Outcome =
  | { readonly kind: "complete" }
  | { readonly kind: "incomplete"; readonly reasons: readonly string[]; readonly begun?: boolean };

/** The options of `buildLog`. */
export interface LogOptions {
  /** The outcome of the run; complete by default. */
  readonly outcome?: Outcome;
  /** The unit of the columns of the regions; `utf16CodeUnits` by default, the unit of JavaScript. */
  readonly columnKind?: ColumnKind;
  /** The property bag of the run. */
  readonly properties?: Properties;
}

type Json = Record<string, unknown>;

/** Value of `sarifLog.$schema` in the canonical form: the schema of errata 01. */
export const SARIF_SCHEMA =
  "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json";

/** The key of the discriminator in `partialFingerprints`, section 4.6 of the profile. */
const DISCRIMINATOR_KEY = "discriminator/v1";

/** The escapes of `encodeURIComponent` that the URI of a file reverts: `/`, `@` and `$&+,;=`. */
const URI_KEPT = /%(2F|40|24|26|2B|2C|3B|3D)/g;

/**
 * Return the URI of a path in the canonical form: each character other than an unreserved
 * character, `/`, `@` and a sub-delimiter is percent-encoded, with uppercase digits.
 * `encodeURIComponent` already leaves the sub-delimiters `!'()*` unencoded.
 */
function fileUri(path: string): string {
  let encoded: string;
  try {
    encoded = encodeURIComponent(path);
  } catch {
    throw new ProfileError(`path ${JSON.stringify(path)} holds a lone surrogate`);
  }
  return encoded.replace(URI_KEPT, (escape) => decodeURIComponent(escape));
}

function checkProperties(properties: Properties | undefined, tool: string, owner: string): void {
  for (const name of Object.keys(properties ?? {})) {
    if (!name.startsWith(`${tool}/`)) {
      throw new ProfileError(
        `property ${JSON.stringify(name)} of ${owner} does not open on ${tool}/`,
      );
    }
  }
}

function hasMembers(properties: Properties | undefined): properties is Properties {
  return properties !== undefined && Object.keys(properties).length > 0;
}

function descriptor(rule: Rule, tool: string): Json {
  checkProperties(rule.properties, tool, `rule ${JSON.stringify(rule.id)}`);
  const described: Json = {
    id: rule.id,
    shortDescription: { text: rule.description },
    defaultConfiguration: { level: rule.level },
  };
  if (hasMembers(rule.properties)) {
    described["properties"] = { ...rule.properties };
  }
  return described;
}

function regionOf(region: Region): Json {
  const members: Json = { startLine: region.startLine };
  if (region.startColumn !== undefined) members["startColumn"] = region.startColumn;
  if (region.endLine !== undefined) members["endLine"] = region.endLine;
  if (region.endColumn !== undefined) members["endColumn"] = region.endColumn;
  return members;
}

function physicalOf(finding: Finding): Json | undefined {
  let path = finding.file;
  if (finding.resource.startsWith("path:")) {
    if (finding.file !== undefined) {
      throw new ProfileError(
        `finding at ${JSON.stringify(finding.resource)} names a file beside its path`,
      );
    }
    path = finding.resource.slice("path:".length);
  }
  if (path === undefined) {
    if (finding.region !== undefined) {
      throw new ProfileError(
        `finding at ${JSON.stringify(finding.resource)} has a region but no file`,
      );
    }
    return undefined;
  }
  const physical: Json = { artifactLocation: { uri: fileUri(path), uriBaseId: "SRCROOT" } };
  if (finding.region !== undefined) {
    physical["region"] = regionOf(finding.region);
  }
  return physical;
}

function resultOf(finding: Finding, levels: ReadonlyMap<string, Level>, tool: string): Json {
  const level = levels.get(finding.ruleId);
  if (level === undefined) {
    throw new ProfileError(
      `finding names the rule ${JSON.stringify(finding.ruleId)}, which the tool lacks`,
    );
  }
  checkProperties(finding.properties, tool, `the finding at ${JSON.stringify(finding.resource)}`);
  const location: Json = {};
  const physical = physicalOf(finding);
  if (physical !== undefined) {
    location["physicalLocation"] = physical;
  }
  location["logicalLocations"] = [{ name: locationName(finding.resource, finding.locus ?? "") }];
  const result: Json = {
    ruleId: finding.ruleId,
    level: finding.level ?? level,
    message: { text: finding.message },
    locations: [location],
  };
  if (finding.discriminator) {
    result["partialFingerprints"] = { [DISCRIMINATOR_KEY]: finding.discriminator };
  }
  if (hasMembers(finding.properties)) {
    result["properties"] = { ...finding.properties };
  }
  return result;
}

function invocationOf(outcome: Outcome): Json {
  if (outcome.kind === "complete") {
    return { executionSuccessful: true };
  }
  if (outcome.reasons.length === 0) {
    throw new ProfileError("an incomplete run states at least one reason");
  }
  return {
    executionSuccessful: false,
    toolExecutionNotifications: outcome.reasons.map((reason) => ({
      level: "error",
      message: { text: reason },
    })),
  };
}

/**
 * Return the log of one run in the canonical form of the findings profile.
 *
 * Throws `ProfileError` when two rules share an id; when a finding names a rule that the tool
 * lacks, a file beside a `path:` resource, or a region without a file; when a property name does
 * not open on the name of the tool; when an incomplete run states no reason, or holds findings
 * although its analysis never began; when a value is outside the canonical form (see `logText`);
 * or when the log breaks the profile, as a malformed resource or locus does.
 */
export function buildLog(tool: Tool, findings: readonly Finding[], options: LogOptions = {}): Json {
  const outcome = options.outcome ?? { kind: "complete" };
  const levels = new Map(tool.rules.map((rule) => [rule.id, rule.level] as const));
  if (levels.size !== tool.rules.length) {
    throw new ProfileError(`the rules of ${JSON.stringify(tool.name)} share an id`);
  }
  const run: Json = {
    tool: {
      driver: {
        name: tool.name,
        version: tool.version,
        isComprehensive: true,
        rules: tool.rules.map((rule) => descriptor(rule, tool.name)),
      },
    },
    invocations: [invocationOf(outcome)],
  };
  const begun = outcome.kind === "complete" || outcome.begun !== false;
  if (!begun && findings.length > 0) {
    throw new ProfileError("a run whose analysis never began holds no findings");
  }
  if (begun) {
    if (findings.length > 0) {
      run["columnKind"] = options.columnKind ?? "utf16CodeUnits";
    }
    run["results"] = findings.map((finding) => resultOf(finding, levels, tool.name));
  }
  if (hasMembers(options.properties)) {
    checkProperties(options.properties, tool.name, "the run");
    run["properties"] = { ...options.properties };
  }
  const log: Json = { version: "2.1.0", $schema: SARIF_SCHEMA, runs: [run] };
  logText(log);
  const broken = violations(log);
  if (broken.length > 0) {
    const listed = broken.map((violation) => `${violation.pointer}: ${violation.message}`);
    throw new ProfileError(`the log breaks the profile: ${listed.join("; ")}`);
  }
  return log;
}
