#!/usr/bin/env python3
"""Profile version check: a profile's version rises as STANDARD §5.21.2 says.

A new version of a domain profile raises MAJOR when it changes
`trust_weights` in any way or loosens a rule, MINOR when it changes another
member with effect (or `standard` or `ontology`) and loosens nothing, and
PATCH when it changes only informative or `x-` members (STANDARD §5.21.2,
RFC-0013). This check compares each shipped profile under
`schemas/profiles/` with the same file at the latest release, and fails when
its `version` did not rise at least as far as the change requires, or went
down. A profile the release did not have is not compared.

The release is the newest tag `vX.Y.Z` (no pre-release suffix) reachable from
HEAD, so the check needs the repository's tags (CI checks out with
`fetch-depth: 0`). It fails when no such tag can be read, rather than passing
with nothing to compare.

Usage:
- python3 tools/check_profile_versions.py
- python3 tools/check_profile_versions.py --base-ref v2.0.0
- python3 tools/check_profile_versions.py --base-dir old/profiles
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from check_ontology_version import latest_release_tag
from yaml_util import safe_yaml_load

ROOT = Path(__file__).resolve().parents[1]
PROFILES = "schemas/profiles"
SCHEMA_FILE = "profile_schema.yaml"
VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

LEVELS = ("none", "patch", "minor", "major")
INFORMATIVE = frozenset(
    {
        "description",
        "domain_sources",
        "workflows",
        "trust_model_reviewed",
        "trust_model_reviewed_at",
        "compliance",
    }
)
RISK_ORDER = {"none": -1, "low": 0, "medium": 1, "high": 2}
CHECKPOINT_STRENGTH = {"never": 0, "high_risk": 1, "medium_risk": 2, "always": 3}


def _covered_from_above(level: Any) -> int:
    """How many levels a `require_review` or `require_human` value covers
    (it covers its level and those above; `none` and absent cover none)."""
    if level not in RISK_ORDER or level == "none":
        return 0
    return 3 - RISK_ORDER[level]


def _covered_from_below(level: Any) -> int:
    """How many levels an `auto_approve` value covers (its level and those
    below; `none` covers none). Absent is handled by the caller."""
    if level not in RISK_ORDER or level == "none":
        return 0
    return RISK_ORDER[level] + 1


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _set(value: Any) -> set[str]:
    return {str(v) for v in value} if isinstance(value, list) else set()


def loosened(base: dict[str, Any], head: dict[str, Any]) -> list[str]:
    """The rules head loosens relative to base (STANDARD §5.21.2)."""
    found: list[str] = []
    old_risk = _mapping(base.get("risk_thresholds"))
    new_risk = _mapping(head.get("risk_thresholds"))
    if "auto_approve" in old_risk:
        if "auto_approve" not in new_risk:
            found.append("risk_thresholds.auto_approve removed")
        elif _covered_from_below(new_risk["auto_approve"]) > _covered_from_below(
            old_risk["auto_approve"]
        ):
            found.append(
                f"risk_thresholds.auto_approve covers more levels "
                f"({old_risk['auto_approve']!r} -> {new_risk['auto_approve']!r})"
            )
    for member in ("require_review", "require_human"):
        if member not in old_risk:
            continue
        if member not in new_risk:
            found.append(f"risk_thresholds.{member} removed")
        elif _covered_from_above(new_risk[member]) < _covered_from_above(
            old_risk[member]
        ):
            found.append(
                f"risk_thresholds.{member} covers fewer levels "
                f"({old_risk[member]!r} -> {new_risk[member]!r})"
            )
    for cap in sorted(
        _set(old_risk.get("block_autonomous")) - _set(new_risk.get("block_autonomous"))
    ):
        found.append(f"risk_thresholds.block_autonomous: {cap} removed")

    old_cp = _mapping(base.get("checkpoint_policy"))
    new_cp = _mapping(head.get("checkpoint_policy"))
    for key in sorted(old_cp):
        if key not in new_cp:
            found.append(f"checkpoint_policy.{key} removed")
        elif CHECKPOINT_STRENGTH.get(new_cp[key], -1) < CHECKPOINT_STRENGTH.get(
            old_cp[key], -1
        ):
            found.append(
                f"checkpoint_policy.{key} weaker ({old_cp[key]!r} -> {new_cp[key]!r})"
            )

    old_ev = _mapping(base.get("evidence_policy"))
    new_ev = _mapping(head.get("evidence_policy"))
    for cap in sorted(
        _set(old_ev.get("require_grounding")) - _set(new_ev.get("require_grounding"))
    ):
        found.append(f"evidence_policy.require_grounding: {cap} removed")
    if "required_anchor_types" in old_ev:
        if "required_anchor_types" not in new_ev:
            found.append("evidence_policy.required_anchor_types removed")
        else:
            for kind in sorted(
                _set(new_ev["required_anchor_types"])
                - _set(old_ev["required_anchor_types"])
            ):
                found.append(f"evidence_policy.required_anchor_types: {kind} added")
    if "minimum_confidence" in old_ev:
        old_min = old_ev["minimum_confidence"]
        new_min = new_ev.get("minimum_confidence")
        if new_min is None:
            found.append("evidence_policy.minimum_confidence removed")
        elif not isinstance(new_min, int | float) or not isinstance(
            old_min, int | float
        ):
            if new_min != old_min:
                found.append("evidence_policy.minimum_confidence changed")
        elif new_min < old_min:
            found.append(
                f"evidence_policy.minimum_confidence lowered ({old_min} -> {new_min})"
            )

    if "allowed_destinations" in base:
        if "allowed_destinations" not in head:
            found.append("allowed_destinations removed")
        else:
            old_entries = base["allowed_destinations"]
            new_entries = head["allowed_destinations"]
            old_list = old_entries if isinstance(old_entries, list) else []
            for entry in new_entries if isinstance(new_entries, list) else []:
                if entry not in old_list:
                    found.append(f"allowed_destinations: {entry!r} added")
    return found


def required_level(base: dict[str, Any], head: dict[str, Any]) -> tuple[str, list[str]]:
    """The least version rise from base to head, with the reasons."""
    if base == head:
        return "none", []
    reasons: list[str] = []
    if base.get("trust_weights") != head.get("trust_weights"):
        reasons.append("trust_weights changed")
    reasons.extend(loosened(base, head))
    if reasons:
        return "major", reasons
    members = (set(base) | set(head)) - {"version"}
    changed = sorted(m for m in members if base.get(m) != head.get(m))
    effective = [m for m in changed if m not in INFORMATIVE and not m.startswith("x-")]
    if effective:
        return "minor", [f"{m} changed" for m in effective]
    if changed:
        return "patch", [f"{m} changed" for m in changed]
    return "none", []


def parse_version(value: Any, label: str) -> tuple[int, int, int]:
    match = VERSION.match(str(value))
    if match is None:
        raise RuntimeError(f"{label}: version {value!r} is not MAJOR.MINOR.PATCH")
    major, minor, patch = (int(n) for n in match.groups())
    return major, minor, patch


def rise(base: tuple[int, int, int], head: tuple[int, int, int]) -> str:
    """How far head's version rose from base's: none, patch, minor, major,
    or `down` when it went down."""
    if head < base:
        return "down"
    if head[0] > base[0]:
        return "major"
    if head[1] > base[1]:
        return "minor"
    if head[2] > base[2]:
        return "patch"
    return "none"


def check(base: dict[str, Any], head: dict[str, Any], name: str) -> list[str]:
    """Problems with head's version given base; empty when it rose enough."""
    level, reasons = required_level(base, head)
    old = parse_version(base.get("version"), f"{name} (release)")
    new = parse_version(head.get("version"), name)
    got = rise(old, new)
    if got == "down":
        return [f"{name}: version went down, {base['version']} -> {head['version']}"]
    if LEVELS.index(got) < LEVELS.index(level):
        return [
            f"{name}: {level.upper()} change since the release needs a {level} "
            f"version rise, but {base['version']} -> {head['version']} is "
            f"{'no rise' if got == 'none' else 'a ' + got + ' rise'}: "
            + "; ".join(reasons)
        ]
    return []


def load(path: Path) -> dict[str, Any]:
    data = safe_yaml_load(path)
    if not isinstance(data, dict):
        raise RuntimeError(f"{path}: not a profile mapping")
    return data


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=False
    )


def base_profiles_at_ref(ref: str, names: list[str]) -> dict[str, dict[str, Any]]:
    """The profiles the release had, by file name; absent ones are left out."""
    found: dict[str, dict[str, Any]] = {}
    if git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise RuntimeError(f"no commit {ref!r}")
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            shown = git("show", f"{ref}:{PROFILES}/{name}")
            if shown.returncode != 0:
                continue
            path = Path(tmp) / name
            path.write_text(shown.stdout, encoding="utf-8")
            found[name] = load(path)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base-ref", help="Git ref of the release")
    source.add_argument("--base-dir", help="Directory of the released profiles")
    parser.add_argument(
        "--profiles-dir", default=str(ROOT / PROFILES), help="The profiles to check"
    )
    args = parser.parse_args()

    head_dir = Path(args.profiles_dir)
    names = sorted(p.name for p in head_dir.glob("*.yaml") if p.name != SCHEMA_FILE)
    try:
        if args.base_dir:
            label = args.base_dir
            base_dir = Path(args.base_dir)
            bases = {n: load(base_dir / n) for n in names if (base_dir / n).is_file()}
        else:
            label = args.base_ref or latest_release_tag()
            bases = base_profiles_at_ref(label, names)
        problems: list[str] = []
        for name in names:
            if name not in bases:
                print(f"  {name}: new since {label}, not compared")
                continue
            head = load(head_dir / name)
            level, reasons = required_level(bases[name], head)
            print(
                f"  {name}: {bases[name].get('version')} -> {head.get('version')}, "
                f"change needs {level}"
            )
            problems.extend(check(bases[name], head, name))
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"PROFILE VERSION CHECK FAIL: {exc}")
        sys.exit(1)

    if problems:
        for problem in problems:
            print(f"  - {problem}")
        print(
            f"PROFILE VERSION CHECK FAIL: {len(problems)} profile(s) whose version "
            f"does not rise as STANDARD §5.21.2 requires since {label}"
        )
        sys.exit(1)
    print(
        f"PROFILE VERSION CHECK PASS: {len(names)} profile(s) checked against {label}"
    )


if __name__ == "__main__":
    main()
