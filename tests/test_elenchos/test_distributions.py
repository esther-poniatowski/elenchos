"""Tests of the relation between the gate and the profile distribution of one commit."""

import importlib
from pathlib import Path
import tomllib

import pytest

ROOT = Path(__file__).parents[2]


def test_the_gate_requires_the_profile_version_of_its_commit() -> None:
    """The exact requirement of the gate names the version of `packages/profile-python`."""
    gate = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    profile = tomllib.loads(
        (ROOT / "packages" / "profile-python" / "pyproject.toml").read_text(encoding="utf-8")
    )
    project = profile["project"]
    requirement = f"{project["name"]}=={project["version"]}"
    assert requirement in gate["project"]["dependencies"]


def test_the_gate_holds_no_interface_of_the_profile() -> None:
    """The interface of the profile lies in `elenchos_profile` alone."""
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("elenchos.profile")
