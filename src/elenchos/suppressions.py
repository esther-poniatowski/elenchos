"""
Suppressions file of a consumer: the identities of tolerated findings, each with its reason.

A suppressions file lists the findings that a consumer accepts as debts. Each entry names one
identity of the findings profile and states its justification. The gate applies each entry as an
external suppression with status `accepted`, and reports an entry matching no result as stale, so
that the file may only shrink. The format is published as the JSON Schema
`src/elenchos/schemas/suppressions.v1.schema.json`, and specified in `docs/configuration.md`.

Classes
-------
Suppression
    One entry of a suppressions file.

Functions
---------
load_suppressions(path) -> dict[str, Suppression]
    Read and validate a suppressions file.
parse_suppressions(data, path) -> dict[str, Suppression]
    Validate the parsed content of a suppressions file.
apply_renames(entries, renames, path) -> dict[str, Suppression]
    Rewrite the identity of each entry through the declared maps of rules and of resources.
write_suppressions(entries, path) -> None
    Write entries as a suppressions file.

Examples
--------
>>> from pathlib import Path
>>> entries = parse_suppressions(
...     {
...         "_schema": "elenchos:suppressions@1",
...         "suppressions": [
...             {"identity": "lab|links/broken|path:a.md|link:b.md", "justification": "old"}
...         ],
...     },
...     Path("suppressions.json"),
... )
>>> entries["lab|links/broken|path:a.md|link:b.md"].sarif()
{'kind': 'external', 'status': 'accepted', 'justification': 'old'}
"""

from dataclasses import dataclass, replace
import datetime
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping

from elenchos_profile import ProfileError
from elenchos_profile._identity import Identity
from elenchos_profile._sarif import GATE_TOOL, JsonObject

from .config import Renames
from .errors import ConfigurationError

SUPPRESSIONS_SCHEMA = "elenchos:suppressions@1"
"""Value of the key `_schema` of the suppressions format read by this release.

The identities of format 1 are those of the profile key `elenchos/v1`.
"""

RETIRED_SCHEMA_KEY = "version"
"""Key that declared the format before `_schema`; a file that holds it gets the value to write."""

DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
"""Form of the date of an entry: an ISO 8601 calendar date."""

_TOP_KEYS = frozenset({"_schema", "suppressions"})
_ENTRY_KEYS = frozenset({"identity", "justification", "date", "author"})


@dataclass(frozen=True)
class Suppression:
    """
    One entry of a suppressions file.

    Attributes
    ----------
    identity : str
        Canonical identity string of the suppressed finding.
    justification : str
        Reason for which the finding is tolerated.
    date : str | None, default None
        ISO 8601 date on which the entry was written.
    author : str | None, default None
        Author of the entry.
    renamed_from : str | None, default None
        Identity written in the file, when a rename map rewrote it into `identity`; never written
        back to the file.
    """

    identity: str
    justification: str
    date: str | None = None
    author: str | None = None
    renamed_from: str | None = None

    def sarif(self) -> JsonObject:
        """
        Build the SARIF `suppression` object of this entry.

        Returns
        -------
        JsonObject
            An external suppression with status `accepted` and the justification of the entry.
            The date and the author, when present, go to the properties `elenchos/date` and
            `elenchos/author`, and the identity written in the file before a rename to
            `elenchos/renamed-from`.
        """
        suppression: JsonObject = {
            "kind": "external",
            "status": "accepted",
            "justification": self.justification,
        }
        properties = {
            f"{GATE_TOOL}/{key}": value
            for key, value in (
                ("date", self.date),
                ("author", self.author),
                ("renamed-from", self.renamed_from),
            )
            if value is not None
        }
        if properties:
            suppression["properties"] = properties
        return suppression


def _fail(path: Path, location: str, problem: str) -> ConfigurationError:
    """Build the error naming the file, the entry and the problem."""
    return ConfigurationError(f"{path}: {location}: {problem}")


def _entry(value: Any, path: Path, location: str) -> Suppression:
    """Validate one entry of the array `suppressions`."""
    if not isinstance(value, Mapping):
        raise _fail(path, location, "is not an object")
    unknown = sorted(set(value) - _ENTRY_KEYS)
    if unknown:
        raise _fail(path, location, f"holds unknown keys {unknown}")
    identity = value.get("identity")
    if not isinstance(identity, str):
        raise _fail(path, location, "holds no identity")
    try:
        Identity.parse(identity)
    except ProfileError as error:
        raise _fail(path, location, f"identity is not canonical: {error}") from error
    justification = value.get("justification")
    if not isinstance(justification, str) or not justification.strip():
        raise _fail(path, location, "holds no justification")
    date = value.get("date")
    if date is not None:
        try:
            if not isinstance(date, str) or not DATE_PATTERN.fullmatch(date):
                raise ValueError(date)
            datetime.date.fromisoformat(date)
        except ValueError as error:
            raise _fail(path, location, f"date {date!r} is not YYYY-MM-DD") from error
    author = value.get("author")
    if author is not None and (not isinstance(author, str) or not author.strip()):
        raise _fail(path, location, "author is not a non-empty string")
    return Suppression(identity, justification, date, author)


def parse_suppressions(data: Any, path: Path) -> dict[str, Suppression]:
    """
    Validate the parsed content of a suppressions file.

    Parameters
    ----------
    data : Any
        Content of the file, as returned by `json.load`.
    path : Path
        Path of the file, named in error messages.

    Returns
    -------
    dict[str, Suppression]
        The entries keyed by identity, in the order of the file.

    Raises
    ------
    ConfigurationError
        If a key is unknown or missing, an identity is not canonical, a justification is empty, a
        date or an author breaks its form, or two entries name one identity.
    """
    if not isinstance(data, Mapping):
        raise _fail(path, "top level", "is not an object")
    _check_schema(data, path)
    unknown = sorted(set(data) - _TOP_KEYS)
    if unknown:
        raise _fail(path, "top level", f"holds unknown keys {unknown}")
    array = data.get("suppressions")
    if not isinstance(array, list):
        raise _fail(path, "suppressions", "is not an array")
    entries: dict[str, Suppression] = {}
    for index, value in enumerate(array):
        entry = _entry(value, path, f"suppressions[{index}]")
        if entry.identity in entries:
            raise _fail(path, f"suppressions[{index}]", f"repeats the identity {entry.identity!r}")
        entries[entry.identity] = entry
    return entries


def _check_schema(data: Mapping[str, Any], path: Path) -> None:
    """Stop unless the document declares the format read by this release in `_schema`."""
    if RETIRED_SCHEMA_KEY in data:
        raise _fail(
            path,
            RETIRED_SCHEMA_KEY,
            f'is retired; write `"_schema": "{SUPPRESSIONS_SCHEMA}"` as the first key',
        )
    schema = data.get("_schema")
    if schema is None:
        raise _fail(path, "_schema", f"is absent; expected `{SUPPRESSIONS_SCHEMA}`")
    if schema != SUPPRESSIONS_SCHEMA:
        raise _fail(path, "_schema", f"is {schema!r}; expected `{SUPPRESSIONS_SCHEMA}`")


def load_suppressions(path: Path) -> dict[str, Suppression]:
    """
    Read and validate a suppressions file.

    Parameters
    ----------
    path : Path
        Path of the JSON suppressions file.

    Returns
    -------
    dict[str, Suppression]
        The entries keyed by identity, in the order of the file.

    Raises
    ------
    ConfigurationError
        If the file cannot be read, is not JSON, or breaks the format (see
        `parse_suppressions`).
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ConfigurationError(f"{path}: cannot be read as JSON: {error}") from error
    return parse_suppressions(data, path)


def apply_renames(
    entries: Mapping[str, Suppression], renames: Renames, path: Path
) -> dict[str, Suppression]:
    """
    Rewrite the identity of each entry through the declared maps of rules and of resources.

    The map of rules replaces the tool and the `ruleId` of an entry together; the map of resources
    replaces its resource. The locus, the discriminator and the ordinal are kept.

    Parameters
    ----------
    entries : Mapping[str, Suppression]
        Entries of a suppressions file, keyed by the identity written in the file.
    renames : Renames
        Declared maps of the configuration.
    path : Path
        Path of the suppressions file, named in error messages.

    Returns
    -------
    dict[str, Suppression]
        The entries keyed by their current identity, in the order of the file. A rewritten entry
        records the identity written in the file as `renamed_from`.

    Raises
    ------
    ConfigurationError
        If two entries take one identity after the rewrite.

    Examples
    --------
    >>> renames = Renames(rules={"lab|links/broken": "lab-other|example/broken"})
    >>> old = "lab|links/broken|path:a.md|link:b.md"
    >>> entries = apply_renames({old: Suppression(old, "old")}, renames, Path("s.json"))
    >>> list(entries)
    ['lab-other|example/broken|path:a.md|link:b.md']
    """
    renamed: dict[str, Suppression] = {}
    for text, entry in entries.items():
        identity = Identity.parse(text)
        tool_rule = renames.rules.get(f"{identity.tool}|{identity.rule_id}")
        if tool_rule is not None:
            tool, _, rule_id = tool_rule.partition("|")
            identity = replace(identity, tool=tool, rule_id=rule_id)
        identity = replace(
            identity, resource=renames.resources.get(identity.resource, identity.resource)
        )
        current = str(identity)
        if current in renamed:
            raise _fail(
                path,
                "suppressions",
                f"{text!r} and {renamed[current].renamed_from or current!r} "
                f"both become {current!r} under the rename maps",
            )
        renamed[current] = (
            entry if current == text else replace(entry, identity=current, renamed_from=text)
        )
    return renamed


def write_suppressions(entries: Iterable[Suppression], path: Path) -> None:
    """
    Write entries as a suppressions file, each under its current identity.

    Parameters
    ----------
    entries : Iterable[Suppression]
        Entries to write, in order.
    path : Path
        Destination of the file.

    Raises
    ------
    OSError
        If the file cannot be written.
    """
    array = []
    for entry in entries:
        item: dict[str, str] = {"identity": entry.identity, "justification": entry.justification}
        if entry.date is not None:
            item["date"] = entry.date
        if entry.author is not None:
            item["author"] = entry.author
        array.append(item)
    document = {"_schema": SUPPRESSIONS_SCHEMA, "suppressions": array}
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
