"""
Configuration of a consumer: its checks, its severity policy and its suppressions file.

The consumer declares every input of the gate in one TOML file, `elenchos.toml`. Hodegos locates
the file and the root of a command, as the specification of Hodegos states, at the address
https://github.com/esther-poniatowski/hodegos/blob/main/docs/specification.md#the-places-of-a-folder

The file lies at the root, in its subfolder `.config/`, or in its subfolder `config/`, unless
`--config` names another. The root is given by `--root`, by the environment variable
`ELENCHOS_ROOT`, or found as the nearest folder, from the current one upwards, that holds the file
at one of its places; every path written in the file resolves against it. The format is published
as the JSON Schema `src/elenchos/schemas/configuration.v4.schema.json`, and specified in
`docs/configuration.md`; a file of format 3 is still read.

Classes
-------
Check
    One declared check: the command that writes its SARIF logs, and where the gate reads them.
Renames
    The declared maps of rules and of resources, applied to stored suppressions.
Policy
    The levels that block, by default, for each resource and for each rule.
Configuration
    The validated configuration of a consumer, with every path resolved.

Functions
---------
discover_root(root) -> Path
    Return the root of a command, located through Hodegos.
discover_configuration(root, config) -> tuple[Path, Path]
    Return the root of a command and its configuration file, located through Hodegos.
load_configuration(path, root) -> Configuration
    Read and validate the configuration file of a consumer.
parse_configuration(data, path, root) -> Configuration
    Validate the parsed content of a configuration file.

Examples
--------
>>> from pathlib import Path
>>> configuration = parse_configuration(
...     {
...         "_schema": "elenchos:configuration@4",
...         "output": "gate.sarif",
...         "policy": {"block": ["error"], "rules": {"lab|links/broken": ["warning"]}},
...         "checks": {"links": {"command": ["check-links"], "log": "links.sarif"}},
...     },
...     Path("/repo/elenchos.toml"),
...     Path("/repo"),
... )
>>> [check.name for check in configuration.checks]
['links']
>>> sorted(configuration.policy.blocking_levels("lab", "links/broken", configuration.checks[0]))
['warning']
"""

from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib
from typing import Any, Mapping

from hodegos import Discovery, DiscoveryError, Tool, discover

from elenchos_profile import ProfileError
from elenchos_profile._identity import RULE_PATTERN, TOOL_PATTERN, check_resource
from elenchos_profile._sarif import LEVELS

from .errors import ConfigurationError

CONFIGURATION_SCHEMA = "elenchos:configuration@4"
"""Value of the key `_schema` of the current configuration format.

Format 4 adds the folder of logs of a check, `checks.<name>.logs`, and the levels that block for
the results of a resource, `policy.resources`. Format 3 retires the key `root`: the root comes from
the command line, and every path of the file resolves against it. Formats 1 and 2, whose paths
resolved against the folder of the file, are no longer read.
"""

FORMAT_3_SCHEMA = "elenchos:configuration@3"
"""Value of the key `_schema` of format 3, still read: it holds every key but those of format 4."""

READ_SCHEMAS = (FORMAT_3_SCHEMA, CONFIGURATION_SCHEMA)
"""Values of the key `_schema` read by this release, the oldest first."""

RETIRED_SCHEMA_KEY = "version"
"""Key that declared the format before `_schema`; a file that holds it gets the value to write."""

TOOL = Tool("elenchos", ("toml",))
"""Convention of Elenchos for Hodegos: the file `elenchos.toml` and the variable `ELENCHOS_ROOT`.

The table `[tool.elenchos]` of `pyproject.toml` is not a place: a gate result locates a failed
check by a pointer into the whole configuration file.
"""

SETTINGS_NAME = TOOL.file_names[0]
"""Name of the configuration file, `elenchos.toml`."""

SCOPES = ("root", "paths")
"""Values of the `scope` of a check: it always checks the whole root, or it accepts paths."""

CHECK_NAME_PATTERN = re.compile(r"[a-z][a-z0-9-]*")
"""Form of the name of a check; it excludes `/` and `~`, so that it is a JSON Pointer token."""

DEFAULT_EXIT_CODES = frozenset({0, 1})
"""Exit statuses meaning that a command ran to completion: 0 without findings, 1 with findings."""

RESULTS_FOLDER = Path("build") / "elenchos"
"""Folder, relative to the root, of the results of the gate when the configuration places none."""

DEFAULT_OUTPUT = RESULTS_FOLDER / "gate.sarif"
"""Place of the merged log, relative to the root, when the configuration declares no `output`."""

LOG_PLACEHOLDER = "{log}"
"""Text replaced, in each argument of the command of a check, by the absolute path of its log."""

LOGS_PLACEHOLDER = "{logs}"
"""Text replaced, in each argument of the command of a check that declares `logs`, by the absolute
path of its folder of logs."""

LOG_SUFFIX = ".sarif"
"""Suffix of the files that the gate deletes and reads directly inside the folder of logs."""

_TOP_KEYS = frozenset({"_schema", "output", "suppressions", "policy", "checks", "renames"})
_POLICY_KEYS = frozenset({"block", "rules"})
_CHECK_KEYS = frozenset({"command", "log", "exit_codes", "block", "scope"})
_RENAMES_KEYS = frozenset({"rules", "resources"})

# Keys that format 4 adds; a file of format 3 that holds one is told to declare format 4.
_FORMAT_4_POLICY_KEYS = frozenset({"resources"})
_FORMAT_4_CHECK_KEYS = frozenset({"logs"})


@dataclass(frozen=True)
class Check:
    """
    One declared check: the command that writes its SARIF logs, and where the gate reads them.

    A check reads one log, at `log`, or every log directly inside one folder, `logs`; exactly one
    of the two is set.

    Attributes
    ----------
    name : str
        Name of the check, unique in the configuration.
    command : tuple[str, ...]
        Argument vector of the command as declared, which may hold the placeholder `{log}`, or
        `{logs}` when the check declares a folder of logs.
    log : Path | None
        Absolute path of the SARIF log written by the command: the declared `log`, or
        `build/elenchos/<name>.sarif` below the root; None when the check declares `logs`.
    exit_codes : frozenset[int]
        Exit statuses meaning that the command ran to completion.
    block : frozenset[str] | None
        Levels that block for the results of this check, or None to apply the default of the
        policy.
    scope : str, default "root"
        `root` when the command always checks the whole root; `paths` when it accepts paths
        appended to its argument vector, so that a scoped run checks only those paths.
    logs : Path | None, default None
        Absolute path of the folder whose files `*.sarif`, directly inside it, are the logs of the
        check, or None when the check reads one log.

    Raises
    ------
    ValueError
        If neither or both of `log` and `logs` are set.
    """

    name: str
    command: tuple[str, ...]
    log: Path | None
    exit_codes: frozenset[int] = DEFAULT_EXIT_CODES
    block: frozenset[str] | None = None
    scope: str = "root"
    logs: Path | None = None

    def __post_init__(self) -> None:
        if (self.log is None) == (self.logs is None):
            raise ValueError(f"check {self.name}: exactly one of `log` and `logs` is set")

    @property
    def placeholder(self) -> str:
        """Return the placeholder that names the place of the logs: `{log}` or `{logs}`."""
        return LOG_PLACEHOLDER if self.logs is None else LOGS_PLACEHOLDER

    @property
    def place(self) -> Path:
        """Return the place of the logs: the log, or the folder of logs."""
        place = self.log if self.logs is None else self.logs
        assert place is not None  # `__post_init__` sets exactly one of the two
        return place

    @property
    def arguments(self) -> tuple[str, ...]:
        """
        Return the argument vector to run: the command, with its placeholder replaced by the place
        of its logs.

        Examples
        --------
        >>> Check("links", ("check-links", "--output={log}"), Path("/r/links.sarif")).arguments
        ('check-links', '--output=/r/links.sarif')
        >>> Check("jobs", ("run", "--output={logs}/_job.sarif"), None, logs=Path("/r/j")).arguments
        ('run', '--output=/r/j/_job.sarif')
        """
        return tuple(
            argument.replace(self.placeholder, str(self.place)) for argument in self.command
        )

    @property
    def names_log(self) -> bool:
        """Whether an argument of the command holds the placeholder of the place of its logs."""
        return any(self.placeholder in argument for argument in self.command)


@dataclass(frozen=True)
class Renames:
    """
    The declared maps of rules and of resources, applied to stored suppressions.

    Attributes
    ----------
    rules : Mapping[str, str]
        New `tool|ruleId` of each renamed or moved rule, keyed by its former `tool|ruleId`.
    resources : Mapping[str, str]
        New resource of each moved or newly identified resource, keyed by its former resource.
    """

    rules: Mapping[str, str] = field(default_factory=dict)
    resources: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Policy:
    """
    The levels that block, by default, for each resource and for each rule.

    Attributes
    ----------
    block : frozenset[str]
        Levels that block when neither the rule, nor the resource, nor the check declares its own.
    rules : Mapping[str, frozenset[str]]
        Levels that block for one rule, keyed by `tool|ruleId`.
    resources : Mapping[str, frozenset[str]]
        Levels that block for the results of a resource, keyed by a `path:` resource; a key that
        ends with `/` also covers every resource below its folder.
    """

    block: frozenset[str]
    rules: Mapping[str, frozenset[str]] = field(default_factory=dict)
    resources: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def resource_levels(self, resource: str) -> frozenset[str] | None:
        """
        Return the levels declared for a resource by its longest matching key, or None.

        A key matches the resource equal to it; a key ending with `/` also matches its folder
        written without the final `/`, and every resource below the folder. An `id:` resource
        matches no key.

        Examples
        --------
        >>> policy = Policy(frozenset({"error"}), resources={
        ...     "path:projects/": frozenset({"error"}), "path:projects/a/": frozenset()})
        >>> policy.resource_levels("path:projects/a/notes/b.md")
        frozenset()
        >>> sorted(policy.resource_levels("path:projects/b"))
        ['error']
        >>> policy.resource_levels("path:projects-old/c.md") is None
        True
        """
        matching = [
            key
            for key in self.resources
            if resource == key
            or (key.endswith("/") and (resource == key[:-1] or resource.startswith(key)))
        ]
        return self.resources[max(matching, key=len)] if matching else None

    def blocking_levels(
        self, tool: str, rule_id: str, check: Check | None, resource: str | None = None
    ) -> frozenset[str]:
        """
        Return the levels that block for one result, the most specific declaration winning.

        Parameters
        ----------
        tool : str
            Name of the driver of the run holding the result.
        rule_id : str
            `ruleId` of the result.
        check : Check | None
            Check whose log holds the result, or None for a result of the gate itself.
        resource : str | None, default None
            Resource of the result, or None to leave the declarations of resources unread, as
            for a result of the gate itself.

        Returns
        -------
        frozenset[str]
            The levels of the rule declaration when one exists, otherwise those of the longest
            matching resource declaration, otherwise those of the check when it declares some,
            otherwise the default of the policy.
        """
        rule = self.rules.get(f"{tool}|{rule_id}")
        if rule is not None:
            return rule
        if resource is not None:
            levels = self.resource_levels(resource)
            if levels is not None:
                return levels
        if check is not None and check.block is not None:
            return check.block
        return self.block


@dataclass(frozen=True)
class Configuration:
    """
    The validated configuration of a consumer, with every path resolved.

    Attributes
    ----------
    path : Path
        Absolute path of the configuration file.
    root : Path
        Absolute path of the root of the consumer, against which relative paths resolve and in
        which the commands run.
    output : Path
        Absolute path where the merged log is written.
    suppressions : Path | None
        Absolute path of the suppressions file, or None when the consumer declares none.
    policy : Policy
        Levels that block.
    checks : tuple[Check, ...]
        Declared checks, in the order of the file.
    renames : Renames
        Maps of rules and of resources applied to stored suppressions; empty when undeclared.
    """

    path: Path
    root: Path
    output: Path
    suppressions: Path | None
    policy: Policy
    checks: tuple[Check, ...]
    renames: Renames = field(default_factory=Renames)

    def relative(self, path: Path) -> str:
        """
        Return a path under the root as a repository-relative POSIX path.

        Examples
        --------
        >>> configuration = Configuration(
        ...     Path("/r/c.toml"), Path("/r"), Path("/r/o"), None, Policy(frozenset()), ()
        ... )
        >>> configuration.relative(Path("/r/.config/elenchos.toml"))
        '.config/elenchos.toml'
        """
        return path.relative_to(self.root).as_posix()


def _fail(path: Path, location: str, problem: str) -> ConfigurationError:
    """Build the error naming the file, the key and the problem."""
    return ConfigurationError(f"{path}: {location}: {problem}")


def _check_schema(data: Any, path: Path) -> str:
    """Return the format declared in `_schema`, or stop unless this release reads it."""
    if isinstance(data, Mapping) and RETIRED_SCHEMA_KEY in data:
        raise _fail(
            path,
            RETIRED_SCHEMA_KEY,
            f'is retired; write `_schema = "{CONFIGURATION_SCHEMA}"` as the first key; format 3 '
            "retires the key `root`, and resolves every path against the root",
        )
    schema = data.get("_schema") if isinstance(data, Mapping) else None
    if schema is None:
        raise _fail(path, "_schema", f"is absent; expected `{CONFIGURATION_SCHEMA}`")
    if schema not in READ_SCHEMAS:
        raise _fail(
            path,
            "_schema",
            f"is {schema!r}; expected `{CONFIGURATION_SCHEMA}`, or `{FORMAT_3_SCHEMA}` without "
            "the keys of format 4",
        )
    return str(schema)


def _table(
    value: Any,
    path: Path,
    location: str,
    allowed: frozenset[str],
    later: frozenset[str] = frozenset(),
) -> Mapping[str, Any]:
    """Return a table after checking that it holds only the allowed keys.

    A key of `later` belongs to format 4 and is not allowed here; the message names the format to
    declare.
    """
    if not isinstance(value, Mapping):
        raise _fail(path, location, "is not a table")
    unknown = sorted(set(value) - allowed)
    newer = [key for key in unknown if key in later]
    if newer:
        raise _fail(
            path,
            location,
            f'holds keys {newer} of format 4; declare `_schema = "{CONFIGURATION_SCHEMA}"`',
        )
    if unknown:
        raise _fail(path, location, f"holds unknown keys {unknown}")
    return value


def _text(value: Any, path: Path, location: str) -> str:
    """Return a non-empty string, or raise."""
    if not isinstance(value, str) or not value:
        raise _fail(path, location, "is not a non-empty string")
    return value


def _levels(value: Any, path: Path, location: str) -> frozenset[str]:
    """Return a list of distinct levels as a set, or raise."""
    if not isinstance(value, list) or any(level not in LEVELS for level in value):
        raise _fail(path, location, f"is not a list of levels among {list(LEVELS)}")
    if len(set(value)) != len(value):
        raise _fail(path, location, "repeats a level")
    return frozenset(value)


def _exit_codes(value: Any, path: Path, location: str) -> frozenset[int]:
    """Return a non-empty list of distinct integers as a set, or raise."""
    if (
        not isinstance(value, list)
        or not value
        or any(isinstance(code, bool) or not isinstance(code, int) for code in value)
    ):
        raise _fail(path, location, "is not a non-empty list of integers")
    if len(set(value)) != len(value):
        raise _fail(path, location, "repeats an exit status")
    return frozenset(value)


def _rule_key(key: str, path: Path, location: str) -> str:
    """Return a rule key `tool|ruleId` after checking both components, or raise."""
    tool, separator, rule_id = key.partition("|")
    if not separator or not TOOL_PATTERN.fullmatch(tool) or not RULE_PATTERN.fullmatch(rule_id):
        raise _fail(path, location, f"key {key!r} is not `tool|ruleId`")
    return key


def _renames(value: Any, path: Path) -> Renames:
    """Validate the table `renames`: keys and values of rules are `tool|ruleId`, those of
    resources are resources of the profile, and no value is renamed again."""
    table = _table(value, path, "renames", _RENAMES_KEYS)
    rules_table = table.get("rules", {})
    rules = {
        _rule_key(key, path, "renames.rules"): _rule_key(
            _text(new, path, f"renames.rules.{key!r}"), path, f"renames.rules.{key!r}"
        )
        for key, new in _table(rules_table, path, "renames.rules", frozenset(rules_table)).items()
    }
    resources_table = table.get("resources", {})
    resources: dict[str, str] = {}
    for key, new in _table(
        resources_table, path, "renames.resources", frozenset(resources_table)
    ).items():
        location = f"renames.resources.{key!r}"
        try:
            check_resource(key)
            check_resource(_text(new, path, location))
        except ProfileError as error:
            raise _fail(path, location, str(error)) from error
        resources[key] = new
    for name, mapping in (("rules", rules), ("resources", resources)):
        chained = sorted(set(mapping) & set(mapping.values()))
        if chained:
            raise _fail(
                path, f"renames.{name}", f"renames {chained} again; map the first form to the last"
            )
    return Renames(rules, resources)


def _resource_key(key: str, path: Path, location: str) -> str:
    """Return a key of `policy.resources`, a normalized `path:` resource, or raise."""
    try:
        check_resource(key)
    except ProfileError as error:
        raise _fail(path, location, str(error)) from error
    if not key.startswith("path:"):
        raise _fail(path, location, f"key {key!r} is not a `path:` resource; no `id:` matches")
    return key


def _policy(value: Any, path: Path, format_4: bool) -> Policy:
    """Validate the table `policy`; only format 4 admits `resources`."""
    allowed = _POLICY_KEYS | _FORMAT_4_POLICY_KEYS if format_4 else _POLICY_KEYS
    table = _table(value, path, "policy", allowed, _FORMAT_4_POLICY_KEYS)
    if "block" not in table:
        raise _fail(path, "policy", "declares no `block`")
    rules = _table(table.get("rules", {}), path, "policy.rules", frozenset(table.get("rules", {})))
    resources_table = table.get("resources", {})
    resources = _table(resources_table, path, "policy.resources", frozenset(resources_table))
    return Policy(
        _levels(table["block"], path, "policy.block"),
        {
            _rule_key(key, path, "policy.rules"): _levels(levels, path, f"policy.rules.{key!r}")
            for key, levels in rules.items()
        },
        {
            _resource_key(key, path, "policy.resources"): _levels(
                levels, path, f"policy.resources.{key!r}"
            )
            for key, levels in resources.items()
        },
    )


def _check(name: str, value: Any, path: Path, root: Path, format_4: bool) -> Check:
    """Validate one table of `checks`; only format 4 admits `logs`."""
    location = f"checks.{name}"
    if not CHECK_NAME_PATTERN.fullmatch(name):
        raise _fail(path, location, f"name does not match {CHECK_NAME_PATTERN.pattern}")
    allowed = _CHECK_KEYS | _FORMAT_4_CHECK_KEYS if format_4 else _CHECK_KEYS
    table = _table(value, path, location, allowed, _FORMAT_4_CHECK_KEYS)
    if "command" not in table:
        raise _fail(path, location, "declares no `command`")
    command = table["command"]
    if not isinstance(command, list) or not command:
        raise _fail(path, f"{location}.command", "is not a non-empty list of strings")
    arguments = tuple(_text(item, path, f"{location}.command") for item in command)
    block = table.get("block")
    scope = table.get("scope", "root")
    if scope not in SCOPES:
        raise _fail(path, f"{location}.scope", f"is not one of {list(SCOPES)}")
    exit_codes = _exit_codes(table.get("exit_codes", [0, 1]), path, f"{location}.exit_codes")
    levels = None if block is None else _levels(block, path, f"{location}.block")
    if "logs" in table:
        if "log" in table:
            raise _fail(path, location, "declares both `log` and `logs`")
        if any(LOG_PLACEHOLDER in argument for argument in arguments):
            raise _fail(
                path,
                f"{location}.command",
                "holds `{log}`; a check that declares `logs` uses `{logs}`",
            )
        folder = (root / _text(table["logs"], path, f"{location}.logs")).resolve()
        return Check(name, arguments, None, exit_codes, levels, scope, folder)
    if format_4 and any(LOGS_PLACEHOLDER in argument for argument in arguments):
        raise _fail(path, f"{location}.command", "holds `{logs}`, but the check declares no `logs`")
    log = (
        _text(table["log"], path, f"{location}.log")
        if "log" in table
        else RESULTS_FOLDER / f"{name}.sarif"
    )
    return Check(name, arguments, (root / log).resolve(), exit_codes, levels, scope)


def _check_places(checks: tuple[Check, ...], output: Path, path: Path) -> None:
    """Stop unless the logs, the folders of logs and the output are distinct places.

    The gate deletes and reads the files directly inside each folder of logs, so no log and not
    the output lies there.
    """
    logs = [check.log for check in checks if check.log is not None]
    if len(set(logs)) != len(logs):
        raise _fail(path, "checks", "two checks declare one log")
    if output in logs:
        raise _fail(path, "output", "coincides with the log of a check")
    folders = {check.logs: check.name for check in checks if check.logs is not None}
    if len(folders) != sum(check.logs is not None for check in checks):
        raise _fail(path, "checks", "two checks declare one folder of logs")
    for check in checks:
        if check.log is not None and (check.log in folders or check.log.parent in folders):
            owner = folders.get(check.log, folders.get(check.log.parent))
            raise _fail(path, f"checks.{check.name}.log", f"lies in the folder of logs of {owner}")
    if output in folders or output.parent in folders:
        owner = folders.get(output, folders.get(output.parent))
        raise _fail(path, "output", f"lies in the folder of logs of {owner}")


def parse_configuration(data: Mapping[str, Any], path: Path, root: Path) -> Configuration:
    """
    Validate the parsed content of a configuration file.

    Parameters
    ----------
    data : Mapping[str, Any]
        Content of the file, as returned by `tomllib`.
    path : Path
        Path of the file.
    root : Path
        Root of the consumer; relative paths of the file resolve against it.

    Returns
    -------
    Configuration
        The validated configuration.

    Raises
    ------
    ConfigurationError
        If a key is unknown or missing, `_schema` is not a format read by this release, a file of
        format 3 holds a key of format 4, a value breaks its form, two checks share a log or a
        folder of logs, the output coincides with a log, a log or the output lies directly in a
        folder of logs, the configuration or suppressions file lies outside the root, or a rename
        map renames a value again. A log or an output left undeclared takes its default place
        before these rules apply.
    """
    path = path.resolve()
    root = root.resolve()
    format_4 = _check_schema(data, path) == CONFIGURATION_SCHEMA
    table = _table(data, path, "top level", _TOP_KEYS)
    for key in ("policy", "checks"):
        if key not in table:
            raise _fail(path, "top level", f"declares no `{key}`")
    if not path.is_relative_to(root):
        raise _fail(path, "top level", f"the root {root} does not contain the configuration file")
    suppressions = None
    if "suppressions" in table:
        suppressions = (root / _text(table["suppressions"], path, "suppressions")).resolve()
        if not suppressions.is_relative_to(root):
            raise _fail(path, "suppressions", f"{suppressions} lies outside the root {root}")
    checks_table = _table(table["checks"], path, "checks", frozenset(table["checks"]))
    if not checks_table:
        raise _fail(path, "checks", "declares no check")
    checks = tuple(
        _check(name, value, path, root, format_4) for name, value in checks_table.items()
    )
    output = (
        root / (_text(table["output"], path, "output") if "output" in table else DEFAULT_OUTPUT)
    ).resolve()
    _check_places(checks, output, path)
    renames = _renames(table["renames"], path) if "renames" in table else Renames()
    return Configuration(
        path, root, output, suppressions, _policy(table["policy"], path, format_4), checks, renames
    )


def _discover(root: Path | None, config: Path | None) -> Discovery:
    """Return the discovery of Hodegos, its errors made configuration errors of Elenchos."""
    try:
        found = discover(TOOL, root=root, config=config)
    except DiscoveryError as error:
        raise ConfigurationError(str(error)) from error
    if not found.root.is_dir():
        raise ConfigurationError(f"{found.root}: the root is not a folder")
    return found


def discover_root(root: Path | None = None) -> Path:
    """
    Return the root of a command, located through Hodegos.

    Parameters
    ----------
    root : Path | None
        Root given by `--root`, relative to the current folder, or None to take it from
        `ELENCHOS_ROOT` or to search for it.

    Returns
    -------
    Path
        The root, resolved: `root` when given, else the folder named by `ELENCHOS_ROOT`, else the
        nearest folder, from the current one upwards, holding `elenchos.toml` at one of its places,
        else the current folder.

    Raises
    ------
    ConfigurationError
        If the root is not a folder, or if Hodegos finds two places of the root holding a file.

    Examples
    --------
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as folder:
    ...     root = Path(folder).resolve()
    ...     discover_root(root) == root
    True
    """
    return _discover(root, None).root.resolve()


def discover_configuration(
    root: Path | None = None, config: Path | None = None
) -> tuple[Path, Path]:
    """
    Return the root of a command and its configuration file, located through Hodegos.

    Parameters
    ----------
    root : Path | None
        Root given by `--root`, relative to the current folder, or None to take it from
        `ELENCHOS_ROOT` or to search for it (see `discover_root`).
    config : Path | None
        File given by `--config`, relative to the current folder, or None.

    Returns
    -------
    tuple[Path, Path]
        The root, resolved, and the configuration file: `config` when given, made absolute,
        otherwise the single place of the root holding `elenchos.toml`.

    Raises
    ------
    ConfigurationError
        If the root is not a folder, if the file named by `--config` does not exist, if two places
        of the root hold a file, or if no place holds one: the gate has no built-in checks to run
        without a configuration.
    """
    found = _discover(root, config)
    resolved = found.root.resolve()
    if found.configuration is None:
        raise ConfigurationError(
            f"{resolved}: no configuration: write {SETTINGS_NAME} at the root, in .config/, "
            "or in config/, or name it with --config"
        )
    return resolved, found.configuration.path


def load_configuration(path: Path, root: Path) -> Configuration:
    """
    Read and validate the configuration file of a consumer.

    Parameters
    ----------
    path : Path
        Path of the TOML configuration file.
    root : Path
        Root of the consumer, against which the paths of the file resolve.

    Returns
    -------
    Configuration
        The validated configuration.

    Raises
    ------
    ConfigurationError
        If the file cannot be read, is not TOML, or breaks the format (see
        `parse_configuration`).
    """
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigurationError(f"{path}: cannot be read as TOML: {error}") from error
    return parse_configuration(data, path, root)
