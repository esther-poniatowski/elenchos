"""Tests of the configuration and suppressions formats, and of their agreement with the published
JSON Schemas."""

import copy
import json
from pathlib import Path
from typing import Any, Callable

import pytest

from elenchos_profile import ProfileError
from elenchos_profile._sarif import check_log

from elenchos.config import (
    DEFAULT_EXIT_CODES,
    Check,
    Policy,
    discover_configuration,
    discover_root,
    parse_configuration,
)
from elenchos.errors import ConfigurationError
from elenchos.suppressions import parse_suppressions, write_suppressions

SPECS = Path(__file__).parents[2] / "specs"
SCHEMAS = Path(__file__).parents[2] / "src" / "elenchos" / "schemas"
ROOT = Path("/consumer")
CONFIG_PATH = ROOT / "config" / "elenchos.toml"

VALID_CONFIGURATION: dict[str, Any] = {
    "_schema": "elenchos:configuration@3",
    "output": "build/gate.sarif",
    "suppressions": "specs/suppressions.json",
    "policy": {"block": ["error"], "rules": {"terms|terms/advice": []}},
    "checks": {
        "links": {"command": ["check-links"], "log": "logs/links.sarif"},
        "terms": {
            "command": ["check-terms", "--sarif"],
            "log": "logs/terms.sarif",
            "exit_codes": [0],
            "block": ["error", "warning"],
        },
    },
}

VALID_SUPPRESSIONS: dict[str, Any] = {
    "_schema": "elenchos:suppressions@1",
    "suppressions": [
        {
            "identity": "lab|links/broken|path:a.md|link:b.md",
            "justification": "tolerated when the gate started",
            "date": "2026-10-15",
            "author": "Esther Poniatowski",
        },
        {"identity": "lab|links/broken|path:a.md|link:b.md||2", "justification": "twice"},
    ],
}


def edited(base: dict[str, Any], edit: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    """A deep copy of a document after one edit."""
    document = copy.deepcopy(base)
    edit(document)
    return document


# Each edit breaks a rule that both the loader and the published schema state.
CONFIGURATION_EDITS: dict[str, Callable[[dict[str, Any]], None]] = {
    "unknown-key": lambda d: d.update(extra=1),
    "version-2": lambda d: d.update(version=2),
    "retired-root": lambda d: d.update(root=".."),
    "old-key": lambda d: (d.pop("_schema"), d.update(version=3)),
    "no-schema": lambda d: d.pop("_schema"),
    "wrong-schema": lambda d: d.update(_schema="elenchos:configuration@2"),
    "other-tool-schema": lambda d: d.update(_schema="lab:configuration@2"),
    "unknown-scope": lambda d: d["checks"]["links"].update(scope="all"),
    "bad-rename-rule": lambda d: d.update(renames={"rules": {"a|b": "c"}}),
    "bad-rename-resource": lambda d: d.update(
        renames={"resources": {"docs/a.md": "path:docs/b.md"}}
    ),
    "no-policy-block": lambda d: d["policy"].pop("block"),
    "unknown-level": lambda d: d["policy"].update(block=["fatal"]),
    "repeated-level": lambda d: d["policy"].update(block=["error", "error"]),
    "bad-rule-key": lambda d: d["policy"]["rules"].update({"terms/advice": []}),
    "no-check": lambda d: d.update(checks={}),
    "bad-check-name": lambda d: d["checks"].update({"Links": d["checks"]["links"]}),
    "empty-command": lambda d: d["checks"]["links"].update(command=[]),
    "boolean-exit-code": lambda d: d["checks"]["links"].update(exit_codes=[True]),
    "unknown-check-key": lambda d: d["checks"]["links"].update(shell=True),
}

SUPPRESSION_EDITS: dict[str, Callable[[dict[str, Any]], None]] = {
    "unknown-key": lambda d: d.update(extra=1),
    "version-2": lambda d: d.update(version=2),
    "old-key": lambda d: (d.pop("_schema"), d.update(version=1)),
    "no-schema": lambda d: d.pop("_schema"),
    "wrong-schema": lambda d: d.update(_schema="elenchos:suppressions@9"),
    "other-tool-schema": lambda d: d.update(_schema="elenchos:configuration@3"),
    "no-justification": lambda d: d["suppressions"][0].pop("justification"),
    "blank-justification": lambda d: d["suppressions"][0].update(justification="  "),
    "bad-date": lambda d: d["suppressions"][0].update(date="15/10/2026"),
    "unknown-entry-key": lambda d: d["suppressions"][0].update(reason="x"),
}


# --- Configuration ----------------------------------------------------------------------------


def test_valid_configuration_resolves_paths_against_the_root() -> None:
    """Relative paths resolve against the root, not against the folder of the file."""
    configuration = parse_configuration(VALID_CONFIGURATION, CONFIG_PATH, ROOT)
    root = ROOT.resolve()
    assert configuration.root == root
    assert configuration.output == root / "build" / "gate.sarif"
    assert configuration.checks[0].log == root / "logs" / "links.sarif"
    assert configuration.checks[0].exit_codes == DEFAULT_EXIT_CODES
    assert configuration.relative(configuration.path) == "config/elenchos.toml"


def test_output_and_logs_default_to_the_build_folder_of_the_tool() -> None:
    """Without `output` and `log`, the results go to `build/elenchos/`, one log per check name."""

    def edit(document: dict[str, Any]) -> None:
        document.pop("output")
        document["checks"]["links"].pop("log")

    configuration = parse_configuration(edited(VALID_CONFIGURATION, edit), CONFIG_PATH, ROOT)
    root = ROOT.resolve()
    assert configuration.output == root / "build" / "elenchos" / "gate.sarif"
    assert configuration.checks[0].log == root / "build" / "elenchos" / "links.sarif"
    assert configuration.checks[1].log == root / "logs" / "terms.sarif"


def test_the_placeholder_names_the_log_in_each_argument() -> None:
    """`{log}` is replaced by the absolute path of the log, inside any argument of the command."""
    check = Check("links", ("check-links", "--output={log}", "{log}", "--root"), Path("/r/l.sarif"))
    assert check.arguments == ("check-links", "--output=/r/l.sarif", "/r/l.sarif", "--root")
    assert check.command == ("check-links", "--output={log}", "{log}", "--root")


def test_checks_keep_the_order_of_the_file() -> None:
    """Checks run in the order in which the file declares them."""
    configuration = parse_configuration(VALID_CONFIGURATION, CONFIG_PATH, ROOT)
    assert [check.name for check in configuration.checks] == ["links", "terms"]


@pytest.mark.parametrize("case", sorted(CONFIGURATION_EDITS))
def test_invalid_configuration_is_rejected(case: str) -> None:
    """Each planted breach of the format is rejected by the loader."""
    with pytest.raises(ConfigurationError):
        parse_configuration(
            edited(VALID_CONFIGURATION, CONFIGURATION_EDITS[case]), CONFIG_PATH, ROOT
        )


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.update(suppressions="../outside.json"),
        lambda d: d["checks"]["terms"].update(log="logs/links.sarif"),
        lambda d: d.update(output="logs/links.sarif"),
        lambda d: (d.pop("output"), d["checks"].update(gate={"command": ["check-gate"]})),
        lambda d: (
            d["checks"]["links"].pop("log"),
            d["checks"]["terms"].update(log="build/elenchos/links.sarif"),
        ),
    ],
    ids=[
        "suppressions-outside",
        "shared-log",
        "output-is-a-log",
        "default-output-is-a-default-log",
        "log-is-a-default-log",
    ],
)
def test_path_rules_beyond_the_schema_are_rejected(edit: Callable[[dict[str, Any]], None]) -> None:
    """The loader rejects the path rules that a JSON Schema cannot state."""
    with pytest.raises(ConfigurationError):
        parse_configuration(edited(VALID_CONFIGURATION, edit), CONFIG_PATH, ROOT)


def test_a_root_that_excludes_the_configuration_file_is_rejected() -> None:
    """The gate names the configuration file as a resource under the root, so it lies there."""
    with pytest.raises(ConfigurationError, match="does not contain"):
        parse_configuration(VALID_CONFIGURATION, CONFIG_PATH, ROOT / "sub")


# --- Format 4: folders of logs and levels of resources ----------------------------------------

VALID_CONFIGURATION_4: dict[str, Any] = {
    **copy.deepcopy(VALID_CONFIGURATION),
    "_schema": "elenchos:configuration@4",
    "policy": {
        "block": ["error"],
        "rules": {"terms|terms/advice": []},
        "resources": {"path:projects/": ["error"], "path:projects/a/": [], "path:a.md": []},
    },
}
VALID_CONFIGURATION_4["checks"]["jobs"] = {
    "command": ["run-jobs", "--output", "{logs}/_job.sarif"],
    "logs": "build/elenchos/jobs",
    "exit_codes": [0, 1],
}

# Each edit breaks a rule of format 4 that both the loader and the published schema state.
FORMAT_4_EDITS: dict[str, Callable[[dict[str, Any]], None]] = {
    "id-resource-key": lambda d: d["policy"]["resources"].update({"id:item-ab12": []}),
    "bare-resource-key": lambda d: d["policy"]["resources"].update({"projects/b/": []}),
    "resource-unknown-level": lambda d: d["policy"]["resources"].update({"path:b.md": ["fatal"]}),
    "log-and-logs": lambda d: d["checks"]["jobs"].update(log="build/jobs.sarif"),
    "empty-logs": lambda d: d["checks"]["jobs"].update(logs=""),
}


def test_format_4_reads_the_folder_of_logs_and_the_levels_of_resources() -> None:
    """A check of format 4 may read a folder of logs, and the policy may key levels by resource."""
    configuration = parse_configuration(VALID_CONFIGURATION_4, CONFIG_PATH, ROOT)
    jobs = configuration.checks[-1]
    assert jobs.log is None
    assert jobs.logs == ROOT.resolve() / "build" / "elenchos" / "jobs"
    assert jobs.arguments == ("run-jobs", "--output", f"{jobs.logs}/_job.sarif")
    assert configuration.policy.resources["path:projects/a/"] == frozenset()


@pytest.mark.parametrize("case", sorted(FORMAT_4_EDITS))
def test_invalid_format_4_configuration_is_rejected(case: str) -> None:
    """Each planted breach of format 4 is rejected by the loader."""
    with pytest.raises(ConfigurationError):
        parse_configuration(edited(VALID_CONFIGURATION_4, FORMAT_4_EDITS[case]), CONFIG_PATH, ROOT)


@pytest.mark.parametrize("case", sorted(FORMAT_4_EDITS))
def test_configuration_schema_4_rejects_what_the_loader_rejects(case: str) -> None:
    """The published schema of format 4 rejects each planted breach of format 4."""
    document = edited(VALID_CONFIGURATION_4, FORMAT_4_EDITS[case])
    assert not schema_accepts("configuration.v4.schema.json", document)


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["checks"]["jobs"].update(command=["run-jobs", "{log}"]),
        lambda d: d["checks"]["links"].update(command=["check-links", "{logs}"]),
        lambda d: d["checks"]["links"].update(log="build/elenchos/jobs/links.sarif"),
        lambda d: d.update(output="build/elenchos/jobs/gate.sarif"),
        lambda d: d["checks"].update(other={"command": ["x"], "logs": "build/elenchos/jobs"}),
        lambda d: d["checks"]["links"].update(log="build/elenchos/jobs"),
    ],
    ids=[
        "log-placeholder-with-logs",
        "logs-placeholder-without-logs",
        "log-in-a-folder-of-logs",
        "output-in-a-folder-of-logs",
        "shared-folder-of-logs",
        "log-is-a-folder-of-logs",
    ],
)
def test_format_4_rules_beyond_the_schema_are_rejected(
    edit: Callable[[dict[str, Any]], None],
) -> None:
    """The loader rejects the rules of format 4 that a JSON Schema cannot state."""
    with pytest.raises(ConfigurationError):
        parse_configuration(edited(VALID_CONFIGURATION_4, edit), CONFIG_PATH, ROOT)


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["checks"]["links"].update(logs="build/links"),
        lambda d: d["policy"].update(resources={"path:a.md": []}),
    ],
    ids=["logs", "policy-resources"],
)
def test_format_3_names_the_format_that_admits_a_key_of_format_4(
    edit: Callable[[dict[str, Any]], None],
) -> None:
    """A file of format 3 that holds a key of format 4 is told to declare format 4."""
    with pytest.raises(ConfigurationError, match="of format 4") as excinfo:
        parse_configuration(edited(VALID_CONFIGURATION, edit), CONFIG_PATH, ROOT)
    assert '_schema = "elenchos:configuration@4"' in str(excinfo.value)
    assert not schema_accepts("configuration.v3.schema.json", edited(VALID_CONFIGURATION, edit))


def test_format_3_is_still_read_by_the_loader_and_the_schema_of_format_4_rejects_it() -> None:
    """A file of format 3 keeps its meaning; the schema of format 4 admits only format 4."""
    assert parse_configuration(VALID_CONFIGURATION, CONFIG_PATH, ROOT).policy.resources == {}
    assert not schema_accepts("configuration.v4.schema.json", VALID_CONFIGURATION)


def test_the_longest_resource_key_decides_below_the_rule() -> None:
    """Precedence: the rule, the longest matching resource key, the check, the default."""
    configuration = parse_configuration(VALID_CONFIGURATION_4, CONFIG_PATH, ROOT)
    policy, terms = configuration.policy, configuration.checks[1]
    assert policy.blocking_levels("terms", "terms/advice", terms, "path:a.md") == frozenset()
    assert policy.blocking_levels("lab", "x", terms, "path:a.md") == frozenset()
    assert policy.blocking_levels("lab", "x", terms, "path:projects/a/b.md") == frozenset()
    assert policy.blocking_levels("lab", "x", terms, "path:projects/b.md") == {"error"}
    assert policy.blocking_levels("lab", "x", terms, "path:a.md.bak") == {"error", "warning"}
    assert policy.blocking_levels("lab", "x", terms, "id:projects") == {"error", "warning"}
    assert policy.blocking_levels("lab", "x", None, "path:other.md") == {"error"}
    assert Policy(frozenset()).resource_levels("path:a.md") is None


# --- Root and place of the configuration file -------------------------------------------------


def write(root: Path, files: dict[str, str]) -> Path:
    """Write each file below `root`, creating its folders, and return `root`."""
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content, encoding="utf-8")
    return root


def test_the_root_is_the_nearest_folder_upwards_holding_a_configuration_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The search stops at the nearest folder holding the file at one of its places, and falls
    back to the current folder."""
    monkeypatch.delenv("ELENCHOS_ROOT", raising=False)
    outer = write(tmp_path / "outer", {".config/elenchos.toml": "", "notes/b.md": ""})
    inner = write(outer / "inner", {"elenchos.toml": "", "docs/a.md": ""})
    monkeypatch.chdir(inner / "docs")
    assert discover_root() == inner.resolve()
    monkeypatch.chdir(outer / "notes")
    assert discover_root() == outer.resolve()
    monkeypatch.chdir(tmp_path)
    assert discover_root() == tmp_path.resolve()


def test_the_root_comes_from_the_option_then_from_elenchos_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--root` wins over `ELENCHOS_ROOT`, which wins over the search."""
    named = write(tmp_path / "named", {"elenchos.toml": ""})
    found = write(tmp_path / "found", {"elenchos.toml": ""})
    monkeypatch.chdir(found)
    monkeypatch.setenv("ELENCHOS_ROOT", str(named))
    assert discover_root() == named.resolve()
    assert discover_root(Path(".")) == found.resolve()


def test_a_root_that_is_not_a_folder_is_rejected(tmp_path: Path) -> None:
    write(tmp_path, {"file": ""})
    with pytest.raises(ConfigurationError, match="the root is not a folder"):
        discover_root(tmp_path / "file")


@pytest.mark.parametrize(
    "files, place",
    [
        ({"elenchos.toml": ""}, "elenchos.toml"),
        ({".config/elenchos.toml": ""}, ".config/elenchos.toml"),
        ({"config/elenchos.toml": ""}, "config/elenchos.toml"),
    ],
    ids=["root", "dot-config", "config"],
)
def test_the_configuration_is_found_at_each_place(
    tmp_path: Path, files: dict[str, str], place: str
) -> None:
    """Without --config, the file lies at the root, in `.config/`, or in `config/`."""
    root = write(tmp_path, files)
    assert discover_configuration(root) == (root.resolve(), root / place)


@pytest.mark.parametrize(
    "name", [".elenchos.toml", "shared/elenchos.toml"], ids=["dotted", "other-folder"]
)
def test_a_configuration_file_elsewhere_is_not_read(tmp_path: Path, name: str) -> None:
    """A folder that no rule of Hodegos admits, such as `shared/`, is not a place; no place
    holding the file stops the gate, which has no built-in checks."""
    write(tmp_path, {name: ""})
    with pytest.raises(ConfigurationError) as error:
        discover_configuration(tmp_path)
    assert str(error.value) == (
        f"{tmp_path.resolve()}: no configuration: write elenchos.toml at the root, in .config/, "
        "or in config/, or name it with --config"
    )


def test_two_competing_configuration_files_are_rejected(tmp_path: Path) -> None:
    """Two places holding a file is an error naming both."""
    write(tmp_path, {"config/elenchos.toml": "", "elenchos.toml": ""})
    with pytest.raises(ConfigurationError) as error:
        discover_configuration(tmp_path)
    assert str(tmp_path / "config" / "elenchos.toml") in str(error.value)
    assert str(tmp_path / "elenchos.toml") in str(error.value)


def test_a_file_named_by_config_is_read_from_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file named by --config wins over the places of the root, and resolves against the
    current folder, not against the root."""
    root = write(tmp_path / "consumer", {"elenchos.toml": "", "settings/other.toml": ""})
    monkeypatch.chdir(root / "settings")
    assert discover_configuration(root, Path("other.toml"))[1] == root / "settings" / "other.toml"
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigurationError, match="no configuration file at"):
        discover_configuration(root, Path("other.toml"))


def test_an_absent_file_named_by_config_is_rejected(tmp_path: Path) -> None:
    """A file named by --config and absent is an error, even when a default file exists."""
    write(tmp_path, {"elenchos.toml": ""})
    with pytest.raises(ConfigurationError, match="no configuration file at"):
        discover_configuration(tmp_path, tmp_path / "missing.toml")


# --- Suppressions -----------------------------------------------------------------------------


def test_valid_suppressions_are_keyed_by_identity() -> None:
    """Entries are keyed by identity, in the order of the file."""
    entries = parse_suppressions(VALID_SUPPRESSIONS, Path("s.json"))
    assert list(entries) == [entry["identity"] for entry in VALID_SUPPRESSIONS["suppressions"]]


@pytest.mark.parametrize("case", sorted(SUPPRESSION_EDITS))
def test_invalid_suppressions_are_rejected(case: str) -> None:
    """Each planted breach of the format is rejected by the loader."""
    with pytest.raises(ConfigurationError):
        parse_suppressions(edited(VALID_SUPPRESSIONS, SUPPRESSION_EDITS[case]), Path("s.json"))


@pytest.mark.parametrize(
    "identity",
    [
        "lab|links/broken|path:a.md|link:b.md|",
        "lab|links/broken|path:a.md|||1",
        "lab|links/broken|a.md",
    ],
)
def test_non_canonical_identity_is_rejected(identity: str) -> None:
    """An identity that is not the canonical string of an identity is rejected."""
    document = edited(VALID_SUPPRESSIONS, lambda d: d["suppressions"][0].update(identity=identity))
    with pytest.raises(ConfigurationError):
        parse_suppressions(document, Path("s.json"))


def test_repeated_identity_is_rejected() -> None:
    """Two entries naming one identity are rejected."""
    document = edited(
        VALID_SUPPRESSIONS,
        lambda d: d["suppressions"][1].update(identity=d["suppressions"][0]["identity"]),
    )
    with pytest.raises(ConfigurationError):
        parse_suppressions(document, Path("s.json"))


# --- Agreement with the published schemas -----------------------------------------------------


def schema_accepts(name: str, document: dict[str, Any]) -> bool:
    """Whether the published JSON Schema `name` accepts a document."""
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((SCHEMAS / name).read_text())
    return bool(jsonschema.Draft202012Validator(schema).is_valid(document))


def test_configuration_schema_accepts_the_default_places() -> None:
    """The published configuration schema accepts a file without `output` and without `log`."""

    def edit(document: dict[str, Any]) -> None:
        document.pop("output")
        document["checks"]["links"].pop("log")
        document["checks"]["links"]["command"] = ["check-links", "--output", "{log}"]

    assert schema_accepts("configuration.v3.schema.json", edited(VALID_CONFIGURATION, edit))


def test_schemas_accept_the_valid_documents() -> None:
    """The published schemas accept the documents that the loaders accept."""
    assert schema_accepts("configuration.v3.schema.json", VALID_CONFIGURATION)
    assert schema_accepts("configuration.v4.schema.json", VALID_CONFIGURATION_4)
    assert schema_accepts("suppressions.v1.schema.json", VALID_SUPPRESSIONS)


@pytest.mark.parametrize("case", sorted(CONFIGURATION_EDITS))
def test_configuration_schema_rejects_what_the_loader_rejects(case: str) -> None:
    """The published configuration schemas reject each planted breach, in both formats."""
    document = edited(VALID_CONFIGURATION, CONFIGURATION_EDITS[case])
    assert not schema_accepts("configuration.v3.schema.json", document)
    document = edited(VALID_CONFIGURATION_4, CONFIGURATION_EDITS[case])
    assert not schema_accepts("configuration.v4.schema.json", document)


@pytest.mark.parametrize("case", sorted(CONFIGURATION_EDITS))
def test_format_4_loader_rejects_each_breach_of_format_3(case: str) -> None:
    """Each planted breach of format 3 is a breach of format 4 too."""
    with pytest.raises(ConfigurationError):
        parse_configuration(
            edited(VALID_CONFIGURATION_4, CONFIGURATION_EDITS[case]), CONFIG_PATH, ROOT
        )


@pytest.mark.parametrize("case", sorted(SUPPRESSION_EDITS))
def test_suppressions_schema_rejects_what_the_loader_rejects(case: str) -> None:
    """The published suppressions schema rejects each planted breach."""
    document = edited(VALID_SUPPRESSIONS, SUPPRESSION_EDITS[case])
    assert not schema_accepts("suppressions.v1.schema.json", document)


# --- Log validation ---------------------------------------------------------------------------


def test_identity_vectors_satisfy_the_log_validation() -> None:
    """Every identity vector, a conforming log, passes the validation of the runner."""
    for vector in json.loads((SPECS / "vectors" / "identity.json").read_text()):
        check_log(vector["log"])


def conforming_log() -> dict[str, Any]:
    """A log of one run holding one conforming result."""
    result = {
        "ruleId": "links/broken",
        "level": "error",
        "message": {"text": "broken"},
        "locations": [{"logicalLocations": [{"name": "path:a.md#link:b.md"}]}],
    }
    return {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "t"}}, "results": [result]}]}


LOG_EDITS: dict[str, Callable[[dict[str, Any]], None]] = {
    "version-2.0.0": lambda d: d.update(version="2.0.0"),
    "no-runs": lambda d: d.update(runs=[]),
    "no-results": lambda d: d["runs"][0].pop("results"),
    "gate-driver": lambda d: d["runs"][0]["tool"]["driver"].update(name="elenchos"),
    "uppercase-driver": lambda d: d["runs"][0]["tool"]["driver"].update(name="Tool"),
    "level-none": lambda d: d["runs"][0]["results"][0].update(level="none"),
    "no-level": lambda d: d["runs"][0]["results"][0].pop("level"),
    "no-message-text": lambda d: d["runs"][0]["results"][0].update(message={"id": "m"}),
    "producer-suppressions": lambda d: d["runs"][0]["results"][0].update(suppressions=[]),
    "producer-identity": lambda d: d["runs"][0]["results"][0].update(
        fingerprints={"elenchos/v1": "t|links/broken|path:a.md"}
    ),
}


def test_conforming_log_passes() -> None:
    """The planted conforming log passes the validation."""
    check_log(conforming_log())


@pytest.mark.parametrize("case", sorted(LOG_EDITS))
def test_log_breaking_a_rule_of_the_verdict_is_rejected(case: str) -> None:
    """A log without version 2.1.0, runs, results, an admitted level or a message text, or
    holding an object that only the gate writes, is rejected."""
    with pytest.raises(ProfileError):
        check_log(edited(conforming_log(), LOG_EDITS[case]))


# --- The `_schema` key ------------------------------------------------------------------------


def test_configuration_declares_its_identifier_as_the_first_key() -> None:
    """The accepted form names the format in `_schema`, first in the document."""
    configuration = parse_configuration(VALID_CONFIGURATION, CONFIG_PATH, ROOT)
    assert configuration.path == CONFIG_PATH.resolve()
    assert next(iter(VALID_CONFIGURATION)) == "_schema"


@pytest.mark.parametrize(
    ("edit", "name"),
    [
        (lambda d: d.pop("_schema"), "absent"),
        (lambda d: d.update(_schema="elenchos:configuration@2"), "wrong"),
    ],
    ids=["absent", "wrong"],
)
def test_configuration_names_the_expected_identifier(
    edit: Callable[[dict[str, Any]], None], name: str
) -> None:
    """An absent or a wrong `_schema` stops the run and names the expected value."""
    with pytest.raises(ConfigurationError, match="_schema") as excinfo:
        parse_configuration(edited(VALID_CONFIGURATION, edit), CONFIG_PATH, ROOT)
    assert "elenchos:configuration@4" in str(excinfo.value), name


def test_configuration_with_the_old_key_names_the_value_to_write() -> None:
    """The former key `version` is rejected with the assignment that replaces it."""
    document = edited(VALID_CONFIGURATION, lambda d: (d.pop("_schema"), d.update(version=3)))
    with pytest.raises(ConfigurationError, match='_schema = "elenchos:configuration@4"'):
        parse_configuration(document, CONFIG_PATH, ROOT)


@pytest.mark.parametrize(
    ("edit", "name"),
    [
        (lambda d: d.pop("_schema"), "absent"),
        (lambda d: d.update(_schema="elenchos:suppressions@9"), "wrong"),
    ],
    ids=["absent", "wrong"],
)
def test_suppressions_name_the_expected_identifier(
    edit: Callable[[dict[str, Any]], None], name: str
) -> None:
    """An absent or a wrong `_schema` stops the run and names the expected value."""
    with pytest.raises(ConfigurationError, match="_schema") as excinfo:
        parse_suppressions(edited(VALID_SUPPRESSIONS, edit), Path("s.json"))
    assert "elenchos:suppressions@1" in str(excinfo.value), name


def test_suppressions_with_the_old_key_name_the_value_to_write() -> None:
    """A suppressions file cannot be regenerated, so the old key is rejected with the fix."""
    document = edited(VALID_SUPPRESSIONS, lambda d: (d.pop("_schema"), d.update(version=1)))
    with pytest.raises(ConfigurationError, match='"_schema": "elenchos:suppressions@1"'):
        parse_suppressions(document, Path("s.json"))


def test_written_suppressions_declare_the_identifier_first(tmp_path: Path) -> None:
    """The writer of the format writes `_schema` as the first key."""
    target = tmp_path / "suppressions.json"
    write_suppressions(parse_suppressions(VALID_SUPPRESSIONS, target).values(), target)
    document = json.loads(target.read_text(encoding="utf-8"))
    assert next(iter(document)) == "_schema"
    assert document["_schema"] == "elenchos:suppressions@1"
    assert "version" not in document
