---
tags:
  - specification
index: "[Elenchos documentation](docs/_index.md)"
aliases:
  - Gate configuration
---
# Gate configuration

This specification fixes the two files through which a consumer declares the inputs of the gate: the configuration, listing the checks and the severity policy, and the suppressions file, listing the tolerated findings. It also fixes how `elenchos check` runs the checks and decides its exit status. The grounds of each choice, and the options weighed, are recorded in the [decision on the runner and the suppressions](adr/runner-and-suppressions.md). The SARIF objects that the gate reads and writes follow the [findings profile](profile.md).

The configuration names the paths of the consumer. Elenchos locates the root of the consumer and the configuration file through [Hodegos](https://github.com/esther-poniatowski/hodegos/blob/main/docs/specification.md), and places the logs and the merged log in `build/elenchos/` when the configuration places none:

```sh
elenchos check                                        # from the root or any folder below it
elenchos check --root PATH --config FILE              # both named explicitly
```

**Root.** The root is the folder in which the checks run and against which every path of the configuration resolves. Elenchos takes the first answer among:

1. the option `-r`, `--root`;
2. the environment variable `ELENCHOS_ROOT`;
3. the nearest folder, from the current folder upwards, that holds `elenchos.toml` at one of its places;
4. the current folder.

**Configuration file.** The configuration file is named `elenchos.toml`. Without `-c`, `--config`, Elenchos reads the file at the one place of the root that holds it. The places are the root itself, its subfolder `.config/`, and its subfolder `config/`, as the [specification of Hodegos](https://github.com/esther-poniatowski/hodegos/blob/main/docs/specification.md#the-places-of-a-folder) states. When two places hold the file, the gate refuses to run and names both. When no place holds it, the gate also refuses to run, since it has no built-in checks. The table `[tool.elenchos]` of `pyproject.toml` is not a place, since a result of the gate locates a failed check by a pointer into the whole configuration file. A consumer keeping its configuration in another folder, such as `config/tools/`, names the file with `--config`. The search of the root does not see that file, so the command runs from the root or names it with `--root`:

```sh
elenchos check --config config/tools/elenchos.toml               # from the root
elenchos check --root PATH --config PATH/config/tools/elenchos.toml
```

A file named by `--config` and absent is an error. A path given on the command line, to `--root`, `--config` or as a scope, is read from the current folder.

## 1. Configuration

The configuration is a TOML file, published as the JSON Schema [configuration.v4.schema.json](../src/elenchos/schemas/configuration.v4.schema.json). Format 4 adds two keys to format 3: `checks.<name>.logs`, the folder of logs of a check, and `policy.resources`, the levels that block for a resource. The gate still reads a file of format 3, published as [configuration.v3.schema.json](../src/elenchos/schemas/configuration.v3.schema.json), and reads each of its keys as before. When a file of format 3 holds a key of format 4, the gate stops with status 2. Its message names the value of `_schema` to write. The commands of the example are illustrative: they assume producers that write the profile.

```toml
_schema = "elenchos:configuration@4"
suppressions = "specs/suppressions.json"

[policy]
block = ["error"]

[policy.rules]
"lab|example/undeclared-term" = []

[policy.resources]
"path:modules/legacy/" = []

[renames.rules]
"lab|links/broken" = "lab-other|references/broken"

[checks.links]
command = ["python", "scripts/check_links.py", "--format", "sarif", "--output", "{log}"]
scope = "paths"

[checks.terms]
command = ["python", "scripts/check_terms.py", "--format", "sarif", "--output", "{log}"]
exit_codes = [0, 1]
block = ["error", "warning"]

[checks.ruff]
command = ["elenchos-ruff", "--output", "{log}", "--", "--config", "config/tools/ruff.toml", "src", "tests"]

[checks.mypy]
command = ["elenchos-mypy", "--output", "{log}", "--", "--config-file", "config/tools/mypy.ini"]

[checks.modules]
command = ["run-modules", "--output", "{logs}/_run.sarif"]
logs = "build/elenchos/modules"
```

**Python checks.** In each command, the separator `--` precedes the flags and paths for Ruff or mypy. Each command writes one log per run. The log declares the run incomplete if the tool crashes or the offending code is ambiguous.

| Key | Status | Content |
| --- | --- | --- |
| `_schema` | required | `elenchos:configuration@4`, the first key of the file. The gate still reads `elenchos:configuration@3`; format 3 admits no key of format 4. Formats 1 and 2 held a key `root` and resolved the paths of the file against their folder; the gate no longer reads them. A file that still carries the former key `version` stops with status 2, and the message names the value to write |
| `output` | optional | the path where the merged log is written; `build/elenchos/gate.sarif` when absent |
| `suppressions` | optional | the path of the suppressions file, under the root; absent when the consumer tolerates no finding. A declared file must exist |
| `policy.block` | required | the levels that block by default, among `error`, `warning` and `note` |
| `policy.rules` | optional | the levels that block for one rule, keyed by `tool|ruleId` |
| `policy.resources` | optional, format 4 | the levels that block for the results of a resource, keyed by a `path:` resource, such as `"path:modules/legacy/"`. A key that ends with `/` also covers its folder and every resource below it |
| `checks.<name>` | at least one | one check, named by `[a-z][a-z0-9-]*`; the checks run in the order of the file |
| `checks.<name>.command` | required | the argument vector of the command that writes the SARIF logs of the check; it runs without a shell, in the root. The placeholder `{log}` names the log of the check, and `{logs}` names its folder of logs |
| `checks.<name>.log` | optional | the path of the log written by the command; by default `build/elenchos/<name>.sarif`, unless the check declares `logs`. Unique among the checks, and distinct from `output` |
| `checks.<name>.logs` | optional, format 4 | the path of a folder of logs, in place of `log`: the logs are the files `*.sarif` directly inside it. Unique among the checks. The other logs and `output` lie outside the folder or in its subfolders |
| `checks.<name>.exit_codes` | optional | the exit statuses meaning that the command ran to completion; `[0, 1]` when absent |
| `checks.<name>.block` | optional | the levels that block for the results of this check, in place of `policy.block` |
| `checks.<name>.scope` | optional | `paths` when the command accepts paths appended to its argument vector, so that a scoped run checks only those paths; `root`, the default, when it always checks the whole root |
| `renames.rules` | optional | the new `tool|ruleId` of a renamed or moved rule, keyed by its former `tool|ruleId` |
| `renames.resources` | optional | the new resource of a moved or newly identified resource, keyed by its former resource (`path:<path>` or `id:<identifier>`) |

**Paths.** Every relative path of the file resolves against the root, never against the folder of the file, so the file moves between the places of the root without an edit. The configuration file and the suppressions file lie under the root, since the gate names them as resources (`path:`) in its own results. Logs and the output may lie anywhere.

**Logs.** A command must write its log where the gate reads it. Before running a command, the gate replaces the text `{log}`, in each argument, by the absolute path of the log of the check: the declared `log`, or `build/elenchos/<name>.sarif` below the root. The text may form a whole argument, `"{log}"`, or a part of one, `"--output={log}"`. The paths of a scoped run are appended after this replacement, unchanged. A command that holds no placeholder runs as written, so it names its log itself: by repeating the declared `log`, as a configuration written before the placeholder does, or by writing at the default place. A check that declares no `log` and holds no placeholder is therefore accepted: when its command writes no log at the default place, the check fails with `check/missing-log`, and the message names the default place and the placeholder. The defaults obey the rule of unique logs: a check named `gate` without `log` coincides with the default output, and is rejected unless `output` or its `log` is declared.

**Folder of logs.** A check of format 4 may declare `logs`, a folder, in place of `log`. The folder serves a command that writes one log per checked unit, such as one log per module of a repository. The gate handles the folder in four steps:

1. before the command runs, the gate deletes the files `*.sarif` directly inside the folder, and keeps the other files and the subfolders;
2. the gate replaces the text `{logs}`, in each argument, by the absolute path of the folder, so `"{logs}/_run.sarif"` names one log inside it;
3. after the command, the gate reads and validates each file `*.sarif` directly inside the folder, in the order of the names;
4. the runs of each valid log enter the merged log, and each invalid log yields its own result of rule `check/invalid-log`. A folder that holds no log yields `check/missing-log`.

The gate deletes and reads these files. Therefore, the other logs and `output` lie outside the folder or in its subfolders, and each folder belongs to one check. A check that declares `logs` names its folder by `{logs}`, and its command holds no `{log}`. In format 4, `{logs}` appears only in the command of a check that declares `logs`.

**Severity policy.** A result of a producer carries the default level written by its producer, and the gate does not rewrite it ([profile, section 4.2](profile.md#42-level)). The levels that block for a result are taken from the most specific declaration:

1. the entry of `policy.rules` for the tool and the `ruleId` of the result;
2. the longest key of `policy.resources` that matches the resource of the result;
3. the `block` of the check whose log holds the result;
4. `policy.block`.

A key of `policy.resources` matches the resource equal to it. When a key ends with `/`, it also matches its folder written without the final `/`, and every resource below the folder: `"path:modules/legacy/"` matches `path:modules/legacy` and `path:modules/legacy/a.md`, but not `path:modules/legacy-old/a.md`. A key is a `path:` resource, and an `id:` resource matches no key. When a consumer migrates several units to a check, it declares an empty list for each unit still in migration. The findings of these units are reported without blocking, and the findings of every other unit block.

**Renames.** Before matching, the gate rewrites each stored suppression through the two maps of `renames`, as the [profile, section 5.5](profile.md#55-renames) states:

- the map of rules replaces the tool and the `ruleId` together;
- the map of resources replaces the resource;
- the locus, the discriminator and the ordinal stay unchanged.

No value of a map may be a key of the same map. Therefore, a chain of renames is declared by its first and last forms. When two entries take one identity after the rewrite, the gate rejects the suppressions file. A suppression matched after a rename records, in the property `elenchos/renamed-from`, the identity written in the file. The command `elenchos update` then writes the entry under its new identity.

An empty list declares that no level blocks. A key of `policy.rules` holds the tool, since a `ruleId` is scoped to its tool ([profile, section 4.1](profile.md#41-ruleid)). The results of the gate itself belong to no check, so only steps 1 and 4 apply to them. Therefore, a key of `policy.resources` never relaxes a failed check, even when the key covers the configuration file.

## 2. Suppressions file

The suppressions file is a JSON file, published as the JSON Schema [suppressions.v1.schema.json](../src/elenchos/schemas/suppressions.v1.schema.json). The key `_schema`, first in the file, is `elenchos:suppressions@1`; this format holds identities of the profile key `elenchos/v1`. The file cannot be regenerated, since it holds justifications written by a person, so a file that still carries the former key `version` stops with status 2, and the message names the value to write.

```json
{
  "_schema": "elenchos:suppressions@1",
  "suppressions": [
    {
      "identity": "lab|links/broken|path:docs/a.md|link:b.md",
      "justification": "tolerated when the links checker started gating",
      "date": "2026-10-15",
      "author": "Esther Poniatowski"
    }
  ]
}
```

| Key | Status | Content |
| --- | --- | --- |
| `identity` | required | a canonical identity string ([profile, section 5.4](profile.md#54-parsing)); each identity occurs at most once in the file |
| `justification` | required | the reason for which the finding is tolerated; not blank |
| `date` | optional | the ISO 8601 date on which the entry was written, `YYYY-MM-DD` |
| `author` | optional | the author of the entry; not blank |

An entry suppresses the one result whose identity equals its own, compared code point by code point. An identity carrying an ordinal suppresses one occurrence among identical ones, so a baseline counting *c* occurrences becomes *c* entries.

Each matched entry becomes the SARIF suppression `{"kind": "external", "status": "accepted", "justification": …}` of its result ([profile, section 4.7](profile.md#47-suppressions)). The date and the author, when present, go to the properties `elenchos/date` and `elenchos/author` of the suppression.

## 3. Runner

`elenchos check` proceeds in six steps:

1. read and validate the configuration and the suppressions file, and apply the rename maps to the suppressions;
2. for each check, delete its logs, run its command, and read the logs written by the command. A log left by an earlier run is therefore never read;
3. validate each log against the profile ([profile, section 5.6](profile.md#56-rejected-input)). A log that the rejected vectors describe is rejected;
4. merge the runs of the valid logs into one log, one run per producer run with its `tool` object unaltered, incomplete runs included. Build the identity of every result, numbering identical occurrences across every run of one tool;
5. apply the suppressions, then add the run of the gate, of driver `elenchos`, holding one result for each failed or incomplete check and for each stale suppression;
6. write the merged log at `output`, print one summary line per check and every blocking result, and exit.

A check **fails** in three cases, each reported as a result of the gate, located at the declaration of the check (`path:<configuration>#/checks/<name>`):

| Rule | Case |
| --- | --- |
| `check/failed` | the earlier log cannot be deleted, or the command cannot start or exits with a status outside `exit_codes` |
| `check/missing-log` | the command exits with a declared status, but writes no log at `log`, or in the folder `logs` |
| `check/invalid-log` | a log is not JSON, or breaks the profile |

The runs of a failed check do not enter the merged log, since its log is absent, left by a crashed command, or unreadable. In a folder of logs, the gate reads each log on its own. An invalid log yields one result of `check/invalid-log`, whose discriminator is the path of the log. The runs of the valid logs enter the merged log.

**Scoped runs.** Two forms scope a run:

- `elenchos check --changed` scopes it to the files changed since the last commit, and to the untracked files outside the ignore rules of Git;
- `elenchos check PATH...` scopes it to the given files or folders, under the root.

A check of scope `paths` receives the repository-relative paths, appended to its command. When the scope holds no path, the gate skips that check. A check of scope `root` checks the whole root, as in a full run. The gate judges the results of a scoped run as those of a full run; only the staleness of suppressions changes, as section 4 states.

A check is **incomplete** when its log is valid but holds an incomplete run: a partial run, stopped by design, or a failed run, by which a crashed producer reports itself ([profile, section 3](profile.md#3-log-and-run)). The runs of an incomplete check enter the merged log, since their results are genuine findings. The gate also reports the check as a result of rule `check/incomplete`, located at its declaration, whose message names the tool of each incomplete run and the reasons that its notifications state. Without that result, a producer that reports its own crash and exits with a declared status would pass the gate.

**Exit status.**

| Status | Meaning |
| --- | --- |
| 0 | no result blocks |
| 1 | at least one unsuppressed result blocks: a finding of a producer, a failed or incomplete check, or a stale suppression |
| 2 | the gate cannot run: the configuration file is absent, competes with a second one, or is invalid, the suppressions file is invalid, or the merged log cannot be written |

## 4. Stale suppressions

A suppression is **stale** when it matches no result of the merged log. The gate reports each stale entry as a result of rule `suppression/stale`, located at the suppressions file, with the stale identity as discriminator. The result has level `error`, so a stale entry blocks under any policy whose default blocks errors. The consumer may declare `"elenchos|suppression/stale" = []` under `policy.rules`, for instance during a migration; the entry is then reported without blocking.

A stale entry blocks because it is a standing permission: if the finding it named comes back, the entry would tolerate it again without review. Blocking keeps the suppressions file equal to the debts that exist, so that the file only shrinks.

The profile requires every driver to list its rules. Therefore, the runs that judge an unmatched entry are the runs of its tool whose driver lists the `ruleId` of the entry. When no run of the tool lists that rule, every run of the tool judges the entry. For example, when a tool runs in a scoped check and in a check of the whole root, only the scoped check judges the entries of its own rules. Three cases leave the gate unable to tell whether the finding of an entry persists:

- a run judging the entry is incomplete, and may have stopped before reaching the finding;
- the tool of the entry yielded no run while a check failed or was skipped, and that check may have been the check of the tool;
- the runs judging the entry were all scoped, and no scope covers the resource of the entry: a `path:` resource equal to a path of the scope or below one of its folders. An `id:` resource is never covered.

An unmatched entry in either case is **unverified**: the gate counts it in its summary, and does not report it as stale. Every other unmatched entry is stale. The failed or incomplete check already yields a result of the gate, judged by the policy.

The results of the gate are never suppressed: their `suppressions` array is always empty.

## 5. Updating the suppressions file

`elenchos update` runs the checks as `check` does, with the same root, configuration and scope options, and then rewrites the suppressions file:

- every entry is written under its current identity, so an identity renamed by the maps is settled in the file;
- with `--prune`, every stale entry is removed. An unverified entry is kept, since its finding may persist;
- with `--accept TEXT`, every unsuppressed result of a producer receives an entry justified by `TEXT`, dated today, and authored by `--author NAME` when given. `--only NAME`, repeatable, restricts the accepted results to the named checks, so that each check receives its own justification. The results of the gate are never accepted.

The command exits 0 once the file is written, and 2 when an input is invalid, the configuration declares no suppressions file, or a file cannot be written. A legacy count baseline is converted by accepting, once, every finding that it tolerates: when the run holds no finding beyond the baseline, `update --accept` writes one entry per tolerated instance, its ordinal reproducing the count.
