"""Run Ruff as a producer of the Elenchos findings profile."""

import json
import os
import subprocess
from typing import Any

from elenchos_profile import Region, Rule, Tool

from ._command import Conversion, Diagnostic, command, decode_lines, execute


def catalog() -> Tool:
    """Read all rules, including preview rules that have a name but no code."""
    version = execute(["ruff", "--version"])
    inventory = execute(["ruff", "rule", "--all", "--output-format", "json"])
    if version.returncode or inventory.returncode:
        raise ValueError(version.stderr or inventory.stderr or "cannot read Ruff metadata")
    prefix, _, release = version.stdout.strip().partition(" ")
    records = json.loads(inventory.stdout)
    if prefix != "ruff" or not release or not isinstance(records, list) or not records:
        raise ValueError("invalid Ruff version or rule inventory")
    rules = [
        Rule(
            (item["code"] or item["name"]).lower(),
            item["summary"],
            "error",
            {"ruff/linter": item["linter"]},
        )
        for item in records
    ]
    # Ruff emits parser and file access diagnostics outside the ordinary lint rules.
    rules.append(Rule("invalid-syntax", "Invalid Python syntax", "error"))
    rules.append(Rule("target/io-error", "Ruff could not read the target", "error"))
    return Tool("ruff", release, rules)


def diagnostic(record: dict[str, Any]) -> Diagnostic:
    """Convert Ruff's one-based Unicode region and native rule identifier."""
    rule = (record["code"] or record["name"]).lower()
    if rule == "e902":
        rule = "target/io-error"
    if record.get("cell") is not None:
        raise ValueError("notebook cells require a Python source file")
    start, end = record["location"], record["end_location"]
    region = Region(start["row"], start["column"], end["row"], end["column"])
    return Diagnostic(rule, record["filename"], record["message"], record["severity"], region)


def decode(result: subprocess.CompletedProcess[str], conversion: Conversion) -> None:
    """Read JSON lines from stdout, leaving Ruff's warnings on stderr."""
    decode_lines(result.stdout, conversion, diagnostic)


def main() -> int:
    """Run a read-only Ruff check with a fresh log at the requested path."""
    if os.environ.get("RUFF_OUTPUT_FILE"):
        raise SystemExit("elenchos-ruff: unset RUFF_OUTPUT_FILE to capture diagnostics")
    return command(
        "ruff",
        catalog,
        [
            "ruff",
            "check",
            "--output-format",
            "json-lines",
            "--no-fix",
            "--no-fix-only",
            "--no-show-fixes",
        ],
        decode,
        {
            "--fix",
            "--fix-only",
            "--diff",
            "--watch",
            "-w",
            "--statistics",
            "--add-noqa",
            "--add-ignore",
            "--show-files",
            "--show-settings",
            "--output-format",
            "--output-file",
            "-o",
            "--silent",
            "-s",
            "--exit-zero",
            "-e",
            "-h",
            "--help",
            "--version",
            "-V",
            "-",
        },
    )


if __name__ == "__main__":
    raise SystemExit(main())
