"""Run one producer and publish its findings through the public profile writer."""

import argparse
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Literal

from elenchos_profile import Complete, Finding, Incomplete, ProfileError, Region, Tool
from elenchos_profile import build_log, write_log

from ._source import Source


@dataclass(frozen=True)
class Diagnostic:
    """A finding with one-based coordinates and an exclusive end."""

    rule: str
    file: str
    message: str
    level: Literal["error", "warning", "note"]
    region: Region
    ascii_columns_only: bool = False


class Conversion:
    """Collect valid diagnostics and reasons why a run cannot be considered complete."""

    def __init__(self, tool: Tool, root: Path) -> None:
        """Bind the rule inventory and source paths to this invocation."""
        self.tool = tool
        self.root = root
        self.rules = {rule.rule_id for rule in tool.rules}
        self.sources: dict[Path, Source] = {}
        self.findings: list[Finding] = []
        self.reasons: list[str] = []

    def add(self, diagnostic: Diagnostic) -> None:
        """Preserve a located finding even if its discriminator cannot be established."""
        if diagnostic.rule not in self.rules:
            raise ValueError(f"undeclared rule {diagnostic.rule!r}")
        path = (self.root / diagnostic.file).resolve()
        resource = f"path:{path.relative_to(self.root).as_posix()}"
        region = diagnostic.region
        discriminator = ""
        if diagnostic.rule.startswith("target/"):
            self.findings.append(
                Finding(diagnostic.rule, diagnostic.message, resource, level="error")
            )
            return
        try:
            if path not in self.sources:
                self.sources[path] = Source(path)
            source = self.sources[path]
            if diagnostic.ascii_columns_only:
                region = source.ascii_region(region)
            discriminator = source.discriminator(region)
        except (OSError, ValueError, SyntaxError) as error:
            self.reasons.append(f"{diagnostic.file}:{region.start_line}: {error}")
            region = Region(region.start_line)
        self.findings.append(
            Finding(
                diagnostic.rule,
                diagnostic.message,
                resource,
                region=region,
                level=diagnostic.level,
                discriminator=discriminator,
            )
        )

    def log(self, status: int, stderr: str) -> dict[str, Any]:
        """Report a stopped analysis separately from a complete run with findings."""
        if status not in (0, 1):
            reason = f"{self.tool.name} exited with status {status}"
            if stderr.strip() and not self.findings:
                reason += f": {stderr.strip()}"
            self.reasons.append(reason)
        elif status == 1 and not self.findings:
            self.reasons.append(f"{self.tool.name} exited with status 1 without diagnostics")
        outcome = (
            Incomplete(self.reasons, begun=bool(self.findings)) if self.reasons else Complete()
        )
        return build_log(self.tool, self.findings, outcome)


def execute(arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Capture both streams without a shell or an interactive input channel."""
    return subprocess.run(
        arguments,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def decode_lines(
    stream: str, conversion: Conversion, diagnostic: Callable[[dict[str, Any]], Diagnostic]
) -> None:
    """Keep earlier diagnostics when an invocation ends with a broken record."""
    for number, line in enumerate(stream.split("\n"), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError("expected a diagnostic object")
            finding = diagnostic(record)
            if not isinstance(finding.message, str) or not finding.message.strip():
                raise ValueError("missing diagnostic message")
            if finding.level not in ("error", "warning", "note"):
                raise ValueError(f"unknown level {finding.level!r}")
            line_number = finding.region.start_line
            if not isinstance(line_number, int) or isinstance(line_number, bool) or line_number < 1:
                raise ValueError("invalid line number")
            conversion.add(finding)
        except (KeyError, TypeError, ValueError) as error:
            conversion.reasons.append(f"invalid diagnostic on output line {number}: {error}")


def parse_arguments(name: str, forbidden: Iterable[str]) -> tuple[Path, list[str]]:
    """Reserve the output destination and reject options that replace diagnostics."""
    parser = argparse.ArgumentParser(
        prog=f"elenchos-{name}",
        allow_abbrev=False,
        description=f"Run {name} and write a findings log. Pass analysis options after --.",
    )
    parser.add_argument("--output", required=True, type=Path)
    arguments_list = sys.argv[1:]
    split = arguments_list.index("--") if "--" in arguments_list else len(arguments_list)
    output = parser.parse_args(arguments_list[:split]).output
    forwarded = arguments_list[split + 1 :]
    for argument in forwarded:
        flag = argument.partition("=")[0]
        if flag in forbidden or (flag.startswith(("-o", "-O")) and not flag.startswith("--")):
            parser.error(f"{argument} conflicts with the adapter's diagnostic output")
    return output, forwarded


def command(
    name: str,
    catalog: Callable[[], Tool],
    arguments: Sequence[str],
    decode: Callable[[subprocess.CompletedProcess[str], Conversion], None],
    forbidden: Iterable[str],
) -> int:
    """Run a check with the adapter's output path and the tool's analysis options."""
    output, forwarded = parse_arguments(name, forbidden)
    try:
        conversion = Conversion(catalog(), Path.cwd())
        try:
            result = execute([*arguments, *forwarded])
        except OSError as error:
            conversion.reasons.append(str(error))
            log = conversion.log(0, "")
        else:
            decode(result, conversion)
            log = conversion.log(result.returncode, result.stderr)
        write_log(output, log)
    except (OSError, ImportError, ProfileError, ValueError, KeyError, TypeError) as error:
        print(f"elenchos-{name}: {error}", file=sys.stderr)
        return 2
    return 1 if conversion.findings or conversion.reasons else 0
