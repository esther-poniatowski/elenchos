"""
Loci of a finding: the JSON Pointer of a node of a document, written and resolved.

A reader of a log resolves the locus of a finding against its document with `resolve_locus`, and a
producer builds the locus of a node with `entry_keys`, which reads the keys that a schema declares
by `x-entry-key`. The validation of records in the gate reads the same keys with
`keyed_validation`.

Functions
---------
pointer(path) -> str
    Write a positional path as a JSON Pointer.
resolve_locus(document, locus) -> Resolution | None
    Resolve the locus of a finding against its document.
entry_keys(document, schema, registry=None) -> EntryKeys
    Read the lists of a document whose schema declares the key of their entries.
keyed_validation(document, schema, registry=None, formats=None) -> tuple
    Validate a document against its schema, and read its keyed lists in the same pass.

Classes
-------
Resolution
    The node of a document that a locus names, or its closest existing ancestor.
EntryKeys
    The keyed lists of one document, which write the locus of each of its nodes.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import attrs
from jsonschema import FormatChecker, validators  # type: ignore[import-untyped]
from referencing import Registry

from ._ecma import python_schema

ENTRY_KEY = "x-entry-key"
"""Keyword by which the schema of a list declares the properties keying its entries."""

_INDEX = re.compile(r"0|[1-9][0-9]*")
"""Form of an index token under an array (RFC 6901)."""

Segment = str | int
"""One step of a positional path: a property name, or an index of an array."""


@dataclass(frozen=True)
class Resolution:
    """
    The node of a document that a locus names, or its closest existing ancestor.

    Attributes
    ----------
    path : tuple[str | int, ...]
        Positional path of the deepest node reached, empty for the whole document.
    unresolved : tuple[str, ...]
        The decoded tokens of the locus below that node, empty when the locus names an existing
        node. A field absent from the record leaves its name here.
    """

    path: tuple[Segment, ...]
    unresolved: tuple[str, ...] = ()


def pointer(path: Sequence[Segment]) -> str:
    """
    Write a positional path as a JSON Pointer (RFC 6901).

    Examples
    --------
    >>> pointer(["runs", 0, "a/b", "c~d"])
    '/runs/0/a~1b/c~0d'
    >>> pointer([])
    ''
    """
    return "".join("/" + str(step).replace("~", "~0").replace("/", "~1") for step in path)


def _tokens(locus: str) -> list[str]:
    """Return the decoded reference tokens of a JSON Pointer, or raise `ValueError`."""
    if re.search(r"~(?![01])", locus):
        raise ValueError(f"pointer {locus!r} holds a '~' followed by neither 0 nor 1")
    return [token.replace("~1", "/").replace("~0", "~") for token in locus.split("/")[1:]]


def _step(node: Any, token: str) -> tuple[bool, Segment]:
    """Return whether `token` names a child of `node`, and the positional segment of that child."""
    if isinstance(node, Mapping):
        return token in node, token
    if not isinstance(node, list):
        return False, token
    if _INDEX.fullmatch(token):
        return int(token) < len(node), int(token)
    name, separator, value = token.partition("=")
    if not separator:
        return False, token
    holders = [
        index
        for index, item in enumerate(node)
        if isinstance(item, Mapping) and item.get(name) == value
    ]
    return (True, holders[0]) if len(holders) == 1 else (False, token)


def resolve_locus(document: Any, locus: str) -> Resolution | None:
    """
    Resolve the locus of a finding against its document.

    The locus is a JSON Pointer, whose tokens descend from the root. Under an object, a token names
    a property. Under an array, a token of decimal digits without leading zero names an index, and
    a keyed token `<property>=<value>` names the one entry that holds the value under the property.
    The resolution stops at the first token that names no node.

    Parameters
    ----------
    document : Any
        The structured content that the locus addresses, as returned by a JSON or YAML loader.
    locus : str
        The locus of the finding, read from its logical location.

    Returns
    -------
    Resolution | None
        The deepest node reached, with the tokens left below it; None for a typed locus, which
        names no node of a document.

    Raises
    ------
    ValueError
        If the locus is a pointer holding a `~` followed by neither `0` nor `1`.

    Examples
    --------
    >>> document = {"entries": [{"key": "v"}, {"key": "u", "values": ["a", "b"]}]}
    >>> resolve_locus(document, "/entries/key=u/values/1")
    Resolution(path=('entries', 1, 'values', 1), unresolved=())
    >>> resolve_locus(document, "/entries/key=u/title")
    Resolution(path=('entries', 1), unresolved=('title',))
    """
    if locus and not locus.startswith("/"):
        return None
    tokens = _tokens(locus)
    node = document
    path: list[Segment] = []
    for position, token in enumerate(tokens):
        found, segment = _step(node, token)
        if not found:
            return Resolution(tuple(path), tuple(tokens[position:]))
        node = node[segment]
        path.append(segment)
    return Resolution(tuple(path))


@dataclass
class EntryKeys:
    """
    The keyed lists of one document, which write the locus of each of its nodes.

    Attributes
    ----------
    document : Any
        The document, kept so that each list stays the object whose keys were read.
    keys : dict[int, tuple[str, ...]]
        The properties keying the entries of each keyed list, by identity of the list object.
    """

    document: Any
    keys: dict[int, tuple[str, ...]] = field(default_factory=dict)

    def locus(self, path: Sequence[Segment]) -> str:
        """
        Write the locus of the node at a positional path of the document.

        An entry of a keyed list is written by the token `<property>=<value>` of the first listed
        property whose value in the entry is a non-empty string that no other entry holds under
        that property; another entry keeps its index. A path that leaves the document, such as the
        path of a missing field, is written positionally from the first missing step.

        Parameters
        ----------
        path : Sequence[str | int]
            Positional path of the node, from the root of the document.

        Returns
        -------
        str
            The JSON Pointer of the node, with keyed tokens.

        Examples
        --------
        >>> document = {"entries": [{"key": "u", "values": ["a", "b"]}]}
        >>> keys = EntryKeys(document, {id(document["entries"]): ("key",)})
        >>> keys.locus(["entries", 0, "values", 1])
        '/entries/key=u/values/1'
        """
        steps: list[Segment] = []
        node = self.document
        for step in path:
            written: Segment = step
            if isinstance(node, list) and isinstance(step, int):
                written = self._entry_token(node, step)
            steps.append(written)
            try:
                node = node[step]
            except (KeyError, IndexError, TypeError):
                node = None
        return pointer(steps)

    def _entry_token(self, entries: list[Any], index: int) -> Segment:
        """Return the keyed token of one entry of a list, or its index."""
        if index >= len(entries) or not isinstance(entries[index], Mapping):
            return index
        for name in self.keys.get(id(entries), ()):
            value = entries[index].get(name)
            if not isinstance(value, str) or not value or "=" in name:
                continue
            holders = sum(
                1 for item in entries if isinstance(item, Mapping) and item.get(name) == value
            )
            if holders == 1:
                return f"{name}={value}"
        return index


def entry_keys(
    document: Any, schema: Mapping[str, Any], registry: Registry | None = None
) -> EntryKeys:
    """
    Read the lists of a document whose schema declares the key of their entries.

    The schema of a list declares the key by `x-entry-key`, whose value is one property name or a
    list of property names in order of preference. A list matched by several subschemas takes the
    first declaration that the validator reaches. The keyword is read in every schema that the
    validator reaches, a referenced resource declaring its own `$schema` included.

    Parameters
    ----------
    document : Any
        The document, as returned by a JSON or YAML loader.
    schema : Mapping[str, Any]
        The schema of the document.
    registry : referencing.Registry, optional
        The resources that the references of the schema reach.

    Returns
    -------
    EntryKeys
        The keyed lists of the document.

    Examples
    --------
    >>> schema = {"properties": {"entries": {"type": "array", "x-entry-key": "key"}}}
    >>> document = {"entries": [{"key": "u"}]}
    >>> entry_keys(document, schema).locus(["entries", 0])
    '/entries/key=u'
    """
    keys, _ = keyed_validation(document, schema, registry)
    return keys


def _key_names(value: Any) -> tuple[str, ...]:
    """Return the property names that a value of `x-entry-key` declares, in order."""
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(name for name in value if isinstance(name, str))
    return ()


class _KeyedDialects:
    """
    The validator class of each dialect that one validation reaches, each reading `x-entry-key`.

    A validator that descends into a schema declaring `$schema`, such as a referenced resource,
    continues with the stock class of that dialect, which reads only the keywords of the dialect.
    Each class built here extends the class of one dialect with the reading of `x-entry-key`, and
    replaces the stock class of the next dialect by its own extension, so that the reading reaches
    every resource under the dialect that the resource declares.

    Attributes
    ----------
    found : EntryKeys
        The keyed lists read so far.
    classes : dict[type, type]
        The extension of each stock class of a dialect, built when the validation first reaches it.
    """

    def __init__(self, found: EntryKeys) -> None:
        self.found = found
        self.classes: dict[type, type] = {}

    def collect(self, _validator: Any, value: Any, instance: Any, _schema: Any) -> Any:
        """Record the keys that a value of `x-entry-key` declares for the list under validation."""
        if isinstance(instance, list):
            self.found.keys.setdefault(id(instance), _key_names(value))
        return iter(())

    def keyed(self, dialect: type) -> type:
        """Return the extension of the class of a dialect, which reads `x-entry-key`."""
        if dialect in self.classes.values():
            return dialect
        if dialect not in self.classes:
            extension: Any = validators.extend(dialect, {ENTRY_KEY: self.collect})
            stock_evolve = extension.evolve

            def evolve(validator: Any, **changes: Any) -> Any:
                evolved = stock_evolve(validator, **changes)
                target = self.keyed(type(evolved))
                if isinstance(evolved, target):
                    return evolved
                return target(
                    **{
                        attribute.alias: getattr(evolved, attribute.name)
                        for attribute in attrs.fields(type(evolved))
                        if attribute.init
                    }
                )

            extension.evolve = evolve
            self.classes[dialect] = extension
        return self.classes[dialect]


def keyed_validation(
    document: Any,
    schema: Mapping[str, Any],
    registry: Registry | None = None,
    formats: FormatChecker | None = None,
) -> tuple[EntryKeys, list[Any]]:
    """
    Validate a document against its schema, and read its keyed lists in the same pass.

    Each schema is read under the dialect that it declares by `$schema`, else under the dialect of
    the schema that reaches it, and the keys of a list are read under every dialect.

    Parameters
    ----------
    document : Any
        The document, as returned by a JSON or YAML loader.
    schema : Mapping[str, Any]
        The schema of the document; its patterns are read as ECMA-262 patterns.
    registry : referencing.Registry, optional
        The resources that the references of the schema reach, their patterns already rewritten
        by `python_schema` of the module `_ecma`.
    formats : jsonschema.FormatChecker, optional
        The values of `format` that the validation checks. Without it, `format` is an annotation,
        as JSON Schema specifies by default.

    Returns
    -------
    tuple[EntryKeys, list[jsonschema.ValidationError]]
        The keyed lists of the document, and the errors of the validator at the top level.

    Raises
    ------
    jsonschema.exceptions.SchemaError
        If the schema is not a valid schema of its dialect.
    """
    found = EntryKeys(document)
    converted = python_schema(dict(schema))
    base = validators.validator_for(converted)
    base.check_schema(converted)
    cls = _KeyedDialects(found).keyed(base)
    options: dict[str, Any] = {} if registry is None else {"registry": registry}
    validator = cls(converted, format_checker=formats, **options)
    errors = list(validator.iter_errors(document))
    return found, errors
