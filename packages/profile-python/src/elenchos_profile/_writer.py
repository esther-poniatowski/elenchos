"""
Writer of a producer log in the canonical form of the findings profile.

A producer describes its run by typed records: its tool and the rules of the tool, its findings,
and the outcome of its run. `build_log` converts the records into a log in the canonical form of
section 7 of `docs/profile.md`, and returns the log only when it conforms to the profile.
`log_text` writes the canonical text of a log, and `write_log` writes that text to a file.

Classes
-------
Rule
    One rule that the tool can report.
Tool
    The producer: its name, its version and its complete list of rules.
Region
    The part of a file in which a finding was detected.
Finding
    One finding of the run, located at a resource and a locus.
Complete
    The outcome of a run whose analysis covered every rule on every target.
Incomplete
    The outcome of a run whose analysis stopped, with the reasons of the stop.

Functions
---------
build_log(tool, findings, outcome=Complete(), column_kind="unicodeCodePoints", properties=None)
    Return the log of one run in the canonical form.
log_text(log) -> str
    Return the canonical text of a log.
write_log(path, log) -> None
    Write the canonical text of a log to a file, creating its folder.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence
from urllib.parse import quote

from ._errors import ProfileError
from ._identity import check_resource
from ._sarif import DISCRIMINATOR_KEY, SARIF_VERSION, check_log, location_name
from ._violations import violations

Level = Literal["error", "warning", "note"]
"""Levels of a result admitted by the profile."""

ColumnKind = Literal["unicodeCodePoints", "utf16CodeUnits"]
"""Unit in which a producer counts the columns of a region: code points in Python."""

SARIF_SCHEMA = (
    "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
)
"""Value of `sarifLog.$schema` in the canonical form: the schema of errata 01."""

URI_SAFE = "/!$&'()*+,;=@"
"""Characters that the URI of a file leaves unencoded, besides the unreserved characters."""


@dataclass(frozen=True)
class Rule:
    """
    One rule that the tool can report.

    Attributes
    ----------
    rule_id : str
        The `ruleId` of the results of the rule.
    description : str
        The short description of the rule.
    level : {"error", "warning", "note"}
        The default level of the results of the rule.
    properties : Mapping[str, Any]
        The property bag of the rule, each name opening on the name of the tool and `/`.
    """

    rule_id: str
    description: str
    level: Level
    properties: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Tool:
    """
    The producer: its name, its version and its complete list of rules.

    Attributes
    ----------
    name : str
        The driver name, first component of each identity.
    version : str
        The version of the producer.
    rules : Sequence[Rule]
        Every rule that the tool can report, whether or not the run reports it.
    """

    name: str
    version: str
    rules: Sequence[Rule]


@dataclass(frozen=True)
class Region:
    """
    The part of a file in which a finding was detected, its lines and columns counted from 1.

    Attributes
    ----------
    start_line : int
        The first line of the part.
    start_column : int | None
        The first column of the part, or None for the whole line.
    end_line : int | None
        The last line of the part, or None for the start line.
    end_column : int | None
        The column after the part, or None for the end of the line.
    """

    start_line: int
    start_column: int | None = None
    end_line: int | None = None
    end_column: int | None = None


# Each attribute supplies one member of a SARIF result; a nested record would only add a
# constructor for the producer to call.
@dataclass(frozen=True)
class Finding:  # pylint: disable=too-many-instance-attributes
    """
    One finding of the run, located at a resource and a locus.

    Attributes
    ----------
    rule_id : str
        The `rule_id` of the rule that the finding breaks.
    message : str
        The explanation of the finding.
    resource : str
        The resource, `path:<path>` or `id:<identifier>`.
    locus : str, default ""
        The locus within the resource, empty for the whole resource.
    file : str | None
        The repository-relative path of the file holding an `id:` resource, or None when the
        resource has no file. A `path:` resource names its own file, and leaves this None.
    region : Region | None
        The part of the file in which the finding was detected, None for the whole file.
    level : {"error", "warning", "note"} | None
        The level of the finding, None for the default level of its rule.
    discriminator : str, default ""
        The content separating two findings at one locus, empty when none is needed.
    properties : Mapping[str, Any]
        The property bag of the result, each name opening on the name of the tool and `/`.
    """

    rule_id: str
    message: str
    resource: str
    locus: str = ""
    file: str | None = None
    region: Region | None = None
    level: Level | None = None
    discriminator: str = ""
    properties: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Complete:
    """The outcome of a run whose analysis covered every rule on every target."""


@dataclass(frozen=True)
class Incomplete:
    """
    The outcome of a run whose analysis stopped, by design or by a failure.

    Attributes
    ----------
    reasons : Sequence[str]
        Why the analysis stopped, one notification of level `error` per reason; at least one.
    begun : bool, default True
        Whether the analysis began. A run whose analysis never began holds no results.
    """

    reasons: Sequence[str]
    begun: bool = True


Outcome = Complete | Incomplete
"""The outcome of a run."""


def _check_properties(properties: Mapping[str, Any], tool: str, owner: str) -> None:
    """Raise `ProfileError` unless every property name opens on the name of the tool and `/`."""
    for name in properties:
        if not str(name).startswith(f"{tool}/"):
            raise ProfileError(f"property {name!r} of {owner} does not open on {tool}/")


def _rule(rule: Rule, tool: str) -> dict[str, Any]:
    """Return the reporting descriptor of a rule."""
    _check_properties(rule.properties, tool, f"rule {rule.rule_id!r}")
    descriptor: dict[str, Any] = {
        "id": rule.rule_id,
        "shortDescription": {"text": rule.description},
        "defaultConfiguration": {"level": rule.level},
    }
    if rule.properties:
        descriptor["properties"] = dict(rule.properties)
    return descriptor


def _region(region: Region) -> dict[str, int]:
    """Return the region of a physical location, with the positions that the record holds."""
    members = {
        "startLine": region.start_line,
        "startColumn": region.start_column,
        "endLine": region.end_line,
        "endColumn": region.end_column,
    }
    return {name: value for name, value in members.items() if value is not None}


def _physical(finding: Finding) -> dict[str, Any] | None:
    """Return the physical location of a finding, or None when its resource has no file."""
    if finding.resource.startswith("path:"):
        if finding.file is not None:
            raise ProfileError(f"finding at {finding.resource!r} names a file beside its path")
        path: str | None = finding.resource.removeprefix("path:")
    else:
        path = finding.file
    if path is None:
        if finding.region is not None:
            raise ProfileError(f"finding at {finding.resource!r} has a region but no file")
        return None
    physical: dict[str, Any] = {
        "artifactLocation": {"uri": quote(path, safe=URI_SAFE), "uriBaseId": "SRCROOT"}
    }
    if finding.region is not None:
        physical["region"] = _region(finding.region)
    return physical


def _result(finding: Finding, levels: Mapping[str, Level], tool: str) -> dict[str, Any]:
    """Return the SARIF result of a finding."""
    if finding.rule_id not in levels:
        raise ProfileError(f"finding names the rule {finding.rule_id!r}, which the tool lacks")
    check_resource(finding.resource)
    _check_properties(finding.properties, tool, f"the finding at {finding.resource!r}")
    location: dict[str, Any] = {}
    physical = _physical(finding)
    if physical is not None:
        location["physicalLocation"] = physical
    location["logicalLocations"] = [{"name": location_name(finding.resource, finding.locus)}]
    result: dict[str, Any] = {
        "ruleId": finding.rule_id,
        "level": finding.level or levels[finding.rule_id],
        "message": {"text": finding.message},
        "locations": [location],
    }
    if finding.discriminator:
        result["partialFingerprints"] = {DISCRIMINATOR_KEY: finding.discriminator}
    if finding.properties:
        result["properties"] = dict(finding.properties)
    return result


def _invocation(outcome: Outcome) -> dict[str, Any]:
    """Return the one invocation of a run, which declares its outcome."""
    if isinstance(outcome, Complete):
        return {"executionSuccessful": True}
    if not outcome.reasons:
        raise ProfileError("an incomplete run states at least one reason")
    return {
        "executionSuccessful": False,
        "toolExecutionNotifications": [
            {"level": "error", "message": {"text": reason}} for reason in outcome.reasons
        ],
    }


def build_log(
    tool: Tool,
    findings: Sequence[Finding],
    outcome: Outcome = Complete(),
    column_kind: ColumnKind = "unicodeCodePoints",
    properties: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Return the log of one run in the canonical form of the findings profile.

    Parameters
    ----------
    tool : Tool
        The producer and its complete list of rules.
    findings : Sequence[Finding]
        The findings of the run, in the order in which the log lists them.
    outcome : Complete | Incomplete, default Complete()
        The outcome of the run.
    column_kind : {"unicodeCodePoints", "utf16CodeUnits"}, default "unicodeCodePoints"
        The unit in which the regions count columns; written when the run holds results.
    properties : Mapping[str, Any], optional
        The property bag of the run, each name opening on the name of the tool and `/`.

    Returns
    -------
    dict[str, Any]
        The log, which conforms to the profile.

    Raises
    ------
    ProfileError
        If two rules share an id; if a finding names a rule that the tool lacks, a malformed
        resource, a file beside a `path:` resource, or a region without a file; if a property
        name does not open on the name of the tool; if an incomplete run states no reason, or
        holds findings although its analysis never began; or if the log breaks the profile.

    Examples
    --------
    >>> tool = Tool("lab", "1.0.0", [Rule("example/broken", "a broken link", "error")])
    >>> log = build_log(tool, [Finding("example/broken", "broken", "path:docs/a.md", "link:b")])
    >>> log["runs"][0]["results"][0]["locations"][0]["logicalLocations"]
    [{'name': 'path:docs/a.md#link:b'}]
    """
    levels = {rule.rule_id: rule.level for rule in tool.rules}
    if len(levels) != len(tool.rules):
        raise ProfileError(f"the rules of {tool.name!r} share an id")
    run: dict[str, Any] = {
        "tool": {
            "driver": {
                "name": tool.name,
                "version": tool.version,
                "isComprehensive": True,
                "rules": [_rule(rule, tool.name) for rule in tool.rules],
            }
        },
        "invocations": [_invocation(outcome)],
    }
    begun = not isinstance(outcome, Incomplete) or outcome.begun
    if not begun and findings:
        raise ProfileError("a run whose analysis never began holds no findings")
    if begun:
        if findings:
            run["columnKind"] = column_kind
        run["results"] = [_result(finding, levels, tool.name) for finding in findings]
    if properties:
        _check_properties(properties, tool.name, "the run")
        run["properties"] = dict(properties)
    log: dict[str, Any] = {"version": SARIF_VERSION, "$schema": SARIF_SCHEMA, "runs": [run]}
    check_log(log)
    broken = violations(log)
    if broken:
        listed = "; ".join(f"{violation.pointer}: {violation.message}" for violation in broken)
        raise ProfileError(f"the log breaks the profile: {listed}")
    return log


def log_text(log: Mapping[str, Any]) -> str:
    """
    Return the canonical text of a log: indented by two spaces, non-ASCII written as itself.

    Examples
    --------
    >>> log_text({"version": "2.1.0", "runs": []})
    '{\\n  "version": "2.1.0",\\n  "runs": []\\n}\\n'
    """
    return json.dumps(log, indent=2, ensure_ascii=False) + "\n"


def write_log(path: Path, log: Mapping[str, Any]) -> None:
    """
    Write the canonical text of a log to a file, in UTF-8, creating its folder.

    Parameters
    ----------
    path : Path
        The file of the log, replaced when it exists.
    log : Mapping[str, Any]
        The log, as `build_log` returns it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(log_text(log).encode("utf-8"))
