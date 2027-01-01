---
tags:
  - decision
status: accepted
created: 2026-10-31
revised: 2026-12-30
index: "[Architecture decisions](docs/adr/_index.md)"
aliases:
  - Findings profile decision
---
# Findings profile

> [!QUESTION] Goal: which subset of SARIF 2.1.0 do the producers of findings write, and how does the gate build from it an identity that survives edits and splits back into its components?

The [decision on tool roles](https://github.com/esther-poniatowski/geonexus/blob/main/docs/_decisions/tool-roles.md) of Geonexus assigns to Elenchos the findings profile, the construction of finding identities, the baselines and the runner of the checks. The accepted [decision on stable checker finding identities](https://github.com/esther-poniatowski/geonexus/blob/main/docs/_decisions/stable-checker-finding-identities.md) fixes what an identity holds: the checker and rule, the resource, a semantic locus, and a discriminator for two instances at one locus. It excludes the message, the severity, the line and column, and the repair. The present record decides how SARIF carries these components, and how they join into one string. The [findings profile](../profile.md) states the result normatively.

## Decision

**One run per producer.** A log holds one run per invocation of a producer, and Elenchos adds one run of its own. Elenchos never alters the `tool` object of a run. ^runs

**One logical location.** A result holds exactly one location, with exactly one top-level logical location whose `name` is `<resource>#<locus>`, or `<resource>` for the whole resource. The resource is `id:<identifier>` or `path:<path>`. The locus is a JSON Pointer for a key path, or a typed locus from a closed list (`link`, `task`, `slot`, `term`, `symbol`). ^logical-location

**Discriminator as the only partial fingerprint.** A producer writes `partialFingerprints["discriminator/v1"]` only, derived from the result alone: its rule and its own offending content, never other results of the log. Elenchos writes the identity in `fingerprints["elenchos/v1"]`. ^fingerprints

**Complete list of rules.** The driver lists every rule that the tool can emit, whether or not the run emits it. ^rules

**Incomplete runs declared as failed.** A partial run, stopped by design, and a failed run both hold one invocation with `executionSuccessful` false and a notification of level `error` stating why the analysis stopped. A partial run holds the results detected before the stop; a failed run whose analysis never began omits `results`. ^incomplete-runs

**Unanalyzed targets as results.** When a producer cannot analyze one target, it reports a result located at the target. The producer still analyzes the other targets. A folder absent from the workspace is such a target. The result has the level `error` and a rule of the reserved namespace `target/`. A run is incomplete only when the analysis as a whole cannot proceed, such as on an invalid configuration or on an invalid declared input. ^unanalyzed-targets

**Locations without a node of their own.** A finding on a field absent from the record takes the region of the closest existing ancestor node, and keeps the pointer of the missing field as locus. A finding on a file that exists only in a fetched dependency source is located where the consumer would materialize the file. A field path converts to a JSON Pointer by the [field-path specification of Anagraphe](https://github.com/esther-poniatowski/anagraphe/blob/main/docs/specification/field-paths.md), which the profile cites. ^absent-nodes

**Identity string.** The identity is `tool|ruleId|resource|locus|discriminator[|ordinal]`. Each component is normalized to NFC, then `%`, `|` and control characters are percent-escaped. Trailing empty components are removed, and a parser accepts a string only in its canonical form. ^identity-string

**Ordinal.** Results of one tool sharing one identity are sorted by line, column, message and input order, and the *k*-th receives the ordinal *k*, written from 2 on. ^ordinal

**Baselines as suppressions.** A baseline entry is an external suppression with status `accepted` and a justification. A producer writes no `suppressions` property. Elenchos adds a `suppressions` array to every result of every run of the merged log, empty when unsuppressed. `baselineState` is not written. ^baselines

**Renames.** The consumer declares a map of rules (tool and `ruleId`) and a map of resources (`path:` to `id:`), which Elenchos applies to stored suppressions. ^renames

**Publication.** Elenchos publishes the profile as the schema of a producer log, as the Python distribution `elenchos-profile` and as the TypeScript package `@elenchos/profile`, each tested on the vectors. A producer checks its log with one of them, read at a pinned commit, and implements no rule of the profile. *Amended on 2026-12-30*: the Python interface moves to the distribution `elenchos-profile`, in `packages/profile-python`. The module `elenchos_profile` of that distribution replaces the module `elenchos.profile` of the gate. The distribution carries its own version, and requires jsonschema, referencing and attrs alone. Therefore, a producer installs the profile without typer and Hodegos. ADR 0011 of Anagraphe separates a read distribution from a command line on the same grounds. The gate requires `elenchos-profile` at the exact version of its commit. *Amended on 2027-01-01*: every producer imports `elenchos_profile`. Therefore, the gate drops the module `elenchos.profile`. ^publication

**Canonical form.** The writers published by Elenchos write one form of each log, as [section 7 of the profile](../profile.md#7-canonical-form) states. In that form, every run holds one invocation. The URI of a file leaves the path characters of RFC 3986 unencoded, and encodes `:`. The text takes one byte form, and a property bag takes the sorted members and the numbers of RFC 8785. The validator still accepts every conforming form, so a producer with a writer of its own keeps its logs unchanged. Two routes were rejected. An invocation omitted from a complete run would leave a reader two forms to check. The default of `quote` in Python encodes every character but `/`, including the characters free in a path under RFC 3986. The order of the input in a property bag would leave the bytes of JavaScript apart, since a JavaScript object places integer-like names first. ^canonical-form

**Keyed entry.** The schema of a list declares the key of its entries by `x-entry-key`, and the pointer of a locus names such an entry by the token `<property>=<value>`. The token extends the resolution of a pointer under an array, and leaves version 1 in place. ^keyed-entry

## Constraints that decide the form

- **The elements of `logicalLocations` are alternatives.** SARIF lists in that array several expressions of one location (§3.28.4, NOTE). Therefore, a resource and its locus cannot occupy two elements.
- **A partial fingerprint repeats nothing deducible.** Appendix B advises an analysis tool against placing in `partialFingerprints` information deducible from the rest of the log. The tool, the resource and the locus are deducible; the discriminator is not.
- **A direct producer does not write `fingerprints`.** §3.27.16 leaves the property to converters and result management systems. Elenchos ingests the logs, so it writes the identity.
- **`/` occurs inside the components.** A `ruleId` is a hierarchical string (§3.27.5), and paths and JSON Pointers contain `/`. Therefore, `/` cannot separate the components.
- **A baseline is readable and states its reason.** The decision on stable identities requires each baseline entry to refer to the identity and to state its reason. Therefore, the identity is a readable string, and a suppression carries a justification.
- **No tool implements a format owned by another tool.** On 2026-11-19, the researcher ruled that a consumer of a format uses the implementation of its owner, as the driver "Owner implementations" of the decision on tool roles states. Before, each producer implemented the profile from its text and its test vectors, and three producers kept validators of their own. A producer still writes its log without a package of Elenchos, so the identity stays a short algorithm over the log.
- **JSON Schema relates no two members.** A schema cannot state that a `ruleId` names a rule of the driver, that a property opens on the driver name, that a `fullyQualifiedName` equals its `name`, or that a URI encodes a path. An interface in each language of a producer checks these four rules.
- **An index moves with its neighbours.** A pointer through a list names an entry by its position. An insertion or a reordering changes that position, and with it the identity of every finding below the entry.
- **An identity must not depend on other findings.** A suppression names one identity, so an identity that changes when another finding appears or disappears breaks its suppression without any change to its own finding.
- **SARIF ties incompleteness to failure.** §3.20.21 forbids a consumer to assume that a *failed* run holds every result, and no property declares a run that succeeded but stopped early.
- **Current baselines count identical occurrences.** 414 entries of the glossary baseline of Geonexus count several identical occurrences at one locus. A discriminator derived from the content cannot separate them.

## Options weighed

**Identity separator.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| `/`, as first drafted in the decision on tool roles | Matches the hierarchical strings of SARIF | `/` occurs inside a `ruleId`, a path and a pointer, so the string cannot be split back |
| A hash of the components | Fixed length; any character admitted | Unreadable in a baseline, so a reviewer cannot match an entry to its object |
| A JSON array of the components | Unambiguous with standard tooling | Quoting doubles in a JSON baseline, and every producer must reproduce one exact serialization |
| The unit separator U+001F | No escaping of printable characters | Invisible in an editor and in a diff |
| **`\|` with percent escaping** | Readable; splits back; escaping touches only `%`, `\|` and control characters, which are rare in the components | Taken |

**Placement of the resource and the locus.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| Two elements of `logicalLocations`, the resource first | Each component in a field of its own | Breaks §3.28.4: the elements are alternatives, not a container and its part |
| A nested location through `run.logicalLocations` and `parentIndex` | Conforms (§3.33.8); suits a consumer that groups results by container | Every producer maintains a run-level table, and the identity of a result can no longer be computed from the result alone. It would win if a consumer of the logs required the hierarchy |
| `partialFingerprints` keys `tool/v1`, `resource/v1`, `locus/v1` | Each component under a named key | Contradicts Appendix B, since the three are deducible |
| A `properties` bag | Free structure | Invisible to SARIF viewers and to any other result management system |
| **One logical location named `<resource>#<locus>`** | Conforms; one result suffices; the name serves for display | Taken |

**Baselines.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| `baselineState` against a previous run | A field of SARIF made for comparison | A SARIF baseline is a previous run: the state must appear on every result, and each vanished finding must be emitted as `"absent"`. A debt that may only shrink, with a reason, has no place in it |
| A baseline format outside SARIF only | No constraint from the standard | Viewers and other consumers of the log cannot see which findings are tolerated |
| **External suppressions with status `accepted`** | The baseline file is the external store of §3.35.2, and the log shows the suppression state of each result | Taken |

**Identical occurrences at one locus.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| The discriminator alone | No numbering | Cannot separate identical occurrences, so 414 counted entries would merge |
| The line number in the identity | Separates every occurrence | Any edit above the finding renames it, and Appendix B advises against absolute line numbers |
| A hash of the surrounding text | Survives edits elsewhere in the file | Changes with nearby edits; unreadable |
| One result per locus, with a count | No ordinal | Keeps count baselines, which the decision on stable identities treats as temporary migration controls |
| **An ordinal over the identical occurrences, in region order** | Reproduces the current counts exactly; readable | Taken. Removing the first occurrence shifts the ordinals of the others, which then match the shrunk baseline count by count |

**Discriminator.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| A discriminator written only when two results of one rule share a locus | Fewer discriminators | The identity of a finding changes when the other finding at its locus is repaired |
| **A discriminator derived from the result alone** | Stable under any change to the other findings | Taken. Identical occurrences need the ordinal of the gate |

**Publication of the profile.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| Each producer writes its own validator from the text and the vectors | No dependency of a producer on Elenchos | Each validator is a copy of the profile; three copies existed, and the researcher forbade them |
| The schema alone | One file, read in every language | Leaves the four rules that relate two members unchecked |
| The schema as a contract of the registry | Consumers select it through Kleisis | A log has no binding key `_schema` to name the contract |
| **The schema, a resource under its `$id`, with an interface in Python and in TypeScript** | Every rule is checked by the owner, in the two languages of the producers and readers | Taken |

**Key of a list entry.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| The index alone | Plain RFC 6901 | The identity of each finding below an entry changes when the list is reordered |
| The pointer of the list, with the key and the rest of the path in the discriminator, as Gnomon writes | Survives reordering | A reader must guess which entry holds the key, and another producer gives the same node another locus |
| A keyed token whose property each producer chooses | No declaration | Two producers may key one list differently |
| **A keyed token `<property>=<value>`, the property declared by `x-entry-key` in the schema of the list** | Survives reordering; one locus per node; a reader needs no schema to resolve it | Taken |

**Version of the keyed entry.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| Version 2 of the profile, with the key `elenchos/v2` | Marks the extension | Every suppressions file migrates, although every valid log stays valid and every identity stays unchanged |
| **Version 1, changed in place** | No migration; the decision on tool roles admits a change in place of an unreleased format | Taken. After the first release, a new locus form takes a new version |

**Rules of the driver.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| Only the rules emitted by the run, as §3.19.30 permits | Shorter log | The descriptors then change with the findings, and a reader cannot tell which rules the tool evaluated |
| **Every rule that the tool can emit** | The descriptors depend on the tool version alone; both current producers already write it | Taken |

**Declaration of an incomplete run.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| No declaration; the gate infers incompleteness from the exit status | No change to the log | A viewer of the log cannot see that results may be missing, and a producer stopping by design exits like one reporting findings |
| A property of the run, such as `<tool>/partial` | Separates a run stopped by design from a crash | Invisible to every consumer of SARIF but the gate, and the gate would read a key named after each tool |
| An invocation that succeeded, with a notification of level `warning` | Does not call a deliberate stop a failure | The standard attaches no incompleteness to a successful run, so other consumers would take the results as complete |
| **An invocation that failed, with a notification of level `error`** | The standard states the consequence sought (§3.20.21); one form for a partial run and a crash | Taken. A run stopped by design is labelled failed, which the notification qualifies |

**Report of an unanalyzed target.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| An incomplete run, stopped at the target | No rule to name | The other targets lose their analysis, and the gate locates the failure at the check, not at the target |
| A located result under a rule named by each producer | No reserved name | A reader of the merged log cannot select the unanalyzed targets of every tool by one name |
| A located result under one shared rule, `target/unanalyzed` | One exact name for every case | Merges cases that take different repairs, such as a member without checkout and a member whose command fails |
| A located result of `kind` `"open"` | The standard names an undecided result | §3.27.10 then forces the level `"none"`, so an unanalyzed target never blocks |
| **A located result of level `error`, under a rule of the reserved namespace `target/`** | One prefix selects every case, and each case keeps its rule | Taken |

**Region of a field absent from the record.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| No region | Nothing to compute | The physical location then denotes the whole file, although the absence was detected in one node |
| The parent as locus | The locus names an existing node | Two missing fields of one parent merge into one identity, or need a discriminator |
| **The region of the closest existing ancestor, with the pointer of the missing field as locus** | The region shows where to add the field; the locus keeps one identity per missing field | Taken |

**Location of a file of a fetched source.**

| Option | Benefit | Reason it is not taken |
| ------ | ------- | ---------------------- |
| The staging path of the run | The file exists there | The path changes from one run to the next, and so does the identity |
| The record declaring the dependency, with the dependency as locus | The physical location exists | The file is lost from the identity, and named by the message alone |
| **The path where the consumer would materialize the file** | Names the dependency and the file; independent of the progress of the run | Taken. The physical location may name a file absent from the disk |

## Consequences

- **Decision on stable checker finding identities.** Acceptance of this record amends that decision in the same change. Elenchos, not a shared checker library, builds the identity. The fields of a finding are those of the profile, not `id`, `rule_id`, `resource` and `locus`. An ordinal numbers identical occurrences beside the discriminator, and the locus types `term` and `symbol` join the admitted loci. Its sentence "A checker reports two diagnostics that receive the same identifier" contradicts its own driver *Distinguishes instances*, and is rewritten.
- **Decision on tool roles.** Its section "Findings" omits the locus types `term` and `symbol` and the `uriBaseId` of relative URIs. It also lists the rename maps under the `properties` bag, although they belong to the configuration of the consumer. These points are corrected when the present record is accepted.
- **Producers.** Each producer that stays writes the profile; the [producer and baseline migration](../producer-migration.md) maps each current output.
- **Validators of the producers.** Kleisis, Ekthesis and Anagraphe delete their own validators of the profile, and check their logs with `elenchos_profile`, pinned at a commit.
- **Keyed lists.** Gnomon declares `x-entry-key` in the schemas of its keyed lists, and writes keyed tokens instead of moving the key into the discriminator; the identities of its findings in keyed lists change once. Ekphrasis resolves loci through `@elenchos/profile`.
- **Baselines.** The current count baselines convert into suppressions through the ordinal, one identity per counted instance.
- **Prose rules.** A locus for prose rules (Hermeneia, glossary occurrences) remains open. A new locus type, such as `section:`, takes a new version of the profile and of its key.
- **Producers in place.** Ekthesis and Kleisis list every rule and derive their discriminators from each result alone. Ekthesis must give a finding on an absent field the region of the closest existing ancestor, where it now writes none. Kleisis must declare each run stopped at a first failure as an incomplete run.
- **Unanalyzed targets.** Stelion renames `member/skipped`, `member/failed` and `member/no-log` to `target/skipped`, `target/failed` and `target/no-log`. Vitruv reports a tool folder absent from the workspace as a result of `target/absent-folder`; before, such a folder stopped its run.
- **Normalization.** The whole identity string is not NFC in general, since an escape can precede a combining mark. Every consumer compares identities code point by code point, without normalizing them again.

---

## Sources

Marks follow the [legend of reading marks](../../CONTRIBUTING.md#^reading-marks).

- [oasis2023] ◐ [OASIS, *Static Analysis Results Interchange Format (SARIF) Version 2.1.0 Plus Errata 01*, OASIS Standard, 28 August 2023](https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/sarif-v2.1.0-errata01-os-complete.pdf); the clauses cited by the findings profile, each quoted there with its mark
