"""
The check `elenchos validate`: each record against the schema that its binding names, and the
frontmatter of each other note against the metadata schema of the consumer.

A record names its contract under the binding key of the consumer, `_schema` by default. The check
reads the records of the consumer, their binding key and the place of their schema registry through
`anagraphe-read`, from the configuration of Anagraphe at a place of the root or from a file named
by the caller, and reads the registry through the public reader of Kleisis. It then validates each
bound record against the schema of its contract, and the frontmatter of each note naming no
contract against the metadata schema that the configuration names. It writes a findings log in the
profile of Elenchos, under the driver `elenchos-validate`. The specification is
`docs/validation.md`.

Functions
---------
json_data(value) -> Any
    Copy a value into the data model of JSON.
validate_repository(root, scope=None, config=None) -> Outcome
    Validate every bound record and every note of the repository at `root`.
sarif_log(outcome) -> dict
    Write the findings log of a validation.
text_lines(outcome) -> list[str]
    Write the text report of a validation.

Classes
-------
Finding
    One record, or one node of a record, that breaks the rule of the check.
Outcome
    The findings of a validation, or the reason that stopped it.
"""

import datetime
import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import quote, unquote, urljoin, urlsplit

import yaml  # type: ignore[import-untyped]
from anagraphe_read import ConfigurationError as AnagrapheConfigurationError
from anagraphe_read import RecordFile, open_repository
from jsonschema import FormatChecker  # type: ignore[import-untyped]
from jsonschema.exceptions import SchemaError  # type: ignore[import-untyped]
from kleisis.contracts import is_contract_identifier
from kleisis.registry import RegistryError, read_registry
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource, Unresolvable
from referencing.jsonschema import DRAFT202012

from elenchos_profile._ecma import ecma_pattern, python_schema
from elenchos_profile._loci import EntryKeys, keyed_validation, pointer
from elenchos_profile._sarif import DISCRIMINATOR_KEY, location_name

from . import __version__
from .errors import ConfigurationError
from .runner import SARIF_SCHEMA

TOOL = "elenchos-validate"
"""Driver name of the log of the check; `elenchos` names the run of the gate alone."""

MALFORMED = "binding/malformed"
UNREGISTERED = "binding/unregistered"
INVALID = "record/invalid"
FRONTMATTER = "frontmatter/invalid"

RULES: dict[str, str] = {
    MALFORMED: "The binding key of a record holds no contract identifier.",
    UNREGISTERED: "The binding key of a record names a contract absent from the schema registry.",
    INVALID: "A record breaks the schema of the contract that its binding names.",
    FRONTMATTER: "The frontmatter of a note breaks the metadata schema of the consumer.",
}
"""Each rule of the check, with its description; every finding has the level `error`."""

_PROPERTY_KEYWORDS = ("additionalProperties", "unevaluatedProperties")
"""Keywords whose failure is reported at each offending property, rather than at its object."""

_UNION_KEYWORDS = ("anyOf", "oneOf")
"""Keywords whose failure is reported by the errors of the one branch meant by the value."""

_FORMATS = FormatChecker(formats=("date",))
"""Values of `format` checked in a record. The library checks several others only when an optional
package is installed, so that the verdict on a record would depend on the environment."""

_NOTE_SUFFIX = ".md"
"""Suffix of a note, whose record is its frontmatter."""


@dataclass(frozen=True)
class Finding:
    """
    One record, or one node of a record, that breaks the rule of the check.

    Attributes
    ----------
    rule : str
        The rule broken, a key of `RULES`.
    path : str
        The path of the file of the record, relative to the root.
    resource : str
        The resource of the finding, `id:<identifier>` or `path:<path>`.
    locus : str
        The JSON Pointer of the node, with keyed tokens; empty for the whole record.
    discriminator : str
        The keyword of JSON Schema that fails, or the offending binding value.
    message : str
        The explanation.
    position : tuple[int, int] | None
        The line and the column where the node is written, or None for the whole file.
    """

    rule: str
    path: str
    resource: str
    locus: str
    discriminator: str
    message: str
    position: tuple[int, int] | None = None


@dataclass
class Outcome:
    """
    The findings of a validation, or the reason that stopped it.

    Attributes
    ----------
    findings : list[Finding]
        The findings, in the order of the walk of the records.
    stopped : str | None
        Why the validation could not run, None when it ran to completion.
    """

    findings: list[Finding] = field(default_factory=list)
    stopped: str | None = None


def json_data(value: Any) -> Any:
    """
    Copy a value read from YAML or TOML into the data model of JSON, which a schema describes.

    JSON holds no date, and names each property by a string. A date or a time therefore becomes
    its text in ISO form, and a key of another type becomes its text in JSON.

    Examples
    --------
    >>> json_data({"due": [datetime.date(2001, 2, 3)], 2024: 1.5, True: None})
    {'due': ['2001-02-03'], '2024': 1.5, 'true': None}
    """
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {_json_key(key): json_data(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_data(item) for item in value]
    return value


def _json_key(key: Any) -> str:
    """Return the text of a key of a mapping."""
    if isinstance(key, str):
        return key
    text = json_data(key)
    return json.dumps(text) if isinstance(text, (bool, int, float, type(None))) else str(text)


def _located(schema: Any, location: str) -> Any:
    """
    Copy a schema for Python, with each relative `$ref` written from the URI of its file.

    Kleisis reads a relative `$ref` from the folder of its file, whatever `$id` the file declares.
    A reference inside the file, which opens on `#`, stays as written, and a relative `$id` at the
    root is dropped, since the place of the file identifies the schema.

    Examples
    --------
    >>> _located({"$id": "a.json", "$ref": "b.json#/x", "not": {"$ref": "#/y"}}, "file:///s/a.json")
    {'$ref': 'file:///s/b.json#/x', 'not': {'$ref': '#/y'}}
    """

    def absolute(reference: str) -> bool:
        return bool(urlsplit(reference).scheme)

    def locate(reference: str) -> str:
        if reference.startswith("#") or absolute(reference):
            return reference
        return urljoin(location, reference)

    copied = python_schema(schema, locate)
    if isinstance(copied, dict) and not absolute(str(copied.get("$id", ""))):
        copied.pop("$id", None)
    return copied


def _load(path: Path) -> Any:
    """Read the schema of a JSON or YAML file, its patterns rewritten for Python and its relative
    references for its place; raise `ConfigurationError` when the file cannot be read."""
    try:
        text = path.read_text(encoding="utf-8")
        schema = json.loads(text) if path.suffix == ".json" else json_data(yaml.safe_load(text))
    except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError) as error:
        raise ConfigurationError(f"{path}: the schema cannot be read: {error}") from error
    return _located(schema, path.resolve().as_uri())


def _retriever(root: Path) -> Callable[[str], Resource]:
    """Return the function that reads a schema of the root by the URI of its file."""
    base = root.resolve()

    def retrieve(uri: str) -> Resource:
        parts = urlsplit(uri)
        path = Path(unquote(parts.path)).resolve()
        if parts.scheme != "file" or not path.is_relative_to(base) or not path.is_file():
            raise NoSuchResource(uri)
        return Resource.from_contents(_load(path), default_specification=DRAFT202012)

    return retrieve


@dataclass
class _Schemas:
    """The schemas of a registry, each read once, and the resources of their closure."""

    root: Path
    contracts: Mapping[str, PurePosixPath]
    registry: Registry = field(default_factory=Registry)
    loaded: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def read(cls, root: Path, registry_path: Path) -> "_Schemas":
        """Read the registry at `registry_path` and the resources that it lists."""
        try:
            registry = read_registry(registry_path)
        except RegistryError as error:
            raise ConfigurationError(f"{registry_path}: {error}") from error
        resources = [
            (
                identifier,
                Resource.from_contents(_load(root / rel), default_specification=DRAFT202012),
            )
            for identifier, rel in registry.resources.items()
        ]
        # The stubs of referencing declare no argument `retrieve`, which its class takes.
        schemas: Registry = Registry(retrieve=_retriever(root))  # type: ignore[call-arg]
        return cls(root, registry.schemas, schemas.with_resources(resources))

    def schema(self, contract: str) -> Any:
        """Return the schema of a registered contract."""
        if contract not in self.loaded:
            self.loaded[contract] = _load(self.root / self.contracts[contract])
        return self.loaded[contract]


def _resource(record: RecordFile) -> str:
    """Return the resource of a record: its declared identifier, else its path."""
    return f"id:{record.identifier}" if record.identifier else f"path:{record.path}"


def _in_scope(path: str, scope: Sequence[str] | None) -> bool:
    """Whether a repository-relative path lies in a scope of files or folders."""
    if scope is None:
        return True
    return any(
        item in (".", "") or path == item or path.startswith(item.rstrip("/") + "/")
        for item in scope
    )


def _record_findings(record: RecordFile, binding: str, schemas: _Schemas) -> list[Finding]:
    """Return the findings of one record whose binding key holds a value."""
    value = record.data.get(binding)
    resource = _resource(record)
    place = record.position([binding])
    if not is_contract_identifier(value):
        return [
            Finding(
                MALFORMED,
                record.path,
                resource,
                pointer([binding]),
                str(value),
                f"{binding} holds {value!r}, which is no contract identifier",
                place,
            )
        ]
    if value not in schemas.contracts:
        return [
            Finding(
                UNREGISTERED,
                record.path,
                resource,
                pointer([binding]),
                str(value),
                f"{binding} names {value}, which the schema registry does not hold",
                place,
            )
        ]
    contract = str(value)
    return _schema_findings(
        record, INVALID, schemas.schema(contract), f"the schema of {contract}", schemas.registry
    )


def _schema_findings(
    record: RecordFile, rule: str, schema: Any, name: str, registry: Registry
) -> list[Finding]:
    """Return the findings of one record against a schema, under a rule; `name` names the schema in
    the message of a `ConfigurationError`, raised when the schema cannot be applied."""
    try:
        keys, errors = keyed_validation(json_data(record.data), schema, registry, _FORMATS)
    except SchemaError as error:
        raise ConfigurationError(f"{name} is invalid: {error.message}") from error
    except Unresolvable as error:
        raise ConfigurationError(
            f"{name} holds a reference that reaches no schema: {error.ref}"
        ) from error
    return [
        finding
        for error in errors
        for cause in _nearest_causes(error)
        for finding in _error_findings(record, rule, keys, cause)
    ]


def _nearest_causes(error: Any) -> list[Any]:
    """Return the errors of the branch meant by a value that satisfies no branch of a union, or the
    error itself.

    A branch is excluded when it rejects the type of the value, or the constant that it requires of
    the value or of one of its properties, such as `kind`. The value means the one branch that
    remains. When none or several remain, the failure concerns the whole union. The errors of the
    branch are read in the same way, since they may come from a union in their turn.
    """
    if error.validator not in _UNION_KEYWORDS:
        return [error]
    branches: dict[Any, list[Any]] = {}
    for nested in error.context:
        branches.setdefault(nested.relative_schema_path[0], []).append(nested)
    meant = [errors for errors in branches.values() if not any(map(_excludes, errors))]
    if len(meant) != 1:
        return [error]
    return [cause for nested in meant[0] for cause in _nearest_causes(nested)]


def _excludes(error: Any) -> bool:
    """Whether an error of a branch shows that the value means another branch."""
    depth = len(error.relative_path)
    return (error.validator == "type" and not depth) or (error.validator == "const" and depth <= 1)


def _error_findings(record: RecordFile, rule: str, keys: EntryKeys, error: Any) -> list[Finding]:
    """Return the findings of one error of the validator under a rule, one per offending property
    when the error names several."""
    resource = _resource(record)
    path = list(error.absolute_path)
    keyword = str(error.validator)
    instance = error.instance
    if keyword == "required" and isinstance(instance, Mapping):
        # The validator reports each missing property in its own error, whose message opens on
        # the repr of the property.
        missing = [name for name in error.validator_value if name not in instance]
        name = next((name for name in missing if error.message.startswith(repr(name))), None)
        if name is not None:
            return [
                Finding(
                    rule,
                    record.path,
                    resource,
                    keys.locus([*path, name]),
                    keyword,
                    f"{name!r} is a required property",
                    record.position(path),
                )
            ]
    if keyword in _PROPERTY_KEYWORDS and error.validator_value is False:
        extras = _excluded(error)
        if extras:
            return [
                Finding(
                    rule,
                    record.path,
                    resource,
                    keys.locus([*path, name]),
                    keyword,
                    f"{name!r} is not a property of the schema",
                    record.position([*path, name]),
                )
                for name in extras
            ]
    message = str(error.message)
    if keyword == "pattern" and isinstance(error.validator_value, str):
        message = f"{instance!r} does not match {ecma_pattern(error.validator_value)!r}"
    return [
        Finding(
            rule,
            record.path,
            resource,
            keys.locus(path),
            keyword,
            message,
            record.position(path),
        )
    ]


def _excluded(error: Any) -> list[str]:
    """Return the properties that an error of a property keyword excludes, in the order of the
    object.

    The evaluation of `unevaluatedProperties` depends on the subschemas that the object satisfies,
    and the validator gives its result in the message alone, as the repr of each property.
    """
    if error.validator == "additionalProperties":
        return _additional(error.instance, error.schema)
    return [name for name in error.instance if repr(name) in error.message]


def _additional(instance: Any, schema: Mapping[str, Any]) -> list[str]:
    """Return the properties of an object that neither `properties` nor `patternProperties`
    declare, in the order of the object."""
    if not isinstance(instance, Mapping):
        return []
    declared = schema.get("properties", {})
    patterns = list(schema.get("patternProperties", {}))
    return [
        name
        for name in instance
        if name not in declared and not any(re.search(pattern, name) for pattern in patterns)
    ]


def validate_repository(
    root: Path, scope: Sequence[str] | None = None, config: Path | None = None
) -> Outcome:
    """
    Validate every bound record of the repository at `root`, and the frontmatter of each note that
    names no contract when the configuration of Anagraphe names a metadata schema.

    Parameters
    ----------
    root : Path
        The root of the consumer.
    scope : Sequence[str], optional
        Repository-relative files or folders; only the records below them are reported.
    config : Path, optional
        The configuration file of Anagraphe, relative to the current folder, given by
        `--anagraphe-config`. Default: `anagraphe.yml` at the one place of the root that holds
        it, as Hodegos locates it.

    Returns
    -------
    Outcome
        The findings, or the reason that stopped the validation: an invalid configuration of
        Anagraphe, a file named by `config` that does not exist, a configuration without schema
        registry, an unreadable registry or schema, or an invalid schema, the metadata schema
        included.
    """
    try:
        repository = open_repository(root, config=config)
        registry_path = repository.schema_registry
        if registry_path is None:
            raise ConfigurationError(
                "the configuration of Anagraphe declares no schema registry under targets.records"
            )
        records = repository.records()
        schemas = _Schemas.read(repository.root, registry_path)
        metadata_path = repository.metadata_schema
        metadata = _load(metadata_path) if metadata_path is not None else None
        findings: list[Finding] = []
        for record in records:
            if record.problem is not None or not _in_scope(record.path, scope):
                continue
            if record.data.get(repository.binding) is not None:
                findings += _record_findings(record, repository.binding, schemas)
            elif metadata_path is not None and PurePosixPath(record.path).suffix == _NOTE_SUFFIX:
                findings += _schema_findings(
                    record,
                    FRONTMATTER,
                    metadata,
                    f"the metadata schema {metadata_path.relative_to(repository.root)}",
                    schemas.registry,
                )
    except (AnagrapheConfigurationError, ConfigurationError) as error:
        return Outcome(stopped=str(error))
    return Outcome(findings)


def _result(finding: Finding) -> dict[str, Any]:
    """Write one finding as a SARIF result of the profile."""
    physical: dict[str, Any] = {
        "artifactLocation": {"uri": quote(finding.path), "uriBaseId": "SRCROOT"}
    }
    if finding.position is not None:
        physical["region"] = {"startLine": finding.position[0], "startColumn": finding.position[1]}
    result: dict[str, Any] = {
        "ruleId": finding.rule,
        "level": "error",
        "message": {"text": finding.message},
        "locations": [
            {
                "physicalLocation": physical,
                "logicalLocations": [{"name": location_name(finding.resource, finding.locus)}],
            }
        ],
    }
    if finding.discriminator:
        result["partialFingerprints"] = {DISCRIMINATOR_KEY: finding.discriminator}
    return result


def sarif_log(outcome: Outcome) -> dict[str, Any]:
    """
    Write the findings log of a validation, in the profile of Elenchos.

    A stopped validation writes a failed run, whose notification of level `error` states why, and
    no results.

    Parameters
    ----------
    outcome : Outcome
        The outcome of `validate_repository`.

    Returns
    -------
    dict[str, Any]
        A SARIF 2.1.0 log of one run, of driver `elenchos-validate`.
    """
    run: dict[str, Any] = {
        "tool": {
            "driver": {
                "name": TOOL,
                "version": __version__,
                "isComprehensive": True,
                "rules": [
                    {
                        "id": rule,
                        "shortDescription": {"text": description},
                        "defaultConfiguration": {"level": "error"},
                    }
                    for rule, description in RULES.items()
                ],
            }
        },
        "columnKind": "unicodeCodePoints",
    }
    if outcome.stopped is not None:
        run["invocations"] = [
            {
                "executionSuccessful": False,
                "toolExecutionNotifications": [
                    {"level": "error", "message": {"text": outcome.stopped}}
                ],
            }
        ]
    else:
        run["results"] = [_result(finding) for finding in outcome.findings]
    return {"version": "2.1.0", "$schema": SARIF_SCHEMA, "runs": [run]}


def text_lines(outcome: Outcome) -> list[str]:
    """
    Write the text report of a validation: one line per finding, then a summary.

    Examples
    --------
    >>> finding = Finding(
    ...     INVALID, "a.yml", "path:a.yml", "/title", "type", "1 is not a string", (2, 8)
    ... )
    >>> text_lines(Outcome([finding]))
    ['a.yml:2:8: record/invalid: /title: 1 is not a string', '1 findings']
    """
    if outcome.stopped is not None:
        return [f"elenchos validate: {outcome.stopped}"]
    lines = []
    for finding in outcome.findings:
        place = f":{finding.position[0]}:{finding.position[1]}" if finding.position else ""
        where = f" {finding.locus}:" if finding.locus else ""
        lines.append(f"{finding.path}{place}: {finding.rule}:{where} {finding.message}")
    lines.append(f"{len(outcome.findings)} findings")
    return lines
