"""
Interface of the findings profile of Elenchos: the check of a producer log, its identities, loci.

The distribution ``elenchos-profile`` serves the producers of findings, which check their logs
against the profile without installing the gate. A producer checks its log with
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
A producer checks the log that it writes::

    from elenchos_profile import violations

    assert violations(log) == []
"""

from ._errors import ProfileError
from ._loci import ENTRY_KEY, EntryKeys, Resolution, entry_keys, pointer, resolve_locus
from ._sarif import location_name, split_location_name
from ._violations import PROFILE_SCHEMA_ID, Violation, identities, profile_schema, violations

__all__ = [
    "ENTRY_KEY",
    "PROFILE_SCHEMA_ID",
    "EntryKeys",
    "ProfileError",
    "Resolution",
    "Violation",
    "entry_keys",
    "identities",
    "location_name",
    "pointer",
    "profile_schema",
    "resolve_locus",
    "split_location_name",
    "violations",
]
