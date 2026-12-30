/**
 * The findings profile of Elenchos in TypeScript: the check of a producer log, its writer in the
 * canonical form, and the reading of the location names and the loci of its findings. The entry
 * `@elenchos/profile/node` adds the file of a log. The specification is `docs/profile.md` of the
 * repository of Elenchos; the vectors of `specs/vectors/` fix the verdicts and the bytes.
 */
export { ProfileError } from "./errors.js";
export { type Location, locationName, splitLocationName } from "./locations.js";
export { type Resolution, type Segment, pointer, resolveLocus } from "./loci.js";
export { logText } from "./text.js";
export { PROFILE_SCHEMA_ID, type Violation, violations } from "./violations.js";
export {
  type ColumnKind,
  type Finding,
  type Level,
  type LogOptions,
  type Outcome,
  type Properties,
  type Region,
  type Rule,
  type Tool,
  SARIF_SCHEMA,
  buildLog,
} from "./writer.js";
