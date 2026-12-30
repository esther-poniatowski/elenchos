"""
Interface of the findings profile of Elenchos: the writer and the check of a producer log.

The distribution ``elenchos-profile`` serves the producers of findings, which write and check
their logs without installing the gate. A producer describes its run by the records :class:`Tool`,
:class:`Rule`, :class:`Finding` and :class:`Region`, with the outcome :class:`Complete` or
:class:`Incomplete`. The function :func:`build_log` converts the records into a conforming log in
the canonical form, and :func:`write_log` writes its text. A producer checks a log with
:func:`violations` and states the identity of each of its findings with :func:`identities`. A
reader of a log resolves the locus of a finding against its document with :func:`resolve_locus`,
and a producer builds the locus of a node with :func:`entry_keys`, which reads the keys that a
schema declares by ``x-entry-key``. The specification is ``docs/profile.md`` in the repository of
Elenchos.

This module is the interface of the distribution, and every name of ``__all__`` is part of it. The
modules whose names open on an underscore are private: the gate of Elenchos imports them, and
their names and contents change without a change of the version of the distribution.

Examples
--------
A producer writes the log of its run::

    from elenchos_profile import Finding, Rule, Tool, build_log, write_log

    tool = Tool("lab", "1.0.0", [Rule("example/broken", "a broken link", "error")])
    findings = [Finding("example/broken", "the link to b.md is broken", "path:docs/a.md")]
    write_log(path, build_log(tool, findings))
"""

from ._errors import ProfileError
from ._loci import ENTRY_KEY, EntryKeys, Resolution, entry_keys, pointer, resolve_locus
from ._sarif import location_name, split_location_name
from ._violations import PROFILE_SCHEMA_ID, Violation, identities, profile_schema, violations
from ._text import log_text
from ._writer import (
    Complete,
    Finding,
    Incomplete,
    Region,
    Rule,
    Tool,
    build_log,
    write_log,
)

__all__ = [
    "ENTRY_KEY",
    "PROFILE_SCHEMA_ID",
    "Complete",
    "EntryKeys",
    "Finding",
    "Incomplete",
    "ProfileError",
    "Region",
    "Resolution",
    "Rule",
    "Tool",
    "Violation",
    "build_log",
    "entry_keys",
    "identities",
    "location_name",
    "log_text",
    "pointer",
    "profile_schema",
    "resolve_locus",
    "split_location_name",
    "violations",
    "write_log",
]
