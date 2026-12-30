---
tags:
  - specification
index: "[Elenchos documentation](docs/_index.md)"
aliases:
  - Record validation
---
# Record validation

The check `elenchos validate` validates each record of a consumer against the schema of the contract that the record names. The check also validates the frontmatter of each note that names no contract against the metadata schema of the consumer. The check writes its findings in the [findings profile](profile.md), under the driver `elenchos-validate`, and the gate runs it as any other check of the [gate configuration](configuration.md). The grounds of its form are recorded in the [decision on record validation](adr/record-validation.md).

## 1. Inputs

The check reads four inputs of the consumer, each through the tool that owns it:

- the **records**, read through `anagraphe-read` from the configuration of Anagraphe of the consumer. A record is the frontmatter of a note, or the top-level mapping of a JSON or YAML document, or of a TOML document declared with a `toml` source by the configuration. The walk skips the files that the configuration exempts, the record registry, and the files of nested repositories;
- the **binding key**, read from the same configuration: the property naming the contract of a record, `_schema` by default;
- the **schema registry**, named by the key `targets.records.registry` of the same configuration, and read through the public reader of Kleisis. The registry gives the schema of each contract, and the file of each absolute `$id` reached by a reference;
- the **metadata schema**, optional: the JSON Schema of the frontmatter of a note, named by the key `indexes.metadata_schema` of the same configuration. ^metadata-schema

A schema reaches another one in two ways, as Kleisis reads them. An absolute `$ref` names the `$id` of a schema that the registry maps. A relative `$ref` names a file from the folder of the file that holds the reference, whatever `$id` that file declares; the named file must lie inside the root. The check fetches no other address.

The configuration of Anagraphe is the file `anagraphe.yml` at one place of the root: the root itself, its subfolder `.config/`, or its subfolder `config/`. A consumer keeping the file in another folder, such as `config/tools/`, names it with the option `--anagraphe-config` (section 3). Without the option, a file kept in another folder is not read: a root holding no file at its places has the empty configuration, which declares no schema registry, so the check cannot run.

The contract named by a note decides its schema, so the metadata schema applies only to a note whose binding key holds no value. A note without frontmatter is validated as an empty mapping, so each key that the metadata schema requires is reported as missing. The check skips a JSON, YAML or TOML record whose binding key holds no value, and each such note when the consumer names no metadata schema. The check also skips an unreadable or unparsable record, since `anagraphe targets check` reports it as `unreadable-record`.

## 2. Rules

Every result has the level `error`. Its resource is `id:<identifier>` when the schema of the record declares its identifier by `x-identifier` and the record holds a string there, and `path:<path>` otherwise.

| `ruleId` | Case | Locus | Discriminator |
| --- | --- | --- | --- |
| `binding/malformed` | the binding key holds no contract identifier of Kleisis | the pointer of the binding key | the value held |
| `binding/unregistered` | the binding key names a contract absent from the schema registry | the pointer of the binding key | the contract |
| `record/invalid` | the record breaks the schema of its contract | the pointer of the offending node | the keyword of JSON Schema that fails |
| `frontmatter/invalid` | the frontmatter of a note naming no contract breaks the metadata schema | the pointer of the offending node | the keyword of JSON Schema that fails |

The locus of a `record/invalid` or `frontmatter/invalid` result follows the profile:

- the pointer writes a keyed token for each entry of a list whose schema declares `x-entry-key` ([profile, section 4.5](profile.md#45-logical-location-resource-and-locus));
- a missing required property has the pointer of the missing property as locus, and the region of its closest existing ancestor ([profile, section 4.4](profile.md#44-physical-location));
- each property excluded by `additionalProperties: false` or `unevaluatedProperties: false` gives one result, at the pointer of that property;
- a value that satisfies no branch of an `anyOf` or of a `oneOf` gives the results of the branch that the value means, as defined below;
- any other failure gives one result, at the pointer of the node at which the validator reports the failure.

A branch is excluded when it rejects the type of the value, or the constant that the branch requires of the value or of one of its properties by `const`. The value means the one branch that remains. For example, an entry holding `kind: release` means the branch that states `kind: {const: release}`, so a missing `tag` is reported at `/tag` of that entry. When no branch or several branches remain, the failure gives one result at the pointer of the value, with the keyword `anyOf` or `oneOf`. A value that satisfies several branches of a `oneOf` gives that same result. The branch meant is read in the same way when it holds a union in its turn. ^nearest-cause

A schema describes the data model of JSON, so the check reads each record in that model. A YAML or TOML date or time becomes its text in ISO form, such as `2026-11-19`, whether the record quotes it or not. A date alone keeps the text written in the record; a date with a time zone may change its form, such as `Z` into `+00:00`. A key of another type than text, such as `2024`, becomes its text.

The check rejects a text that breaks the keyword `format: date`, such as `2026-13-45`, with the discriminator `format`. A valid date has the form `YYYY-MM-DD` and names a day of the calendar. Every other value of `format` remains an annotation, as JSON Schema specifies by default. ^formats

The patterns of a schema follow ECMA-262, as JSON Schema states: `$` matches only at the end of the string, also in Python.

Once the registry of the consumer holds the contract, the check also covers a record naming a contract of another tool, such as the configuration of that tool. The consumer then declares that tool as a dependency in its configuration of Kleisis, and selects the contract. Without that declaration, the record yields `binding/unregistered`.

## 3. Command

```sh
elenchos validate
elenchos validate --format sarif --output build/elenchos/records.sarif
elenchos validate notes/ data/items.yml
elenchos validate --anagraphe-config config/tools/anagraphe.yml
```

The root comes from `--root`, from the environment variable `ELENCHOS_ROOT`, or from the search of the gate configuration ([gate configuration](configuration.md)), which Hodegos resolves. The command reads no gate configuration, but two places of the root holding `elenchos.toml` stop it with status 2. The option `--anagraphe-config` names the configuration of Anagraphe, read from the current folder, as `--config` names the gate configuration. Paths given after the options restrict the report to the records below them. The option `--format` takes `text`, the default, or `sarif`; the option `--output` names the file of the report. Without `--output`, the report goes to standard output.

The exit status is 0 when no record or note breaks its schema, 1 when one does, and 2 when the check cannot run. The check cannot run in five cases:

- the configuration of Anagraphe is invalid, or the file named by `--anagraphe-config` does not exist;
- the configuration lacks the section `targets`, or the schema registry in it;
- the registry, a schema, the metadata schema included, or a resource cannot be read;
- a schema is invalid;
- a reference of a schema reaches no schema.

With `--format sarif`, the log then holds a failed run, whose notification states the reason, and no results.

A consumer declares the check in its gate configuration:

```toml
[checks.records]
command = ["elenchos", "validate", "--format", "sarif", "--output", "{log}"]
scope = "paths"
```

The gate runs the command from the root, so a path given to `--anagraphe-config` in the command is read from the root:

```toml
[checks.records]
command = ["elenchos", "validate", "--anagraphe-config", "config/tools/anagraphe.yml", "--format", "sarif", "--output", "{log}"]
scope = "paths"
```

## 4. Installation

The check needs the extra `validate`: `pip install "elenchos[validate]"`. The extra installs `anagraphe-read`, Kleisis and PyYAML. The gate and the distribution `elenchos-profile` need none of these packages. pip finds the sibling tools on no index, so an environment installs Hodegos, Kleisis, Merismos and `anagraphe-read` first, from the commits that `environment.yml` pins. The gate requires `elenchos-profile` from its own commit. An environment installs that distribution from the subdirectory `packages/profile-python` of the commit.
