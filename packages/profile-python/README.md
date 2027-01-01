# elenchos-profile

The distribution `elenchos-profile` implements the findings profile of Elenchos in Python, for a tool that writes or reads findings logs. The distribution offers five operations:

- the construction of a producer log in the canonical form of the profile, and its file;
- the check of a producer log against the profile;
- the identity of each result of a log, as the gate writes it;
- the name of a logical location, written from a resource and a locus, and split back into them;
- the resolution of a locus against its document, and the writing of the locus of a node, keyed entries included.

The specification is the [findings profile](../../docs/profile.md); the vectors of [`specs/vectors/`](../../specs/vectors) fix the verdicts, and the tests of the distribution run them. A producer depends on this distribution alone, without the gate. The gate of Elenchos, the distribution `elenchos`, depends on it.

## Installation

A producer can pin `elenchos-profile` by its wheel. The pin can appear in `project.dependencies` in `pyproject.toml` or under `pip` in `environment.yml`.

```text
elenchos-profile @ https://github.com/esther-poniatowski/elenchos/releases/download/<tag>/<wheel>#sha256=<digest>
```

The [release](https://github.com/esther-poniatowski/elenchos/releases) supplies `<tag>`, the filename `<wheel>` of the `elenchos_profile` wheel and its `sha256` digest.

For Git dependencies, conda-lock 4.0.4 drops the fragment `#subdirectory=packages/profile-python` before the solver runs. The solver reads `elenchos` at the repository root and rejects the name `elenchos-profile`.

When a producer and Elenchos change together, the producer installs a local clone of Elenchos in editable mode instead:

```sh
pip install -e ../elenchos/packages/profile-python
```

## Interface

The module `elenchos_profile` is the interface, and its `__all__` lists every public name. The modules below it open on an underscore: they are private, and they can change without a change of the version.

| Name | Returns |
| --- | --- |
| `build_log(tool, findings, outcome=Complete(), column_kind="unicodeCodePoints", properties=None)` | the log of one run in the canonical form; raises `ProfileError` when the records give no conforming log |
| `log_text(log)` | the canonical text of a log; raises `ProfileError` on a value outside the canonical form |
| `write_log(path, log)` | `None`; writes the canonical text to the file, and creates its folder |
| `Tool`, `Rule`, `Finding`, `Region` | the records of a run: the producer and its rules, each finding with its resource, locus, file and region |
| `Complete`, `Incomplete` | the outcome of a run; an incomplete run states its reasons, and whether its analysis began |
| `violations(log)` | each `Violation` of a producer log: the JSON Pointer of the node and the broken rule; empty when the log conforms |
| `identities(log)` | the identity of each result with its ordinal, in log order; raises `ProfileError` unless the gate accepts the log |
| `location_name(resource, locus)` | the name of a logical location |
| `split_location_name(name)` | the decoded resource and the locus of a name; raises `ProfileError` for a name that breaks the form of `location_name` |
| `resolve_locus(document, locus)` | the `Resolution` of a pointer locus: the positional path of the deepest node reached and the tokens left below it; `None` for a typed locus |
| `entry_keys(document, schema, registry=None)` | the `EntryKeys` of a document, whose method `locus(path)` writes the locus of a node with keyed tokens |
| `pointer(path)` | the JSON Pointer of a positional path |
| `profile_schema()` | the schema of a producer log |
| `PROFILE_SCHEMA_ID` | the absolute `$id` of the schema of a producer log |
| `ENTRY_KEY` | the keyword `x-entry-key`; a schema names with it the property that keys the entries of a list |

## Version

The version of the distribution is raised by hand when its interface or its behaviour changes, and the release of the gate leaves it unchanged. The distribution `elenchos` requires `elenchos-profile` at the exact version of the same commit.
