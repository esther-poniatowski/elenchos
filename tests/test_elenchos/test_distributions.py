"""Tests of the relation between the gate and the profile distribution of one commit."""

from pathlib import Path
import tomllib

import elenchos_profile

import elenchos.profile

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


def test_the_former_module_re_exports_the_whole_interface() -> None:
    """`elenchos.profile` holds every public name of `elenchos_profile`, as the same object."""
    assert elenchos.profile.__all__ == elenchos_profile.__all__
    for name in elenchos_profile.__all__:
        assert getattr(elenchos.profile, name) is getattr(elenchos_profile, name)
