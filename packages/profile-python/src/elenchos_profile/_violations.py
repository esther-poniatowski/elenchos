"""
Check of a producer log against the findings profile, and the identities of its results.

A producer of findings checks its log with `violations`, and copies no rule of the profile. The
schema of a producer log holds every rule of sections 3 and 4 of `docs/profile.md` that JSON Schema
expresses; `violations` adds the four rules that relate two members of a log.

Functions
---------
profile_schema() -> dict
    Return the schema of a producer log.
violations(log) -> list[Violation]
    Return every rule of the profile that a producer log breaks.
identities(log) -> list[str]
    Return the identity of each result of a log, in the order of its runs and results.

Classes
-------
Violation
    One rule of the profile broken at one node of a log.
"""

import json
import re
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any, Mapping
from urllib.parse import unquote_to_bytes

from jsonschema import validators  # type: ignore[import-untyped]
from jsonschema.protocols import Validator  # type: ignore[import-untyped]

from ._ecma import ecma_pattern, python_schema
from ._errors import ProfileError
from ._loci import pointer
from ._sarif import FINGERPRINT_KEY, check_log, fingerprint_log, split_location_name

PROFILE_SCHEMA_ID = (
    "https://github.com/esther-poniatowski/elenchos/specs/schemas/findings-profile.v1.schema.json"
)
"""Absolute `$id` of the schema of a producer log."""

_MALFORMED_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
"""A `%` that opens no percent-encoded octet (RFC 3986)."""


@dataclass(frozen=True)
class Violation:
    """
    One rule of the profile broken at one node of a log.

    Attributes
    ----------
    pointer : str
        JSON Pointer of the node of the log at which the rule fails.
    message : str
        The rule broken, in words.
    """

    pointer: str
    message: str


@cache
def _schema_text() -> str:
    """Return the text of the packaged schema of a producer log, read once."""
    schema = files("elenchos_profile").joinpath("schemas/findings-profile.v1.schema.json")
    return schema.read_text("utf-8")


def profile_schema() -> dict[str, Any]:
    """
    Return the schema of a producer log, `findings-profile.v1.schema.json`.

    Returns
    -------
    dict[str, Any]
        A fresh copy of the schema, whose `$id` is `PROFILE_SCHEMA_ID`.
    """
    schema: dict[str, Any] = json.loads(_schema_text())
    return schema


@cache
def _profile_validator() -> Validator:
    """Return the validator of the schema of a producer log, its patterns read as ECMA-262."""
    schema = python_schema(profile_schema())
    cls = validators.validator_for(schema)
    cls.check_schema(schema)
    validator: Validator = cls(schema)
    return validator


def _members(node: Any, key: str) -> list[tuple[int, Any]]:
    """Return the indexed elements of `node[key]` when it is an array, none otherwise."""
    value = node.get(key) if isinstance(node, Mapping) else None
    return list(enumerate(value)) if isinstance(value, list) else []


def _decoded(uri: str) -> str | None:
    """Return the percent-decoded URI, or None when an escape is malformed or not UTF-8."""
    if _MALFORMED_ESCAPE.search(uri):
        return None
    try:
        return unquote_to_bytes(uri).decode("utf-8")
    except UnicodeDecodeError:
        return None


def _result_violations(
    result: Any, here: str, driver: Any, rule_ids: set[str] | None
) -> list[Violation]:
    """Return the violations of the rules relating a result to its run, or to its own members."""
    if not isinstance(result, Mapping):
        return []
    found: list[Violation] = []
    rule_id = result.get("ruleId")
    if rule_ids is not None and isinstance(rule_id, str) and rule_id not in rule_ids:
        found.append(Violation(f"{here}/ruleId", f"ruleId {rule_id!r} names no rule of the driver"))
    payload = result.get("properties")
    if isinstance(driver, str) and isinstance(payload, Mapping):
        for name in payload:
            if not str(name).startswith(f"{driver}/"):
                found.append(
                    Violation(f"{here}/properties", f"property {name!r} does not open on {driver}/")
                )
    for index, location in _members(result, "locations"):
        found += _location_violations(location, f"{here}/locations/{index}")
    return found


def _location_violations(location: Any, here: str) -> list[Violation]:
    """Return the violations of the rules relating the logical and the physical location."""
    logical = _members(location, "logicalLocations")
    if len(logical) != 1 or not isinstance(logical[0][1], Mapping):
        return []
    name = logical[0][1].get("name")
    if not isinstance(name, str):
        return []
    found: list[Violation] = []
    qualified = logical[0][1].get("fullyQualifiedName")
    if qualified is not None and qualified != name:
        found.append(
            Violation(
                f"{here}/logicalLocations/0/fullyQualifiedName",
                "fullyQualifiedName differs from name",
            )
        )
    try:
        resource, _ = split_location_name(name)
    except ProfileError:
        return found
    physical = location.get("physicalLocation") if isinstance(location, Mapping) else None
    artifact = physical.get("artifactLocation") if isinstance(physical, Mapping) else None
    uri = artifact.get("uri") if isinstance(artifact, Mapping) else None
    if resource.startswith("path:") and isinstance(uri, str):
        path = resource.removeprefix("path:")
        if _decoded(uri) != path:
            found.append(
                Violation(
                    f"{here}/physicalLocation/artifactLocation/uri",
                    f"artifact URI {uri!r} does not encode the resource path {path!r}",
                )
            )
    return found


def _relation_violations(log: Any) -> list[Violation]:
    """Return the violations of the four rules that relate two members of a log."""
    found: list[Violation] = []
    for run_index, run in _members(log, "runs"):
        tool = run.get("tool") if isinstance(run, Mapping) else None
        driver = tool.get("driver") if isinstance(tool, Mapping) else None
        name = driver.get("name") if isinstance(driver, Mapping) else None
        rules = driver.get("rules") if isinstance(driver, Mapping) else None
        rule_ids = (
            {
                rule["id"]
                for rule in rules
                if isinstance(rule, Mapping) and isinstance(rule.get("id"), str)
            }
            if isinstance(rules, list)
            else None
        )
        for index, result in _members(run, "results"):
            found += _result_violations(
                result, f"/runs/{run_index}/results/{index}", name, rule_ids
            )
    return found


def violations(log: Any) -> list[Violation]:
    """
    Return every rule of the profile that a producer log breaks.

    The schema of a producer log checks the rules of sections 3 and 4 of the profile that JSON
    Schema expresses. Four rules relate two members of a log, and are checked here: each `ruleId`
    names a rule of the driver, each property of a result opens on the driver name and `/`, a
    `fullyQualifiedName` equals the `name` of its logical location, and the URI of the artifact of
    a `path:` resource decodes to its path.

    Parameters
    ----------
    log : Any
        Content of a log file, as returned by `json.load`.

    Returns
    -------
    list[Violation]
        The violations, empty when the log conforms. The violations of the schema come first, in
        the order of the validator.

    Examples
    --------
    >>> violations({"version": "2.1.0", "runs": []})[0].pointer
    '/runs'
    """
    found = [
        Violation(pointer(list(error.absolute_path)), _message(error))
        for error in _profile_validator().iter_errors(log)
    ]
    return found + _relation_violations(log)


def _message(error: Any) -> str:
    """Return the message of a violation of the schema, read from the rule that the schema states.

    A failed `not` or `anyOf` names no member, and a failed `pattern` prints the whole pattern, so
    the description of the subschema holding the keyword states the rule when it has one.
    """
    description = error.schema.get("description") if isinstance(error.schema, Mapping) else None
    if not isinstance(description, str):
        if error.validator == "pattern" and isinstance(error.validator_value, str):
            return f"{error.instance!r} does not match {ecma_pattern(error.validator_value)!r}"
        return str(error.message)
    if error.validator == "pattern":
        return f"{error.instance!r} breaks the form of {description}"
    if error.validator in ("not", "anyOf"):
        return description
    return str(error.message)


def identities(log: Mapping[str, Any]) -> list[str]:
    """
    Return the identity of each result of a log, in the order of its runs and results.

    The identities are those that the gate writes in `fingerprints["elenchos/v1"]`, ordinals
    included, so that a producer can state the identity of each of its findings in its tests.

    Parameters
    ----------
    log : Mapping[str, Any]
        A log that the gate accepts.

    Returns
    -------
    list[str]
        The canonical identity strings.

    Raises
    ------
    ProfileError
        If the gate rejects the log.
    """
    check_log(log)
    stamped = fingerprint_log(log)
    return [
        result["fingerprints"][FINGERPRINT_KEY]
        for run in stamped["runs"]
        for result in run.get("results") or []
    ]
