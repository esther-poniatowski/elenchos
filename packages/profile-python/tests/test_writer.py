"""Tests of the writer of a producer log on the canonical vectors of the findings profile."""

import json
from pathlib import Path
from typing import Any

import pytest

from elenchos_profile import (
    Complete,
    Finding,
    Incomplete,
    ProfileError,
    Region,
    Rule,
    Tool,
    build_log,
    log_text,
    write_log,
)
from elenchos_profile._writer import Outcome

VECTORS = Path(__file__).parents[3] / "specs" / "vectors"

CANONICAL: list[dict[str, Any]] = json.loads(
    (VECTORS / "canonical.json").read_text(encoding="utf-8")
)

URIS: list[dict[str, Any]] = json.loads((VECTORS / "uris.json").read_text(encoding="utf-8"))

TOOL = Tool("lab", "0.0.0", [Rule("example/broken", "the rule example/broken", "error")])


def tool_of(record: dict[str, Any]) -> Tool:
    """Return the tool that the input of a vector describes."""
    rules = [
        Rule(rule["id"], rule["description"], rule["level"], rule.get("properties", {}))
        for rule in record["rules"]
    ]
    return Tool(record["name"], record["version"], rules)


def finding_of(record: dict[str, Any]) -> Finding:
    """Return the finding that the input of a vector describes."""
    region = record.get("region")
    return Finding(
        record["ruleId"],
        record["message"],
        record["resource"],
        record.get("locus", ""),
        file=record.get("file"),
        region=(
            Region(
                region["startLine"],
                region.get("startColumn"),
                region.get("endLine"),
                region.get("endColumn"),
            )
            if region
            else None
        ),
        level=record.get("level"),
        discriminator=record.get("discriminator", ""),
        properties=record.get("properties", {}),
    )


def outcome_of(record: dict[str, Any]) -> Outcome:
    """Return the outcome that the input of a vector describes."""
    if record["kind"] == "complete":
        return Complete()
    return Incomplete(record["reasons"], record["begun"])


def built(vector: dict[str, Any]) -> dict[str, Any]:
    """Return the log that the writer builds from the input of a vector."""
    record = vector["input"]
    return build_log(
        tool_of(record["tool"]),
        [finding_of(finding) for finding in record["findings"]],
        outcome_of(record["outcome"]),
        record["columnKind"],
        record.get("properties"),
    )


@pytest.mark.parametrize("vector", CANONICAL, ids=[v["case"] for v in CANONICAL])
def test_the_writer_builds_the_canonical_log(vector: dict[str, Any]) -> None:
    """The log built from the input equals the log of the vector, member order included."""
    log = built(vector)
    assert log == vector["log"]
    assert log_text(log) == vector["text"]


@pytest.mark.parametrize("vector", URIS, ids=[v["case"] for v in URIS])
def test_the_writer_encodes_the_uri_of_each_path(vector: dict[str, Any]) -> None:
    """The URI that the writer writes for a `path:` resource equals the URI of the vector."""
    path = vector["path"]
    log = build_log(TOOL, [Finding("example/broken", "x", f"path:{path}")])
    location = log["runs"][0]["results"][0]["locations"][0]
    assert location["physicalLocation"]["artifactLocation"]["uri"] == vector["uri"]


def test_write_log_writes_the_bytes_and_creates_the_folder(tmp_path: Path) -> None:
    """The file holds the UTF-8 bytes of the canonical text, whatever the platform newline."""
    vector = CANONICAL[0]
    path = tmp_path / "build" / "logs" / "lab.sarif"
    write_log(path, built(vector))
    assert path.read_bytes() == vector["text"].encode("utf-8")


def test_the_level_of_a_finding_defaults_to_its_rule() -> None:
    """A finding without a level takes the default level of its rule."""
    log = build_log(TOOL, [Finding("example/broken", "broken", "path:docs/a.md")])
    assert log["runs"][0]["results"][0]["level"] == "error"


@pytest.mark.parametrize(
    ("findings", "outcome", "properties", "fragment"),
    [
        ([Finding("example/unknown", "x", "path:a.md")], Complete(), None, "which the tool lacks"),
        ([Finding("example/broken", "x", "docs/a.md")], Complete(), None, "resource"),
        (
            [Finding("example/broken", "x", "path:a.md", file="a.md")],
            Complete(),
            None,
            "beside its path",
        ),
        (
            [Finding("example/broken", "x", "id:item-ab12", region=Region(3))],
            Complete(),
            None,
            "no file",
        ),
        (
            [Finding("example/broken", "x", "path:a.md", properties={"detail": 1})],
            Complete(),
            None,
            "does not open on lab/",
        ),
        ([], Complete(), {"scope": []}, "of the run does not open on lab/"),
        ([], Incomplete(()), None, "at least one reason"),
        (
            [Finding("example/broken", "x", "path:a.md")],
            Incomplete(["stopped"], begun=False),
            None,
            "never began",
        ),
        ([Finding("example/broken", "", "path:a.md")], Complete(), None, "breaks the profile"),
    ],
    ids=[
        "unknown-rule",
        "unprefixed-resource",
        "file-beside-path",
        "region-without-file",
        "result-property",
        "run-property",
        "no-reason",
        "findings-before-the-analysis",
        "empty-message",
    ],
)
def test_the_writer_refuses_a_log_that_breaks_the_profile(
    findings: list[Finding], outcome: Outcome, properties: dict[str, Any] | None, fragment: str
) -> None:
    """Each input that cannot give a conforming log raises `ProfileError`, naming its cause."""
    with pytest.raises(ProfileError, match=fragment):
        build_log(TOOL, findings, outcome, properties=properties)


def test_the_writer_refuses_a_rule_property_without_prefix() -> None:
    """A property of a rule opens on the name of the tool and `/`."""
    tool = Tool("lab", "0.0.0", [Rule("example/broken", "broken", "error", {"category": "x"})])
    with pytest.raises(ProfileError, match="does not open on lab/"):
        build_log(tool, [])


def test_the_writer_refuses_two_rules_with_one_id() -> None:
    """Each rule of the tool has its own id."""
    rule = Rule("example/broken", "broken", "error")
    with pytest.raises(ProfileError, match="share an id"):
        build_log(Tool("lab", "0.0.0", [rule, rule]), [])


def test_the_writer_refuses_the_driver_of_the_gate() -> None:
    """A producer never names its driver `elenchos`."""
    with pytest.raises(ProfileError, match="elenchos"):
        build_log(Tool("elenchos", "0.0.0", []), [])


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        (float("nan"), "not finite"),
        (float("inf"), "not finite"),
        (-float("inf"), "not finite"),
        (2**53, "exceeds 2\\^53 - 1"),
        (-(2**53), "exceeds 2\\^53 - 1"),
        ("a\ud800b", "lone surrogate"),
        ({1: "one"}, "is not a string"),
        ({"a", "b"}, "is not JSON"),
    ],
    ids=[
        "nan",
        "infinity",
        "negative-infinity",
        "integer-above-the-doubles",
        "integer-below-the-doubles",
        "lone-surrogate",
        "integer-member-name",
        "set",
    ],
)
def test_the_writer_refuses_a_property_value_outside_the_canonical_form(
    value: Any, fragment: str
) -> None:
    """A property value that JSON excludes, or that the two languages write apart, is refused."""
    finding = Finding("example/broken", "x", "path:a.md", properties={"lab/value": value})
    with pytest.raises(ProfileError, match=fragment):
        build_log(TOOL, [finding])


def test_the_writer_refuses_a_lone_surrogate_in_a_message() -> None:
    """Every string of the log is checked, since UTF-8 cannot encode a lone surrogate."""
    with pytest.raises(ProfileError, match="lone surrogate"):
        build_log(TOOL, [Finding("example/broken", "a\udfffb", "path:a.md")])


def test_the_writer_admits_the_largest_exact_integer() -> None:
    """The integers of magnitude up to 2^53 - 1 are written as they are."""
    for value in (2**53 - 1, -(2**53 - 1)):
        finding = Finding("example/broken", "x", "path:a.md", properties={"lab/value": value})
        assert f'"lab/value": {value}\n' in log_text(build_log(TOOL, [finding]))
