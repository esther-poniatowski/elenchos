"""Exercise the standalone Python producers with native diagnostic records."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from elenchos_profile import Rule, Tool, identities, violations

from elenchos.adapters import _command, mypy, ruff


def mypy_record(line: int, column: int = 9, code: str = "assignment") -> str:
    """Return one mypy diagnostic for the source of the test."""
    return json.dumps(
        {
            "file": "sample.py",
            "line": line,
            "column": column,
            "end_line": line,
            "end_column": column + 3,
            "message": "Incompatible types",
            "hint": None,
            "code": code,
            "severity": "error",
        }
    )


def test_identity_follows_the_construct(tmp_path: Path) -> None:
    """Insertion preserves identity and replacement in another declaration changes it."""
    tool = Tool("mypy", "2.4.1", [Rule("assignment", "Assignment", "error")])
    path = tmp_path / "sample.py"

    def identity(source: str, line: int) -> str:
        """Return the identity assigned to the error at the given line."""
        path.write_text(source, encoding="utf-8")
        conversion = _command.Conversion(tool, tmp_path)
        _command.decode_lines(mypy_record(line, 13), conversion, mypy.diagnostic)
        assert not conversion.reasons
        return identities(conversion.log(1, ""))[0]

    source = 'def f():\n    x: int = "a"\n'
    original = identity(source, 2)
    assert identity("\n" + source, 3) == original
    assert identity(source.replace("def f", "def g"), 2) != original
    assert identity(source.replace("x:", "y:"), 2) != original


def test_argument_roles_and_ambiguous_columns(tmp_path: Path) -> None:
    """Two arguments have distinct roles, even when their expressions are identical."""
    tool = Tool("mypy", "2.4.1", [Rule("arg-type", "Argument", "error")])
    path = tmp_path / "sample.py"
    path.write_text('f("a", "a")\n', encoding="utf-8")
    conversion = _command.Conversion(tool, tmp_path)
    for column in (2, 7):
        conversion.add(mypy.diagnostic(json.loads(mypy_record(1, column, "arg-type"))))
    assert not conversion.reasons
    assert conversion.findings[0].discriminator != conversion.findings[1].discriminator
    path.write_text("a = 1; b = 2\n", encoding="utf-8")
    conversion = _command.Conversion(tool, tmp_path)
    conversion.add(mypy.diagnostic(json.loads(mypy_record(1, -1, "arg-type"))))
    assert conversion.reasons


def test_mypy_stderr_and_broken_tail(tmp_path: Path) -> None:
    """A stopped run retains the syntax diagnostic from stderr despite a broken tail."""
    path = tmp_path / "sample.py"
    path.write_text("x =\n", encoding="utf-8")
    tool = Tool("mypy", "2.4.1", [Rule("syntax", "Syntax", "error")])
    conversion = _command.Conversion(tool, tmp_path)
    record = mypy_record(1, 3, "syntax")
    result = subprocess.CompletedProcess(["mypy"], 2, "", record + "\n{")
    mypy.decode(result, conversion)
    log = conversion.log(result.returncode, result.stderr)
    assert not violations(log)
    run = log["runs"][0]
    assert run["results"][0]["ruleId"] == "syntax"
    assert not run["invocations"][0]["executionSuccessful"]
    assert any("invalid diagnostic" in reason for reason in conversion.reasons)


def test_mypy_note_with_unicode_prefix(tmp_path: Path) -> None:
    """A non-ASCII line retains the note without asserting an unverified column."""
    (tmp_path / "sample.py").write_text("α = reveal_type(1)\n", encoding="utf-8")
    record = json.loads(mypy_record(1, 12, "misc"))
    record["severity"] = "note"
    conversion = _command.Conversion(
        Tool("mypy", "2.4.1", [Rule("misc", "Misc", "error")]), tmp_path
    )
    conversion.add(mypy.diagnostic(record))
    result = conversion.log(1, "")["runs"][0]["results"][0]
    assert result["level"] == "note"
    assert result["locations"][0]["physicalLocation"]["region"] == {"startLine": 1}


def test_ruff_catalog_and_absolute_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The driver includes unused and uncoded rules, and the result names a relative path."""
    path = tmp_path / "sample.py"
    path.write_text("import os\n", encoding="utf-8")
    inventory = [
        {"code": "F401", "summary": "Unused", "linter": "Pyflakes"},
        {"code": None, "name": "preview-rule", "summary": "Preview", "linter": "Ruff"},
    ]
    record = {
        "code": "F401",
        "filename": str(path),
        "severity": "error",
        "message": "Unused",
        "location": {"row": 1, "column": 8},
        "end_location": {"row": 1, "column": 10},
    }

    def execute(args: list[str]) -> subprocess.CompletedProcess[str]:
        """Supply metadata and one finding without requiring a Ruff installation."""
        if args[1] == "--version":
            return subprocess.CompletedProcess(args, 0, "ruff 0.17.8", "")
        if args[1] == "rule":
            return subprocess.CompletedProcess(args, 0, json.dumps(inventory), "")
        return subprocess.CompletedProcess(args, 1, json.dumps(record), "")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ruff, "execute", execute)
    monkeypatch.setattr(_command, "execute", execute)
    monkeypatch.setattr(sys, "argv", ["elenchos-ruff", "--output", "log.sarif", "--", "sample.py"])
    assert ruff.main() == 1
    log = json.loads(Path("log.sarif").read_text(encoding="utf-8"))
    assert not violations(log)
    run = log["runs"][0]
    assert {rule["id"] for rule in run["tool"]["driver"]["rules"]} >= {
        "f401",
        "preview-rule",
        "invalid-syntax",
    }
    result = run["results"][0]
    assert result["ruleId"] == "f401"
    location = result["locations"][0]
    assert location["logicalLocations"] == [{"name": "path:sample.py"}]
    assert location["physicalLocation"]["artifactLocation"] == {
        "uri": "sample.py",
        "uriBaseId": "SRCROOT",
    }


@pytest.mark.parametrize("name", ["ruff", "mypy"])
def test_crash_before_output(name: str, tmp_path: Path) -> None:
    """A crashed tool cannot yield a successful empty run."""
    conversion = _command.Conversion(Tool(name, "1", [Rule("x", "Rule", "error")]), tmp_path)
    log = conversion.log(-9, "")
    assert not violations(log)
    run = log["runs"][0]
    assert "results" not in run
    assert not run["invocations"][0]["executionSuccessful"]
