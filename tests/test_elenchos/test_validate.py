"""Tests of the check `elenchos validate` on a consumer holding records of each kind."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from elenchos_profile import identities, violations

from elenchos.cli import app
from elenchos.validate import (
    FRONTMATTER,
    INVALID,
    MALFORMED,
    TOOL,
    UNREGISTERED,
    Outcome,
    sarif_log,
    validate_repository,
)

ITEM = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://example.org/schemas/item.schema.json",
    "type": "object",
    "required": ["_schema", "title"],
    "additionalProperties": False,
    "properties": {
        "_schema": {"const": "test:item@1"},
        "title": {"type": "string"},
        "tag": {"type": "string", "pattern": "^[a-z]+$"},
        "entries": {
            "type": "array",
            "x-entry-key": "key",
            "items": {"$ref": "https://example.org/schemas/common.schema.json#/$defs/entry"},
        },
    },
}
COMMON = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://example.org/schemas/common.schema.json",
    "$defs": {
        "entry": {
            "type": "object",
            "required": ["key"],
            "properties": {"key": {"type": "string"}, "rank": {"type": "integer"}},
        }
    },
}
REGISTRY = """\
_schema: kleisis:schema-registry@2
schemas:
  "test:item@1": "specs/schemas/item.schema.json"
resources:
  "https://example.org/schemas/item.schema.json": "specs/schemas/item.schema.json"
  "https://example.org/schemas/common.schema.json": "specs/schemas/common.schema.json"
"""
ANAGRAPHE = """\
_schema: anagraphe:configuration@4
targets:
  records:
    registry: specs/schema-registry.yml
exclude:
  paths:
    - /specs/
"""
RECORDS = {
    "good.yml": "_schema: test:item@1\ntitle: Good\nentries:\n  - key: u\n    rank: 1\n",
    "bad.yml": "_schema: test:item@1\nextra: 1\nentries:\n  - key: v\n  - key: u\n    rank: high\n",
    "malformed.yml": "_schema: Not A Contract\n",
    "unregistered.yml": "_schema: test:other@1\ntitle: Other\n",
    "unbound.yml": "title: no binding\n",
    "newline.json": '{"_schema": "test:item@1", "title": "T", "tag": "abc\\n"}\n',
    "notes/note.md": "---\n_schema: test:item@1\ntitle: 3\n---\nbody\n",
}


def consumer(root: Path, anagraphe: str = ANAGRAPHE) -> Path:
    """Write a consumer whose records break each rule of the check."""
    files = {
        "anagraphe.yml": anagraphe,
        "specs/schema-registry.yml": REGISTRY,
        "specs/schemas/item.schema.json": json.dumps(ITEM),
        "specs/schemas/common.schema.json": json.dumps(COMMON),
        **RECORDS,
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def summary(outcome: Outcome) -> list[tuple[str, str, str, str, tuple[int, int] | None]]:
    """The rule, resource, locus, discriminator and position of each finding."""
    return [
        (finding.rule, finding.resource, finding.locus, finding.discriminator, finding.position)
        for finding in outcome.findings
    ]


def test_each_record_is_validated_against_its_bound_schema(tmp_path: Path) -> None:
    """Each bound record yields the findings of its schema, located at its nodes."""
    outcome = validate_repository(consumer(tmp_path))
    assert outcome.stopped is None
    assert summary(outcome) == [
        (UNREGISTERED, "path:anagraphe.yml", "/_schema", "anagraphe:configuration@4", (1, 10)),
        (INVALID, "path:bad.yml", "/title", "required", None),
        (INVALID, "path:bad.yml", "/extra", "additionalProperties", (2, 8)),
        (INVALID, "path:bad.yml", "/entries/key=u/rank", "type", (6, 11)),
        (MALFORMED, "path:malformed.yml", "/_schema", "Not A Contract", (1, 10)),
        (INVALID, "path:newline.json", "/tag", "pattern", (1, 49)),
        (UNREGISTERED, "path:unregistered.yml", "/_schema", "test:other@1", (1, 10)),
        (INVALID, "path:notes/note.md", "/title", "type", (3, 8)),
    ]
    assert outcome.findings[5].message == "'abc\\n' does not match '^[a-z]+$'"


def test_a_missing_field_is_located_at_its_own_pointer(tmp_path: Path) -> None:
    """The locus of a missing field names the field, and its message names it too."""
    outcome = validate_repository(consumer(tmp_path))
    missing = outcome.findings[1]
    assert missing.locus == "/title" and missing.message == "'title' is a required property"


def test_the_log_conforms_to_the_profile(tmp_path: Path) -> None:
    """The log of the check is a producer log of the profile, and yields stable identities."""
    log = sarif_log(validate_repository(consumer(tmp_path)))
    assert violations(log) == []
    assert log["runs"][0]["tool"]["driver"]["name"] == TOOL
    assert "elenchos-validate|record/invalid|path:bad.yml|/entries/key=u/rank|type" in (
        identities(log)
    )


def test_a_scope_restricts_the_report(tmp_path: Path) -> None:
    """Only the records below the scope are reported."""
    outcome = validate_repository(consumer(tmp_path), ["notes"])
    assert [finding.path for finding in outcome.findings] == ["notes/note.md"]


def test_a_consumer_without_registry_stops_with_a_failed_run(tmp_path: Path) -> None:
    """Without a schema registry, the check stops, and its log declares the failure."""
    outcome = validate_repository(consumer(tmp_path, "_schema: anagraphe:configuration@4\n"))
    assert outcome.stopped is not None and "targets" in outcome.stopped
    log = sarif_log(outcome)
    assert violations(log) == []
    assert log["runs"][0]["invocations"][0]["executionSuccessful"] is False


@pytest.mark.parametrize(
    ("anagraphe", "status"),
    [(ANAGRAPHE, 1), ("_schema: anagraphe:configuration@4\n", 2)],
    ids=["findings", "stopped"],
)
def test_exit_status(tmp_path: Path, anagraphe: str, status: int) -> None:
    """The command exits 1 on findings and 2 when it cannot run, and writes its log."""
    root = consumer(tmp_path, anagraphe)
    log = tmp_path / "build" / "validate.sarif"
    result = CliRunner().invoke(
        app, ["validate", "--root", str(root), "--format", "sarif", "--output", str(log)]
    )
    assert result.exit_code == status, result.output
    assert violations(json.loads(log.read_text(encoding="utf-8"))) == []


def test_a_valid_consumer_passes(tmp_path: Path) -> None:
    """A consumer whose records all conform exits 0."""
    root = consumer(tmp_path, ANAGRAPHE + "    - /anagraphe.yml\n")
    for rel in RECORDS:
        if rel != "good.yml":
            (root / rel).unlink()
    result = CliRunner().invoke(app, ["validate", "--root", str(root)])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "0 findings"


DATED = """\
$schema: https://json-schema.org/draft/2020-12/schema
$id: {identifier}
type: object
properties:
  due: {{$ref: 'shared/dates.schema.yml#/$defs/day'}}
  years: {{type: object, patternProperties: {{'^[0-9]+$': {{type: integer}}}}}}
"""
"""A YAML schema whose relative reference names a file of a subfolder."""

DATES = """\
$id: dates.schema.yml
$defs:
  day: {$ref: '../text.schema.yml#/$defs/day'}
"""
TEXT = """\
$defs:
  day: {type: string, pattern: '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}
"""


def dated_consumer(root: Path, identifier: str, record: str) -> Path:
    """Write a consumer whose only contract reaches two neighboring files by relative references."""
    files = {
        "anagraphe.yml": ANAGRAPHE + "    - /anagraphe.yml\n",
        "specs/schema-registry.yml": "_schema: kleisis:schema-registry@2\nschemas:\n"
        '  "test:dated@1": "specs/schemas/dated.schema.yml"\nresources: {}\n',
        "specs/schemas/dated.schema.yml": DATED.format(identifier=identifier),
        "specs/schemas/shared/dates.schema.yml": DATES,
        "specs/schemas/text.schema.yml": TEXT,
        "record.yml": f"_schema: test:dated@1\n{record}",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "identifier",
    ["dated.schema.yml", "other-name.yml", "https://example.org/elsewhere/dated.schema.yml"],
)
def test_a_relative_reference_is_read_from_the_folder_of_its_file(
    tmp_path: Path, identifier: str
) -> None:
    """The `$id` of a schema moves no relative reference, as Kleisis reads them."""
    outcome = validate_repository(dated_consumer(tmp_path, identifier, "due: soon\n"))
    assert outcome.stopped is None
    assert summary(outcome) == [(INVALID, "path:record.yml", "/due", "pattern", (2, 6))]


@pytest.mark.parametrize(
    ("due", "rejected"),
    [
        ("'2024-02-29'", False),
        ("2024-02-29", False),
        ("'2026-13-45'", True),
        ("'2025-02-29'", True),
        ("'20261219'", True),
        ("soon", True),
    ],
)
def test_a_text_breaking_the_format_of_a_date_is_rejected(
    tmp_path: Path, due: str, rejected: bool
) -> None:
    """The format is checked in a schema reached by a reference, and other formats are not."""
    root = dated_consumer(tmp_path, "dated.schema.yml", f"due: {due}\n")
    (root / "specs/schemas/shared/dates.schema.yml").write_text(
        "$id: dates.schema.yml\n$defs: {day: {type: string, format: date}}\n", encoding="utf-8"
    )
    outcome = validate_repository(root, scope=["record.yml"])
    assert outcome.stopped is None
    found = [(f.rule, f.locus, f.discriminator) for f in outcome.findings]
    assert found == ([(INVALID, "/due", "format")] if rejected else [])


def test_another_format_is_an_annotation(tmp_path: Path) -> None:
    """The verdict on a record depends on no optional package of the JSON Schema library."""
    root = dated_consumer(tmp_path, "dated.schema.yml", "due: soon\n")
    (root / "specs/schemas/shared/dates.schema.yml").write_text(
        "$id: dates.schema.yml\n$defs: {day: {type: string, format: ipv4}}\n", encoding="utf-8"
    )
    assert validate_repository(root, scope=["record.yml"]).findings == []


def test_an_unquoted_date_is_text(tmp_path: Path) -> None:
    """A date written without quotes satisfies a schema of text, and a numeric key is text."""
    record = "due: 2026-11-19\nyears: {2024: 1}\n"
    outcome = validate_repository(dated_consumer(tmp_path, "dated.schema.yml", record))
    assert outcome == Outcome()


@pytest.mark.parametrize("target", ["absent.schema.yml", "../../../outside.schema.yml"])
def test_a_reference_reaching_no_schema_stops_the_check(tmp_path: Path, target: str) -> None:
    """A reference to an absent file, or to a file outside the root, stops with status 2."""
    (tmp_path / "outside.schema.yml").write_text("{}\n", encoding="utf-8")
    root = dated_consumer(tmp_path / "consumer", "dated.schema.yml", "due: soon\n")
    (root / "specs/schemas/dated.schema.yml").write_text(
        f"properties: {{due: {{$ref: '{target}'}}}}\n", encoding="utf-8"
    )
    status, run = sarif_run(root)
    assert status == 2 and "results" not in run
    message = run["invocations"][0]["toolExecutionNotifications"][0]["message"]["text"]
    assert "test:dated@1" in message and target.rsplit("/", maxsplit=1)[-1] in message


OUTSIDE = "config/anagraphe/anagraphe.yml"
"""A place of the configuration of Anagraphe outside the places that Hodegos searches: a subfolder
of `config/`, which is not searched."""


def consumer_outside(root: Path) -> Path:
    """Write a consumer whose configuration of Anagraphe lies at `OUTSIDE`."""
    consumer(root)
    (root / OUTSIDE).parent.mkdir(parents=True)
    (root / "anagraphe.yml").rename(root / OUTSIDE)
    return root


def sarif_run(root: Path, *options: str) -> tuple[int, dict]:
    """Run the command with a SARIF report; return its status and the run of its log."""
    log = root / "build" / "validate.sarif"
    result = CliRunner().invoke(
        app,
        ["validate", "--root", str(root), *options, "--format", "sarif", "--output", str(log)],
    )
    document = json.loads(log.read_text(encoding="utf-8"))
    assert violations(document) == []
    return result.exit_code, document["runs"][0]


def test_the_option_names_a_configuration_outside_the_places(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--anagraphe-config`, read from the current folder, gives the registry and the bindings."""
    root = consumer_outside(tmp_path / "outside")
    monkeypatch.chdir(root)
    status, run = sarif_run(root, "--anagraphe-config", OUTSIDE)
    assert status == 1
    assert ("record/invalid", "bad.yml") in {
        (result["ruleId"], result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
        for result in run["results"]
    }
    outcome = validate_repository(root, config=Path(OUTSIDE))
    assert outcome.stopped is None
    plain = validate_repository(consumer(tmp_path / "plain"))
    assert {item for item in summary(outcome) if item[1] != f"path:{OUTSIDE}"} == {
        item for item in summary(plain) if item[1] != "path:anagraphe.yml"
    }


def test_without_the_option_no_registry_is_declared(tmp_path: Path) -> None:
    """Without the option, the configuration outside the places is not read."""
    status, run = sarif_run(consumer_outside(tmp_path))
    assert status == 2
    notification = run["invocations"][0]["toolExecutionNotifications"][0]["message"]["text"]
    assert "declares no schema registry" in notification


def test_an_absent_file_named_by_the_option_stops_the_check(tmp_path: Path) -> None:
    """A missing file stops the check as an invalid configuration of Anagraphe does."""
    root = consumer(tmp_path)
    status, run = sarif_run(root, "--anagraphe-config", str(root / "config/absent.yml"))
    assert status == 2
    invocation = run["invocations"][0]
    assert invocation["executionSuccessful"] is False and "results" not in run
    assert "config/absent.yml" in invocation["toolExecutionNotifications"][0]["message"]["text"]


NOTE = """\
$schema: https://json-schema.org/draft/2020-12/schema
$id: note.schema.yml
type: object
required: [role]
properties:
  role: {enum: [index, study, memo]}
  due: {type: string}
anyOf:
  - required: [role]
    properties:
      role: {const: study}
      year: {type: integer}
  - properties:
      role: {not: {const: study}}
unevaluatedProperties: false
"""
"""A metadata schema closed over the keys of every note and the keys of each role."""

NOTED = ANAGRAPHE + "indexes:\n  entry_point: _index.md\n  metadata_schema: specs/note.schema.yml\n"
"""A configuration of Anagraphe naming the metadata schema."""

NOTES = {
    "notes/good.md": "---\nrole: study\nyear: 2024\n---\nbody\n",
    "notes/bad.md": "---\nrole: memo\nyear: 2024\nit's: 1\ndue: 2026-01-02\n---\nbody\n",
    "notes/empty.md": "body\n",
    "notes/value.md": "---\nrole: diary\n---\nbody\n",
}


def noted_consumer(root: Path, anagraphe: str = NOTED) -> Path:
    """Write a consumer whose notes break the metadata schema in each way."""
    consumer(root, anagraphe)
    (root / "specs/note.schema.yml").write_text(NOTE, encoding="utf-8")
    for rel, text in NOTES.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_a_note_naming_no_contract_is_validated_against_the_metadata_schema(
    tmp_path: Path,
) -> None:
    """Each unbound note yields the findings of the metadata schema, one per excluded key; a note
    naming a contract, and a YAML record naming none, are left to the rules of the binding."""
    outcome = validate_repository(noted_consumer(tmp_path), ["notes", "unbound.yml"])
    assert outcome.stopped is None
    assert summary(outcome) == [
        (FRONTMATTER, "path:notes/bad.md", "/year", "unevaluatedProperties", (3, 7)),
        (FRONTMATTER, "path:notes/bad.md", "/it's", "unevaluatedProperties", (4, 7)),
        (FRONTMATTER, "path:notes/empty.md", "/role", "required", None),
        (INVALID, "path:notes/note.md", "/title", "type", (3, 8)),
        (FRONTMATTER, "path:notes/value.md", "/role", "enum", (2, 7)),
    ]
    assert violations(sarif_log(outcome)) == []


def test_without_a_metadata_schema_an_unbound_note_is_skipped(tmp_path: Path) -> None:
    """A consumer naming no metadata schema receives no finding on its unbound notes."""
    outcome = validate_repository(noted_consumer(tmp_path, ANAGRAPHE), ["notes"])
    assert [finding.path for finding in outcome.findings] == ["notes/note.md"]


@pytest.mark.parametrize(
    ("schema", "reason"),
    [
        (None, "note.schema.yml: the schema cannot be read"),
        ("type: 3\n", "metadata schema specs/note.schema.yml is invalid"),
    ],
    ids=["absent", "invalid"],
)
def test_an_unusable_metadata_schema_stops_the_check(
    tmp_path: Path, schema: str | None, reason: str
) -> None:
    """The check stops, and names the metadata schema, when it cannot be read or is invalid."""
    root = noted_consumer(tmp_path)
    path = root / "specs/note.schema.yml"
    if schema is None:
        path.unlink()
    else:
        path.write_text(schema, encoding="utf-8")
    outcome = validate_repository(root)
    assert outcome.stopped is not None and reason in outcome.stopped


SOURCE = {
    "oneOf": [
        {
            "type": "object",
            "required": ["kind", "tag"],
            "additionalProperties": False,
            "properties": {"kind": {"const": "release"}, "tag": {"type": "string"}},
        },
        {
            "type": "object",
            "required": ["kind", "commit"],
            "additionalProperties": False,
            "properties": {
                "kind": {"const": "commit"},
                "commit": {"type": "string"},
                "paths": {
                    "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]
                },
            },
        },
        {"const": "none"},
    ]
}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("{kind: release}", [("/source/tag", "required")]),
        (
            "{kind: commit, commit: 3, extra: 1}",
            [
                ("/source/extra", "additionalProperties"),
                ("/source/commit", "type"),
            ],
        ),
        ("{kind: commit, commit: a, paths: [a, 2]}", [("/source/paths/1", "type")]),
        ("{kind: commit, commit: a, paths: 2}", [("/source/paths", "anyOf")]),
        ("{kind: other}", [("/source", "oneOf")]),
        ("{tag: a}", [("/source", "oneOf")]),
        ("absent", [("/source", "oneOf")]),
        ("none", []),
    ],
    ids=[
        "missing key",
        "two errors",
        "nested union",
        "no type admitted",
        "unknown constant",
        "no constant",
        "unknown scalar",
        "valid",
    ],
)
def test_a_failed_union_reports_the_branch_meant_by_the_value(
    tmp_path: Path, source: str, expected: list[tuple[str, str]]
) -> None:
    """The type and the constants of a value select the branch whose errors are reported."""
    root = consumer(tmp_path)
    schema = {**ITEM, "properties": {**ITEM["properties"], "source": SOURCE}}  # type: ignore[dict-item]
    (root / "specs/schemas/item.schema.json").write_text(json.dumps(schema), encoding="utf-8")
    (root / "union.yml").write_text(
        f"_schema: test:item@1\ntitle: Union\nsource: {source}\n", encoding="utf-8"
    )
    outcome = validate_repository(root, scope=["union.yml"])
    assert outcome.stopped is None
    assert [(f.locus, f.discriminator) for f in outcome.findings] == expected


def test_a_value_satisfying_several_branches_is_reported_whole(tmp_path: Path) -> None:
    """A `oneOf` satisfied twice names no branch at fault."""
    root = consumer(tmp_path)
    twice = {"oneOf": [{"type": "string"}, {"minLength": 1}]}
    schema = {**ITEM, "properties": {**ITEM["properties"], "source": twice}}  # type: ignore[dict-item]
    (root / "specs/schemas/item.schema.json").write_text(json.dumps(schema), encoding="utf-8")
    (root / "union.yml").write_text("_schema: test:item@1\ntitle: U\nsource: a\n", encoding="utf-8")
    (finding,) = validate_repository(root, scope=["union.yml"]).findings
    assert (finding.locus, finding.discriminator) == ("/source", "oneOf")
