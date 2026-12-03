"""The data the Python package carries in its wheel.

pyproject.toml builds the wheel from the ``grounded_agency`` directory
alone, so the ontology, the schemas, the domain profiles and the workflow
catalogs the package reads at run time are copied into it, under
``grounded_agency/_data/schemas/``, by ``tools/sync_skill_schemas.py``. These
tests check that the copy is the sources, and that a package installed
outside a checkout finds it: they copy the package directory (with its
compiled core) to a temporary directory and run ``scripts/wheel_smoke.py``,
the smoke test CI runs on every built wheel, from another one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

import grounded_agency

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path(grounded_agency.__file__).resolve().parent
BUNDLE = PACKAGE / "_data"


def tracked_or_new(directory: Path) -> list[Path]:
    """The files under ``directory``, without those git ignores (a Finder
    ``.DS_Store``, ``__pycache__``): what the wheel and the sync see."""
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    ignored = subprocess.run(
        ["git", "check-ignore", "--stdin"],
        input="\n".join(str(p) for p in files),
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    return [p for p in files if str(p) not in set(ignored)]


def test_the_bundled_copy_is_the_sources() -> None:
    """Every .yaml and .json file under schemas/ is in the package at the
    same path, byte for byte, and the package carries nothing else there."""
    sources = {
        p.relative_to(ROOT): p.read_bytes()
        for p in tracked_or_new(ROOT / "schemas")
        if p.suffix in (".yaml", ".json")
    }
    copies = {p.relative_to(BUNDLE): p.read_bytes() for p in tracked_or_new(BUNDLE)}
    assert Path("schemas/capability_ontology.yaml") in sources
    assert sorted(copies) == sorted(sources)
    differ = [str(p) for p in sources if copies[p] != sources[p]]
    assert not differ, f"run python tools/sync_skill_schemas.py: {differ}"


def test_a_file_git_ignores_is_not_part_of_the_copy() -> None:
    """A Finder .DS_Store beside the copies is neither a copy nor drift."""
    stray = BUNDLE / "schemas" / ".DS_Store"
    assert not stray.exists()
    stray.write_bytes(b"\0")
    try:
        assert stray not in tracked_or_new(BUNDLE)
        assert BUNDLE / "schemas" / "capability_ontology.yaml" in tracked_or_new(BUNDLE)
    finally:
        stray.unlink()


def test_the_default_ontology_is_the_one_in_the_package() -> None:
    from grounded_agency import get_default_ontology_path, get_default_schema_root

    ontology = Path(get_default_ontology_path())
    assert ontology == BUNDLE / "schemas" / "capability_ontology.yaml"
    assert Path(get_default_schema_root()) == BUNDLE


def test_a_package_outside_a_checkout_finds_its_data(tmp_path: Path) -> None:
    """The package directory alone, as a wheel installs it, imported from
    outside the checkout and run from another directory: the default
    ontology, the bundled catalog and profiles, and a workflow run."""
    site = tmp_path / "site"
    shutil.copytree(
        PACKAGE,
        site / "grounded_agency",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(ROOT / "scripts" / "wheel_smoke.py", work)
    # -S: no site directory, so neither the editable install's path entry
    # (the checkout) nor anything else is importable but the copy and the
    # package's one dependency.
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME", "PYTHONSAFEPATH")
    }
    env["PYTHONPATH"] = os.pathsep.join(
        [str(site), str(Path(yaml.__file__).resolve().parent.parent)]
    )
    result = subprocess.run(
        [sys.executable, "-S", "-P", "wheel_smoke.py"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"from {(site / 'grounded_agency').resolve()}\n" in result.stdout
    assert result.stdout.rstrip().endswith("OK")
