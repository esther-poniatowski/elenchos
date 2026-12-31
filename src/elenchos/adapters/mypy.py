"""Run mypy as a producer of the Elenchos findings profile."""

from importlib import import_module
import subprocess
import sys
from typing import Any

from elenchos_profile import Region, Rule, Tool

from ._command import Conversion, Diagnostic, command, decode_lines


def catalog() -> Tool:
    """Read the built-in codes from the interpreter that will run mypy."""
    codes = import_module("mypy.errorcodes").mypy_error_codes
    version = import_module("mypy.version").__version__
    rules = [Rule(code, item.description, "error") for code, item in codes.items()]
    rules.append(Rule("uncoded", "Diagnostic without a mypy error code", "error"))
    return Tool("mypy", version, rules)


def diagnostic(record: dict[str, Any]) -> Diagnostic:
    """Translate zero-based columns and preserve notes and their attached hints."""
    line = record["line"]
    column, end_column = record["column"], record["end_column"]
    region = Region(line)
    if column is not None and end_column is not None and column >= 0 and end_column >= 0:
        region = Region(line, column + 1, record["end_line"], end_column + 1)
    message = record["message"]
    if record["hint"]:
        message += "\n" + record["hint"]
    return Diagnostic(
        record["code"] or "uncoded",
        record["file"],
        message,
        record["severity"],
        region,
        ascii_columns_only=True,
    )


def decode(result: subprocess.CompletedProcess[str], conversion: Conversion) -> None:
    """Mypy sends serious diagnostics, including syntax errors, to stderr."""
    decode_lines(result.stdout, conversion, diagnostic)
    if result.stderr.strip().startswith("{"):
        decode_lines(result.stderr, conversion, diagnostic)


def main() -> int:
    """Run mypy in the current interpreter, with JSON diagnostics on both streams."""
    return command(
        "mypy",
        catalog,
        [sys.executable, "-m", "mypy", "-O", "json", "--no-error-summary", "--no-pretty"],
        decode,
        {
            "-O",
            "--output",
            "--pretty",
            "--error-summary",
            "--install-types",
            "--non-interactive",
            "-c",
            "--command",
            "-h",
            "--help",
            "-V",
            "--version",
        },
    )


if __name__ == "__main__":
    raise SystemExit(main())
