"""Tests of the canonical vectors against the rules of section 7 of the findings profile."""

import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import unquote

import pytest

from elenchos_profile import violations

VECTORS = Path(__file__).parents[3] / "specs" / "vectors"

SARIF_SCHEMA = (
    "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
)

CANONICAL_URI = re.compile(r"(?:[A-Za-z0-9\-._~/!$&'()*+,;=@]|%[0-9A-F]{2})*")
"""A URI of a file in the canonical form: unreserved characters, `/`, `@` and the sub-delimiters,
every other octet percent-encoded with uppercase digits."""


def load(name: str) -> list[dict[str, Any]]:
    """Read one file of vectors of the profile."""
    vectors: list[dict[str, Any]] = json.loads((VECTORS / name).read_text(encoding="utf-8"))
    return vectors


CANONICAL = load("canonical.json")
URIS = load("uris.json")


def uris_of(log: dict[str, Any]) -> list[str]:
    """Return the URI of every artifact location of the results of a log."""
    return [
        location["physicalLocation"]["artifactLocation"]["uri"]
        for run in log["runs"]
        for result in run.get("results") or []
        for location in result["locations"]
        if "physicalLocation" in location
    ]


@pytest.mark.parametrize("vector", CANONICAL, ids=[v["case"] for v in CANONICAL])
def test_a_canonical_log_conforms(vector: dict[str, Any]) -> None:
    """A log in the canonical form satisfies sections 3 and 4."""
    assert not violations(vector["log"])


@pytest.mark.parametrize("vector", CANONICAL, ids=[v["case"] for v in CANONICAL])
def test_the_text_is_the_canonical_serialization(vector: dict[str, Any]) -> None:
    """The text is the log indented by two spaces, with non-ASCII as itself, and one newline."""
    text = vector["text"]
    assert text == json.dumps(vector["log"], indent=2, ensure_ascii=False) + "\n"
    assert json.loads(text) == vector["log"]
    assert not text.startswith("\ufeff")
    assert text.endswith("}\n")


@pytest.mark.parametrize("vector", CANONICAL, ids=[v["case"] for v in CANONICAL])
def test_every_run_holds_one_invocation(vector: dict[str, Any]) -> None:
    """Each run holds one invocation, with one error notification per reason when incomplete."""
    log = vector["log"]
    assert log["$schema"] == SARIF_SCHEMA
    for run in log["runs"]:
        assert run["tool"]["driver"]["isComprehensive"] is True
        (invocation,) = run["invocations"]
        notifications = invocation.get("toolExecutionNotifications", [])
        if invocation["executionSuccessful"]:
            assert not notifications
        else:
            assert notifications
            assert all(notification["level"] == "error" for notification in notifications)


@pytest.mark.parametrize("vector", CANONICAL, ids=[v["case"] for v in CANONICAL])
def test_the_uris_of_a_canonical_log_are_canonical(vector: dict[str, Any]) -> None:
    """Every URI of a canonical log takes the canonical form of a file URI."""
    for uri in uris_of(vector["log"]):
        assert CANONICAL_URI.fullmatch(uri), uri


@pytest.mark.parametrize("vector", URIS, ids=[v["case"] for v in URIS])
def test_a_uri_vector_encodes_its_path(vector: dict[str, Any]) -> None:
    """The URI takes the canonical form, and decodes to its path."""
    assert CANONICAL_URI.fullmatch(vector["uri"])
    assert unquote(vector["uri"]) == vector["path"]
