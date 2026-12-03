"""Smoke test of an installed grounded-agency package, run outside a checkout.

    python wheel_smoke.py

Run it with the interpreter of an environment that has the package
installed (a wheel or the sdist, not an editable install), from a directory
that is not a checkout of this repository: `.github/scripts/test_wheel.sh`
copies it to a temporary directory first. It imports nothing from the
repository, and checks that the package finds the data it carries:

1. ``grounded_agency`` and its compiled core ``grounded_agency._core`` import;
2. ``GroundedAgentAdapter`` with the default configuration loads the
   capability ontology bundled in the package, not a file of the working
   directory;
3. the bundled reference workflow catalog validates with no error, and the
   bundled domain profiles load;
4. a workflow runs to completion through ``WorkflowRunner`` with a host that
   answers every action.

Exits non-zero, with the reason, on the first check that fails.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

import grounded_agency
from grounded_agency import GroundedAgentAdapter, GroundedAgentConfig, _core

# A catalog of one workflow that reads, checkpoints, checks and mutates: a
# run passes a checkpoint, an approval and a mutation.
CATALOG = """\
# Standard version: 1.1.0
change_config:
  goal: Change a setting after checking policy.
  risk: high
  inputs:
    setting: {type: string, required: true}
  steps:
  - capability: retrieve
    purpose: Read the current configuration.
    store_as: current
    input_bindings:
      target: ${setting}
  - capability: checkpoint
    purpose: Save a restore point.
    store_as: cp
    input_bindings:
      scope: config
  - capability: constrain
    purpose: Check the change against policy.
    store_as: policy
    input_bindings:
      target: ${setting}
      constraints: [policy]
  - capability: mutate
    purpose: Apply the change.
    store_as: applied
    input_bindings:
      target: ${setting}
      operation: {set: true}
"""

OUTPUTS: dict[str, dict[str, Any]] = {
    "retrieve": {"data": {"value": 1}, "confidence": 1.0},
    "checkpoint": {"checkpoint_id": "cp-1"},
    "constrain": {"compliant": True},
    "mutate": {"success": True},
}


def fail(message: str) -> None:
    print(f"FAIL: {message}", file=sys.stderr)
    sys.exit(1)


def inside(path: str | Path, directory: Path) -> bool:
    return Path(path).resolve().is_relative_to(directory)


def main() -> None:
    package = Path(grounded_agency.__file__).resolve().parent
    print(f"grounded_agency {grounded_agency.__version__} from {package}")
    print(f"grounded_agency._core from {_core.__file__}")
    print(f"Python {sys.version}")
    if not inside(_core.__file__, package):
        fail(f"the compiled core {_core.__file__} is not in the package")

    adapter = GroundedAgentAdapter(GroundedAgentConfig())
    ontology = adapter.config.ontology_path
    if not inside(ontology, package):
        fail(f"the default ontology {ontology} is not the one in the package")
    capabilities = adapter.registry.ontology.get("nodes", [])
    print(f"ontology {ontology}: {len(capabilities)} capabilities")

    from grounded_agency import get_default_schema_root
    from grounded_agency.profiles import AppliedProfiles
    from grounded_agency.workflows import Host, WorkflowEngine, WorkflowRunner

    root = Path(get_default_schema_root())
    if not inside(root, package):
        fail(f"the default schema root {root} is not in the package")

    engine = WorkflowEngine(ontology)
    count = engine.load_catalog(root / "schemas" / "workflow_catalog.yaml")
    errors = [d for d in engine.validate_report() if d.severity.value == "error"]
    if errors:
        fail(f"the bundled workflow catalog has errors: {errors}")
    print(f"bundled workflow catalog: {count} workflows, no errors")

    profiles = sorted((root / "schemas" / "profiles").glob("*.yaml"))
    profiles = [p for p in profiles if p.name != "profile_schema.yaml"]
    if not profiles:
        fail(f"no domain profile under {root / 'schemas' / 'profiles'}")
    for profile in profiles:
        AppliedProfiles([profile])
    print(f"bundled domain profiles load: {[p.stem for p in profiles]}")

    class AnsweringHost(Host):
        """Answers every capability and approves every request."""

        def __init__(self) -> None:
            super().__init__()
            self.now = 1_000
            self.calls: list[str] = []

        def now_ms(self) -> int:
            return self.now

        def sleep_until(self, until_ms: int) -> None:
            self.now = max(self.now, until_ms)

        def invoke_capability(self, action: dict[str, Any]) -> dict[str, Any]:
            self.calls.append(action["capability"])
            self.now += 10
            value = {**OUTPUTS[action["capability"]], "evidence_anchors": []}
            return {"kind": "Output", "value": value}

        def request_approval(self, action: dict[str, Any]) -> dict[str, Any]:
            return {
                "kind": "Decision",
                "decision_id": f"d{action['id']}",
                "decision": "approved",
                "approvers": ["smoke-test"],
                "digest": action["digest"],
            }

    with tempfile.TemporaryDirectory() as work:
        catalog = Path(work) / "catalog.yaml"
        catalog.write_text(CATALOG, encoding="utf-8")
        engine = WorkflowEngine(ontology)
        engine.load_catalog(catalog)
        host = AnsweringHost()
        result = WorkflowRunner(engine).run("change_config", {"setting": "x"}, host)
    if not result.ok:
        fail(f"the workflow did not complete: {result.code} {result.message}")
    if host.calls != ["retrieve", "checkpoint", "constrain", "mutate"]:
        fail(f"the workflow ran {host.calls}")
    print(f"workflow change_config ran: {host.calls}")
    print("OK")


if __name__ == "__main__":
    main()
