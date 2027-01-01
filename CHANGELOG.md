# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Each release of Elenchos includes a wheel of `elenchos-profile` at the version of the profile. The [wheel pin](packages/profile-python/README.md#installation) works with pip and conda-lock 4.0.4.

### Changed

- The profile states which failures a result of `target/<reason>` reports: a failure that the target itself must repair, such as an unreadable file. A crashed rule of the producer and an invalid declared input, such as a schema or a registry, make the run incomplete. When a rule reads only targets of one form, it may leave a target of another form unevaluated, provided that the target carries a result of level `"error"` ([section 3, unanalyzed targets](docs/profile.md#3-log-and-run)).

### Removed

- **Breaking.** The module `elenchos.profile` leaves the distribution `elenchos`, since no producer imports it. A producer imports the interface of the profile from the module `elenchos_profile` of the distribution `elenchos-profile`.

## [0.2.0] - 2026-12-31

### Added

- Version 4 of the configuration, `elenchos:configuration@4`, published as `configuration.v4.schema.json` and exported by the registry ([gate configuration](docs/configuration.md#1-configuration)). Version 4 adds two keys:
  - `checks.<name>.logs`, a folder of logs that replaces `log`; the command names it by `{logs}`. The gate deletes the files `*.sarif` directly inside the folder before the run, then reads and validates each of them on its own. An invalid log yields its own result of `check/invalid-log`, whose discriminator is the path of the log, and the valid logs keep their runs.
  - `policy.resources`, the levels that block for the results of a `path:` resource. When a key ends with `/`, it covers its folder, and the longest matching key wins. These levels override the `block` of the check, and `policy.rules` overrides them.

  The gate still reads version 3. When a file of version 3 holds a key of version 4, the message names the `_schema` to declare.
- `elenchos validate` validates the frontmatter of each note that names no contract against the metadata schema named by `indexes.metadata_schema` in the configuration of Anagraphe, under the rule `frontmatter/invalid`. A consumer that names such a schema may receive new findings. The extra `validate` requires `anagraphe-read` 0.15 or later.
- `elenchos validate` reports each property excluded by `unevaluatedProperties: false` at its own pointer. The command reported the whole object once.
- **Breaking.** `elenchos validate` rejects a text that breaks `format: date`, such as `2026-13-45`. The command read every `format` as an annotation. The other formats remain annotations ([record validation](docs/validation.md#^formats)). The function `elenchos.profile.keyed_validation` takes the formats to check as its argument `formats`.
- The Python distribution `elenchos-profile`, in `packages/profile-python`, whose module `elenchos_profile` holds the interface of the findings profile. A producer installs it without the gate, since it requires only jsonschema, referencing and attrs. The distribution carries its own version, and `elenchos` requires it at the exact version of the same commit. A CI job runs its tests with the distribution installed alone ([decision on the profile](docs/adr/findings-profile.md#^publication)).
- Version 0.2.0 of `@elenchos/profile` adds the writer of a producer log in TypeScript. The function `buildLog` builds the log of a run from plain records, and the function `logText` writes the bytes that the Python writer writes for the same input. The entry `@elenchos/profile/node` adds the function `writeLog`, and the main entry still imports no Node module. The tests of the package build every canonical vector.
- Version 0.3.0 of `elenchos-profile` writes each property bag in the form of RFC 8785 ([profile, section 7](docs/profile.md#7-canonical-form)). The bag and each object inside it sort their members by the UTF-16 code units of the names, and each number takes the form of ECMA-262. Then the Python and TypeScript writers write the same bytes for every bag. The writer refuses a non-finite number, an integer beyond 2^53 - 1 and a lone surrogate. Version 0.2.0 wrote a non-finite number as `NaN`, and JSON excludes that token. The function `log_text` moves to the private module `_text`, and the package still exports it.
- Version 0.2.0 of `elenchos-profile` adds the writer of a producer log. A `Tool` record describes the producer and holds its `Rule` records. A `Finding` record describes one finding, and a `Region` record locates it in a file. The outcome of the run is `Complete` or `Incomplete`. The function `build_log` returns the log in the canonical form, and raises `ProfileError` unless the log conforms. The function `log_text` returns its text, and the function `write_log` writes the text to a file. The canonical vectors now hold the input of each log, and three cases cover resources `id:`, properties and escapes.
- The findings profile states the canonical form of a log ([profile, section 7](docs/profile.md#7-canonical-form)). The writers of Elenchos write that form: one invocation in every run, unencoded path characters in the URI of a file, and one byte form. The validator still accepts every conforming form. The canonical vectors and the URI vectors fix the form. The unverified and open points are now numbered 8.

### Fixed

- `elenchos validate` reads a relative `$ref` from the folder of the file that holds it, as Kleisis does, whatever `$id` the file declares. The command ended with a traceback on such a reference.
- `elenchos validate` stops with status 2, and names the reference, when a reference of a schema reaches no schema. The command ended with a traceback.
- `elenchos validate` reads a date written without quotes as text, as the data model of JSON does. The command reported the date as a value of the wrong type. A key of another type than text, such as `2024`, is read as text too.

### Changed

- **Breaking.** The modules of the profile leave the distribution `elenchos`:
  - `elenchos.identity`, `elenchos.sarif` and `elenchos.ecma` become the private modules `_identity`, `_sarif` and `_ecma` of `elenchos_profile`;
  - `elenchos.profile` splits into the private modules `_violations` and `_loci` of `elenchos_profile`, and becomes a re-export of the interface of `elenchos_profile` until no producer imports it;
  - `ProfileError` moves from `elenchos.errors` to `elenchos_profile`;
  - the schema of a producer log moves to `packages/profile-python/src/elenchos_profile/schemas/`, and the registry of Kleisis no longer lists it as a resource. Its `$id` is unchanged.

  When an environment installs `elenchos` from a commit, the environment also installs `elenchos-profile` from the same commit.
- **Breaking.** The Python interface of the runner changes in three places:
  - the tuple `CheckOutcome.failures` replaces `CheckOutcome.failure`, since a check may fail once per log of its folder;
  - `Check.log` is None for a check that declares `logs`;
  - `Policy.blocking_levels` takes the resource of the result as its fourth parameter.

  The message on a wrong or absent `_schema` names `elenchos:configuration@4`.
- **Breaking.** `elenchos validate` reports a value that satisfies no branch of an `anyOf` or a `oneOf` by the errors of the branch that the value means, each at its own pointer. The command reported the whole value once. A suppression of such a finding is accepted again. The [record validation](docs/validation.md#^nearest-cause) defines the branch meant.
- **Breaking.** Elenchos requires Hodegos, and its extra `validate` requires Kleisis and `anagraphe-read`, by version ranges instead of Git commits. pip finds these tools on no index, so a consumer that installs through pip names each of them, and Merismos for the extra, at a commit of its own. The conda recipe now names no Git URL, which conda rejects.
- The findings profile states how a producer reports an unanalyzed target. The producer writes a result of level `error` at the target, under a rule of the reserved namespace `target/`, and analyzes the other targets. A run is incomplete only when the analysis as a whole cannot proceed ([profile, section 3](docs/profile.md#3-log-and-run)).
- The vectors of the profile name their sample drivers under the neutral namespace `lab`, with `lab-other` for a second tool, in place of the names of tools and consumers that depend on Elenchos. The identity vectors change the tool component of their expected identities accordingly, and every other component stays. The rejected vectors and the nonconforming vector `property-of-another-tool` take the same names. A consumer that runs the vectors at a former tag keeps the former names; the tarball of `@elenchos/profile` ships no vector.
- The identity vectors replace the rules, paths, identifiers and terms taken from a consumer by neutral samples, such as `example/forbidden-term`, `docs/guides/` and `id:sample-record`, and their expected identities change accordingly. Each sample keeps what its vector checks. The case `vault-folder` is renamed `folder-resource`.
- The identity, locus and nonconforming vectors, the tests and the examples replace the samples taken from tools that depend on Elenchos by neutral ones: rules such as `example-schema` and `example/unresolved`, the record `id:item-ab12`, and the keyed lists `entries`, `groups` and `sections`, keyed by `key`, `name`, `alias` and `id`. The case names stay.
- The identity and nonconforming vectors, the doctests of `identity.py` and `suppressions.py` and the tests name no tool that depends on Elenchos, a value held inside a compound included. The drivers become `lab` and `lab-other`, the rules become `example/broken`, `example-x/broken`, `example/stale` and `example/unavailable`, the locus of the vector `partial-run` lies in `config/lab.yml` with the discriminator `lab-other`, and the property of the vector `property-of-another-tool` becomes `lab-other/detail`. The vector `whole-file` names the file `example-items.schema.yaml`, and the vector `non-ascii-pointer` takes the key `★` (U+2605) in place of a symbol taken from a consumer. Each expected identity was recomputed with `elenchos.profile.identities`. Each vector keeps what it checks, and its case name.

## [0.1.0] - 2026-12-07

### Added

- The schema of a producer log, `findings-profile.schema.json`, published under its absolute `$id` and listed as a resource of the registry of Elenchos. The schema holds every rule of sections 3 and 4 of the profile expressible in JSON Schema.
- The module `elenchos.profile`, the Python interface of the profile:
  - `violations` checks a log against the schema and the four rules relating two members of a log;
  - `identities` returns the identities written by the gate;
  - `resolve_locus` and `entry_keys` read and write loci.
- The TypeScript package `@elenchos/profile`, in `packages/profile`, which checks a log, splits location names and resolves loci. A release attaches its tarball.
- The keyed entry of a list in the locus of a finding: the schema of a list declares the key of its entries by `x-entry-key`, and the pointer writes the entry as `<property>=<value>`. Version 1 of the profile takes it in place, since every valid log stays valid and every identity unchanged.
- The vectors `nonconforming.json` and `loci.json`, and the vector `keyed-entry` of the identity vectors. The identity and rejected vectors list the rules of their drivers, so that each vector breaks exactly one rule.
- The command `elenchos validate` validates each record against the schema named by its binding, and writes its findings under the driver `elenchos-validate`. The command reads the records through `anagraphe-read` and the registry through Kleisis, both in the new extra `validate`.
- The configuration of Kleisis, `config/kleisis.yml`, and its registry `specs/schema-registry.yml`. The registry exports `elenchos:configuration@3` and `elenchos:suppressions@1`, and declares the keyword `x-entry-key`.

- The option `--anagraphe-config PATH` of `elenchos validate` names the configuration of Anagraphe kept outside the root, `.config/` and `config/`, such as `config/tools/anagraphe.yml`. The path is read from the current folder, and a file absent stops the check with status 2 and a failed run. Without the option, the check reads `anagraphe.yml` at one of these places, as before.
- The placeholder `{log}` in the command of a check: before running the command, Elenchos replaces it, in each argument, by the absolute path of the log of the check. A command names its log once, instead of repeating the path of `log`.

### Fixed

- A scoped run no longer reports as stale the entry of a scoped check outside its scope when the same tool also runs on the whole root. An unmatched entry is judged by the runs whose driver lists its rule, and by every run of its tool only when none lists it.
- `entry_keys` and `elenchos validate` read `x-entry-key` in a referenced resource that declares `$schema`. The validator of jsonschema switches to the stock class of the dialect of such a resource, which dropped the reading of the keyword, so the entries of its lists kept their indexes. Each resource is still read under the dialect that it declares. Elenchos now imports `attrs` directly, and declares it as a dependency.

### Changed

- **Breaking:** Elenchos requires Hodegos 0.1 or later. Therefore, Elenchos searches `config/elenchos.toml`, and no longer searches a folder that a file `hodegos.yml` lists. A file `hodegos.yml` left at the root is ignored, so an invalid one no longer stops `check`, `update` or `validate`. A root that holds both `config/elenchos.toml` and another place of the file stops the command with status 2.
- **Breaking:** The extra `validate` requires Kleisis 0.2 or later and `anagraphe-read` 0.13 or later. Therefore, the command `validate` reads a configuration of Anagraphe in the format `anagraphe:configuration@4`, and stops on the format `@3` with status 2. The command reads `anagraphe.yml` at the root, in `.config/` or in `config/`, and no longer in `config/tools/`. The extra installs Merismos, which `anagraphe-read` requires.
- **Breaking:** Hodegos resolves the root of a command and locates `elenchos.toml`, as its [specification](https://github.com/esther-poniatowski/hodegos/blob/main/docs/specification.md) states. The file lies at the root, in its subfolder `.config/`, or in its subfolder `config/`. Elenchos no longer reads `config/tools/elenchos.toml`: the option `--config` names a file kept in that folder or in any other folder. `discover_root` and `discover_configuration` replace `find_root` and `locate_configuration`, and the constants `SETTINGS_PLACES` and `ROOT_VARIABLE` are removed. The distribution requires `hodegos`. The command `validate` stops with status 2 when two places of the root hold `elenchos.toml`.
- The schemas move from `specs/schemas/` to `src/elenchos/schemas/`, so that the Python package ships them; their `$id`s are unchanged.
- The distribution requires `jsonschema` and `referencing`.

- The key `output` and the key `log` of each check are optional. The merged log goes by default to `build/elenchos/gate.sarif`, and the log of a check to `build/elenchos/<name>.sarif`, below the root. A check that declares no `log` and holds no placeholder is read at the default place; when its command writes no log there, it fails with `check/missing-log`, and the message names the placeholder. The defaults obey the rule of unique logs, so a check named `gate` without `log` conflicts with the default output. A configuration that declares both keys is read as before, unless an argument of a command holds the text `{log}`, which is now replaced; no configuration of the workspace holds it, and the format stays `elenchos:configuration@3`, unreleased.

- The configuration file is found without `--config`: Elenchos reads `elenchos.toml` at the one place of the root that holds it, and stops with exit status 2 when two places hold it or none does. `-c`, `--config` remains to name another file; an absent named file exits 2.
- The root comes from the new option `-r`, `--root`, then from the environment variable `ELENCHOS_ROOT`, then from the nearest folder, from the current one upwards, that holds the configuration file at one of its places, then from the current folder.
- The configuration format is version 3. Every path of the file resolves against the root, never against the folder of the file. Versions 1 and 2 are no longer read.
- The configuration file and the suppressions file declare their format as their first key: `_schema = "elenchos:configuration@3"` and `"_schema": "elenchos:suppressions@1"`. The key replaces `version`, without an alias. A file with an absent or another identifier stops with status 2 and a message that names the expected value. A file that still carries `version` receives the value to write; the suppressions file holds justifications written by a person, so it is rewritten by hand. `elenchos update` writes `_schema`.

### Removed

- The key `root` of the configuration file, replaced by the option `--root` and the variable `ELENCHOS_ROOT`.
- The option `elenchos update --check NAME`, replaced by `--only NAME`, since `--check` is reserved for a run that writes nothing.
