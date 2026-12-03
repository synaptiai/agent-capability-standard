# Quickstart Guide

Get up and running with the Agent Capability Standard in 10 minutes.

---

## What You'll Gain

After completing this quickstart, you'll be able to:

- **Validate workflows before runtime** — Catch type mismatches, missing prerequisites, and invalid bindings before they cause production failures
- **Understand conformance levels** — Know what safety guarantees your workflows provide
- **Use the toolchain** — Run the validator on your own workflows
- **Read workflow definitions** — Understand how capabilities compose into reliable pipelines

### Why Validation Matters

Without validation, workflow errors surface at runtime—often in production, often at 2 AM.

The validator catches issues that would otherwise fail silently:
- **Missing capability prerequisites** — `mutate` without a `checkpoint` before it means no rollback
- **Type mismatches** — Passing an array where an object is expected
- **Invalid bindings** — Referencing outputs that don't exist
- **Ungrounded claims** — Data flowing without provenance

Fixing these statically saves hours of runtime debugging and prevents data corruption from half-executed workflows.

```mermaid
---
title: The six steps
---
flowchart TB
  accDescr: The quickstart goes from setup through validating the reference workflows and running the conformance tests to exploring a workflow, the capability ontology and a domain.
  s1["Step 1: Clone and Setup"] --> s2["Step 2: Validate the Reference Workflows"]
  s2 --> s3["Step 3: Run Conformance Tests"]
  s3 --> s4["Step 4: Explore a Workflow"]
  s4 --> s5["Step 5: Explore the Capability Ontology"]
  s5 --> s6["Step 6: Choose Your Domain"]
```

---

## Prerequisites

- Python 3.14+
- Rust 1.88+ (the validator is a compiled Rust extension, built during install)
- Git

## Step 1: Clone and Setup (2 min)

```bash
# Clone the repository
git clone https://github.com/synaptiai/agent-capability-standard.git
cd agent-capability-standard

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install the package and dev tools (builds the Rust core with maturin)
pip install -e ".[dev]" -c constraints.txt
```

This quickstart works in a clone, because it uses the repository's workflows, profiles and tools. The Python package alone is published to PyPI as `grounded-agency`, with prebuilt wheels for Linux (x86_64, aarch64) and macOS (x86_64, arm64), starting with its first published version, which is not yet published. Until then, it installs from a clone with a Rust toolchain, as above.

```mermaid
---
title: Setup
---
flowchart TB
  accDescr: Clone the repository, create and activate a virtual environment, then install the package and dev tools, which builds the Rust core with maturin.
  clone[Clone the repository] --> venv[Create and activate a virtual environment]
  venv --> pip["pip install: package and dev tools"]
  pip -->|maturin| core[Rust core built]
```

## Step 2: Validate the Reference Workflows (2 min)

The standard includes 12 reference workflows. Let's validate them:

```bash
python tools/validate_workflows.py
```

Expected output:
```
VALIDATION PASS
Suggestions written to: .../tools/validator_suggestions.json
```

Any warnings are printed in a `WARNINGS` block before the verdict. Use `--catalog PATH` to validate a different file and `--strict` to make warnings fail.

The validator checks:
- All capabilities exist in the ontology
- Prerequisites are satisfied (e.g., `mutate` requires `checkpoint`)
- Binding references point to valid step outputs
- Types are compatible between producers and consumers

## Step 3: Run Conformance Tests (2 min)

The conformance suite tests both valid and intentionally invalid fixtures:

```bash
python scripts/run_conformance.py
```

Expected output (one line per fixture, abbreviated here):
```
PASS: pass_reference
PASS: pass_minimal_single_step
PASS: pass_all_36_capabilities
...

Conformance PASSED
```

```mermaid
---
title: How the conformance suite runs
---
flowchart TB
  accDescr: run_conformance.py runs the valid and the intentionally invalid fixtures, and EXPECTATIONS.json records whether each should pass and which error and warning codes it must produce.
  fx["tests/fixtures/: valid and invalid fixtures"] --> run[run_conformance.py]
  ex["EXPECTATIONS.json: should it pass, which codes"] --> run
  run --> out["One PASS line per fixture, then Conformance PASSED"]
```

The fixtures live in `tests/fixtures/` (40+ of them); `tests/fixtures/EXPECTATIONS.json` records whether each should pass and which error and warning codes it must produce. Each verifies a specific validation behavior, for example:

| Test | Purpose |
|------|---------|
| `pass_reference` | Valid workflows should pass |
| `fail_unknown_capability` | Unknown capabilities should fail (V101) |
| `fail_bad_binding_path` | A path missing from the producer's schema should fail (B201) |
| `fail_missing_store_ref` | A reference to an unknown store should fail (B202) |
| `fail_type_mismatch_binding` | Type mismatches should fail (B203) |
| `fail_conflicts_parallel` | Conflicting capabilities in one parallel group should fail (F504) |
| `pass_soft_requires_warn` | A missing soft prerequisite passes with warning W601 |

## Step 4: Explore a Workflow (2 min)

Open `schemas/workflow_catalog.yaml` and examine the `debug_code_change` workflow:

```yaml
debug_code_change:
  goal: Safely diagnose and fix a bug/regression in a codebase.
  risk: medium
  steps:
  - capability: observe
    purpose: Observe failing behavior, logs, and relevant code paths.
    store_as: observe_out
    input_bindings:
      target: "${bug.component}"
  - capability: search
    purpose: Find related code, configs, and error patterns.
    store_as: search_out
    input_bindings:
      query: "${bug.symptom}"
  - capability: attribute
    purpose: Build dependency graph and identify causal relationships.
    store_as: attribute_out
    input_bindings:
      effect: "${bug.symptom}"
  - capability: constrain
    purpose: Define invariants/spec expectations for the component.
    store_as: constrain_out
    input_bindings:
      target: "${bug.component}"
      constraints: ["existing_tests_pass", "public_interfaces_unchanged"]
  - capability: critique
    purpose: List likely failure modes + edge cases.
    store_as: critique_out
    input_bindings:
      target: "${attribute_out.causes: array<object>}"
  - capability: plan
    purpose: Produce minimal fix plan with checkpoints.
    store_as: plan_out
    input_bindings:
      goal: "Fix ${bug.symptom} in ${bug.component}"
      constraints: "${user_input.constraints}"
  - capability: checkpoint           # <-- Safety: checkpoint before mutation
    purpose: Create checkpoint before mutation.
    store_as: checkpoint_out
    input_bindings:
      scope: "${bug.component}"
  - capability: execute              # <-- Runs after the checkpoint
    purpose: Apply fix, run tests, and produce diff summary.
    requires_checkpoint: true
    store_as: execute_out
    input_bindings:
      code: "${bug.fix_command}"
  - capability: verify
    purpose: Run targeted verification and return PASS/FAIL.
    store_as: verify_out
    input_bindings:
      target:
        component: "${bug.component}"
        execution: "${execute_out}"
      conditions: ["tests_pass", "symptom_resolved", "public_interfaces_unchanged"]
  - capability: rollback
    purpose: If verify FAIL, revert safely.
    store_as: rollback_out
    input_bindings:
      checkpoint_id: "${checkpoint_out.checkpoint_id}"
    gates:
    - when: ${verify_out} == null || ${verify_out.passed} == true   # <-- Roll back only on failure
      action: skip
  - capability: audit
    purpose: Record what changed and why, and whether it was rolled back.
    store_as: audit_out
    input_bindings:
      event:
        type: "debug_code_change"
        component: "${bug.component}"
        plan: "${plan_out.steps: array<object>}"
        verified: "${verify_out.passed}"
        rolled_back: "${rollback_out.restored}"
  inputs:
    bug:                             # <-- The workflow's input: what to fix
      type: object
      required: true
      properties:
        component:
          type: string
        symptom:
          type: string
        fix_command:
          type: string
    user_input:
      type: object
      properties:
        domain:
          type: string
        constraints:
          type: object
```

Key observations:
- **Capabilities are atomic**: Each step does one thing
- **Safety by construction**: a `checkpoint` runs before `execute`; the validator requires one before `mutate`, `send` and `rollback`
- **Outputs are named**: `store_as` enables later steps to reference outputs
- **Inputs are bound**: `input_bindings` feed each step the inputs its capability requires, from the workflow's `bug` input or an earlier step's output (`${attribute_out.causes}`)

```mermaid
---
title: The steps of debug_code_change
---
flowchart TB
  accDescr: debug_code_change runs observe, search, attribute, constrain, critique, plan, checkpoint, execute, verify, rollback and audit in order; the checkpoint runs before execute, and rollback is skipped when verify passed.
  observe --> search --> attribute --> constrain --> critique --> plan --> checkpoint
  checkpoint -->|checkpoint first| execute
  execute --> verify --> rollback --> audit
  rollback -.->|"gate: skip when verify passed"| skip[Skipped]
```

## Step 5: Explore the Capability Ontology (2 min)

Open `schemas/capability_ontology.yaml` and find the `mutate` capability:

```json
{
  "id": "mutate",
  "layer": "EXECUTE",
  "description": "Change persistent state",
  "risk": "high",
  "mutation": true,
  "requires_checkpoint": true,
  "requires_approval": true,
  "input_schema": {
    "type": "object",
    "required": ["target", "operation"],
    "properties": {
      "target": {"type": "string", "description": "What to modify"},
      "operation": {"type": "object", "description": "Modification to apply"},
      "checkpoint_id": {"type": "string", "description": "Recovery checkpoint"}
    }
  },
  "output_schema": {
    "type": "object",
    "required": ["success", "evidence_anchors"],
    "properties": {
      "success": {"type": "boolean"},
      "previous_state": {"type": "any", "description": "State before mutation"},
      "new_state": {"type": "any", "description": "State after mutation"},
      "evidence_anchors": {"type": "array"}
    }
  }
}
```

Key observations:
- **Layer classification**: EXECUTE layer (causes state changes)
- **Safety flags**: `mutation: true`, `requires_checkpoint: true`
- **I/O schemas**: Typed contracts for inputs and outputs
- **Evidence anchors**: Required in output for grounded agency

```mermaid
---
title: The contract of mutate
---
flowchart LR
  accDescr: mutate takes a target, an operation and an optional checkpoint_id, and returns success and evidence anchors, with the previous and new state.
  req["Required: target, operation"] --> m[mutate]
  opt["Optional: checkpoint_id"] --> m
  m --> out["Required: success, evidence_anchors"]
  m --> st["Also: previous_state, new_state"]
```

## Step 6: Choose Your Domain (2 min)

The framework includes domain-specific templates to accelerate adoption. Choose the domain closest to your use case:

A profile takes effect where it is applied (Standard 1.2.0 §5.21): your host gives it to the reference executor (`WorkflowRunner(engine, profiles=[...])`), your safety layer to the calls it covers (`GroundedAgentConfig(profiles=[...])`), or you validate a catalog under it (`tools/validate_workflows.py --profile`); a workflow does not select one. Its thresholds and checkpoint policy raise the flags of steps and calls, and its `trust_weights` replace weights where your host computes trust scores (`grounded_agency.trust`). The key characteristics below are what each profile sets. Its grounding policy (`require_grounding`) and `minimum_confidence` fail an output that is not grounded (F505) or not confident enough (F504). Its `allowed_destinations` is a destination policy a `send` must meet (F504 before approval); no shipped profile sets one. See [Status of Domain Profiles](domains/README.md#status-of-domain-profiles).

### Manufacturing
For production monitoring, quality control, predictive maintenance, and supply chain.

```bash
# View the manufacturing profile
cat schemas/profiles/manufacturing.yaml

# Explore manufacturing workflows
cat schemas/workflows/manufacturing_workflows.yaml
```

**Key characteristics:**
- High trust for sensors (0.92-0.95)
- Checkpoints before all actuator commands
- Human required for all mutations

**Documentation:** [docs/domains/manufacturing/](domains/manufacturing/README.md)

### Personal Assistant
For scheduling, research, task delegation, and communication drafting.

```bash
cat schemas/profiles/personal_assistant.yaml
cat schemas/workflows/personal_assistant_workflows.yaml
```

**Key characteristics:**
- Highest trust for user input (0.98)
- Never auto-send communications
- Learned preferences inform but don't override

**Documentation:** [docs/domains/personal-assistant/](domains/personal-assistant/README.md)

### Data Analysis
For pipeline validation, anomaly investigation, reporting, and ML monitoring.

```bash
cat schemas/profiles/data_analysis.yaml
cat schemas/workflows/data_analysis_workflows.yaml
```

**Key characteristics:**
- High trust for certified data (0.95)
- Required data lineage grounding
- Statistical uncertainty in measurements

**Documentation:** [docs/domains/data-analysis/](domains/data-analysis/README.md)

### Healthcare (Clinical Decision Support)
For patient monitoring, alert triage, care plan review, and handoffs.

```bash
cat schemas/profiles/healthcare.yaml
cat schemas/workflows/healthcare_workflows.yaml
```

**Key characteristics:**
- NO autonomous clinical actions
- 7-year audit retention
- All outputs include clinical disclaimers

**Documentation:** [docs/domains/healthcare/](domains/healthcare/README.md)

### Domain Selection Guide

| If you're building... | Start with... |
|-----------------------|---------------|
| Factory automation agents | Manufacturing |
| Personal productivity tools | Personal Assistant |
| Data pipelines/ML systems | Data Analysis |
| Clinical decision support | Healthcare |
| Something else | Pick the closest, then customize |

Each domain provides:
- **Profile** — Pre-calibrated trust weights, risk thresholds, checkpoint and evidence policies, applied by a host or safety layer
- **Workflows** — Ready-to-use workflow patterns
- **Documentation** — Customization and integration guidance

## What's Next?

| Goal | Document |
|------|----------|
| Explore domain templates | [docs/domains/](domains/README.md) |
| Build your own workflow | [TUTORIAL.md](TUTORIAL.md) |
| Understand key terms | [GLOSSARY.md](GLOSSARY.md) |
| Work with images, audio, video | [MODALITY_HANDLING.md](guides/MODALITY_HANDLING.md) |
| Read the full spec | [STANDARD-v1.2.0.md](../spec/STANDARD-v1.2.0.md) |
| Understand conformance levels | [CONFORMANCE.md](../spec/CONFORMANCE.md) |

## Common Issues

### "ModuleNotFoundError: No module named 'grounded_agency._core'" (or 'yaml')

The compiled Rust extension is missing or stale. Rebuild it from the repository root (requires Rust 1.88+):
```bash
pip install -e ".[dev]" -c constraints.txt
```

### "FileNotFoundError: schemas/..."

Make sure you're running from the repository root:
```bash
cd agent-capability-standard
python tools/validate_workflows.py
```

### Validator reports errors

Read the error message carefully. Common issues:
- Unknown capability: Check spelling against `schemas/capability_ontology.yaml`
- Missing prerequisite: Add the required step before the one that needs it
- Invalid binding: Ensure the referenced `store_as` exists in a prior step

---

**Time to complete:** ~10 minutes
