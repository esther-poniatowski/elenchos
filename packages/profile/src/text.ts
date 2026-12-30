/**
 * The canonical text of a log, by the rules of section 7 of the profile on bytes. The members of the
 * objects of SARIF keep the order in which the log holds them, which `buildLog` fixes. The value of
 * a member `properties` is a property bag (SARIF §3.8.1): the bag and each object within it are
 * written with their members sorted by UTF-16 code units, and each number in the form of ECMA-262,
 * as RFC 8785 writes them. The writer writes each object member by member, since a JavaScript
 * object places integer-like names first, whatever the order of the input.
 */
import { ProfileError } from "./errors.js";

/** Name of the member that holds a property bag, in every object of SARIF. */
const BAG_KEY = "properties";

/** A lone surrogate: a high surrogate not followed by a low one, or a low one not preceded by a high one. */
const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

function stringText(text: string): string {
  if (LONE_SURROGATE.test(text)) {
    throw new ProfileError(
      `string ${JSON.stringify(text)} holds a lone surrogate, which UTF-8 cannot encode`,
    );
  }
  return JSON.stringify(text);
}

function byCodeUnits(left: string, right: string): number {
  if (left === right) {
    return 0;
  }
  return left < right ? -1 : 1;
}

function scalarText(value: unknown): string {
  if (typeof value === "string") {
    return stringText(value);
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) {
      throw new ProfileError(`number ${String(value)} is not finite, and JSON excludes it`);
    }
    return JSON.stringify(value);
  }
  if (value === null || typeof value === "boolean") {
    return JSON.stringify(value);
  }
  throw new ProfileError(`a value of type ${typeof value} is not JSON`);
}

function valueText(value: unknown, indent: string, inBag: boolean): string {
  const inner = `${indent}  `;
  if (Array.isArray(value)) {
    if (value.length === 0) {
      return "[]";
    }
    const items = value.map((item: unknown) => `${inner}${valueText(item, inner, inBag)}`);
    return `[\n${items.join(",\n")}\n${indent}]`;
  }
  if (typeof value === "object" && value !== null) {
    const record = value as Record<string, unknown>;
    const names = Object.keys(record);
    if (names.length === 0) {
      return "{}";
    }
    if (inBag) {
      names.sort(byCodeUnits);
    }
    const members = names.map(
      (name) =>
        `${inner}${stringText(name)}: ${valueText(record[name], inner, inBag || name === BAG_KEY)}`,
    );
    return `{\n${members.join(",\n")}\n${indent}}`;
  }
  return scalarText(value);
}

/**
 * Return the canonical text of a log: indented by two spaces, non-ASCII written as itself, one
 * final newline.
 *
 * Throws `ProfileError` when the log holds a value that JSON excludes or that the canonical form
 * refuses: a non-finite number, a lone surrogate, or a value such as `undefined` or a `bigint`.
 */
export function logText(log: unknown): string {
  return `${valueText(log, "", false)}\n`;
}
