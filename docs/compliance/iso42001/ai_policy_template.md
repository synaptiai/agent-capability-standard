# AI Policy Template — ISO/IEC 42001 Clause 5 (Leadership)

**Standard:** ISO/IEC 42001:2023 — Artificial Intelligence Management System (AIMS)
**Clause:** 5 — Leadership
**Framework:** Grounded Agency (Agent Capability Standard 1.2.0, plugin 3.0.0)
**Status:** Template — Adapt to organizational context before use

---

## 1. Purpose

This AI policy establishes the organization's commitment to the responsible development, deployment, and management of AI systems built on the Grounded Agency framework. It fulfills ISO/IEC 42001 Clause 5.2 requirements for an AI policy that is appropriate to the organization's purpose and provides a framework for setting AI objectives.

## 2. Scope

This policy applies to all AI systems that:

- Use the Grounded Agency capability ontology (36 atomic capabilities across 9 cognitive layers)
- Execute workflows composed from the capability catalog
- Interact with external systems, data sources, or end users
- Operate under domain-specific profiles (healthcare, manufacturing, data analysis, etc.)

## 3. AI Principles

The organization commits to the following principles, which are structurally enforced by the Grounded Agency framework:

### 3.1 Grounded Decision-Making

All AI agent actions shall be backed by evidence anchors. No capability output may omit `evidence_anchors` or `confidence` fields. This is enforced at the schema level — ungrounded claims cannot pass output validation.

**Framework enforcement:** Output schemas in `schemas/capability_ontology.yaml` require `evidence_anchors` (array) and `confidence` (0.0–1.0) on every capability output.

### 3.2 Auditability and Transparency

All AI operations shall maintain complete audit trails. Every tool call that runs is logged with a timestamp. Every claim carries a `ProvenanceRecord` linking it to the agent, capability, and evidence that produced it.

**Framework enforcement:**
- `PostToolUse` and `PostToolUseFailure` hooks log every tool call that runs to `.claude/audit.log`, with a SHA-256 digest in place of the tool input, and each call the plugin's pre-tool-use hook refused as a `rejected` record with its code; a call another hook or a permission rule refused is not logged
- `EvidenceStore` captures tool executions as `EvidenceAnchor` objects
- `ProvenanceRecord` schema links claims to agents, capabilities, and evidence

```mermaid
---
title: What a ProvenanceRecord links
---
flowchart LR
  accDescr: Every claim carries a ProvenanceRecord that links it to the agent, the capability and the evidence that produced it.
  claim[Claim] --> pr[ProvenanceRecord]
  pr --> ag[Agent]
  pr --> cap[Capability]
  pr --> ev[Evidence]
```

### 3.3 Safety Through Structure

High-risk operations shall require checkpoints and approval before execution. This is not a policy recommendation but a structural gate — mutations physically cannot proceed without a preceding checkpoint.

**Framework enforcement:**
- `PreToolUse` hook blocks `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, and `Bash` without checkpoint marker
- High-risk capabilities (`mutate`, `send`) have `requires_checkpoint: true` and `requires_approval: true`
- `execute` capability has `requires_approval: true`
- `rollback` needs a `checkpoint` before it, which the workflow validator checks
- The other medium-risk capabilities (`delegate`, `invoke`, `synchronize`) carry no checkpoint or approval flag. A workflow step can raise `requires_approval` on them, and a domain profile may list them under `block_autonomous`, which the reference executor, the validator and the Python adapter enforce where the profile is applied (Standard 1.2.0 §5.21)

### 3.4 Reversibility

All state-changing operations shall be reversible. The checkpoint/rollback system ensures that any mutation can be undone within the checkpoint validity window.

**Framework enforcement:**
- `CheckpointTracker` manages checkpoint lifecycle with cryptographic IDs
- `rollback` capability in VERIFY layer enables state restoration
- `conflicts_with` edges prevent concurrent mutation and rollback

```mermaid
---
title: How a state change stays reversible
---
flowchart TB
  accDescr: A checkpoint saves the state before a state-changing operation, and within the checkpoint validity window the rollback capability can undo the operation by restoring that state.
  cp[checkpoint] -->|saves the state before| op[State-changing operation]
  op -.->|undone within the validity window by| rb[rollback]
  rb -->|restores the saved state| cp
```

### 3.5 Human Oversight

AI systems shall operate under appropriate human oversight, calibrated by domain. Operators can configure the level of human involvement from fully autonomous (low-risk operations) to mandatory human execution (high-risk domains like healthcare).

**Framework enforcement:**
- `requires_approval` on `execute`, `mutate` and `send`: the reference executor runs such a step only on an approval decision
- `inquire` capability for human escalation

**Set in domain profiles, enforced where a profile is applied (Standard 1.2.0 §5.21):**
- `require_review` threshold
- `require_human` threshold
- `block_autonomous` lists per domain

A domain profile takes effect where it is applied (Standard 1.2.0 §5.21): a host gives it to a run (the reference executor, `Run.start(profiles=…)` and `WorkflowRunner(profiles=…)`), a safety layer applies it to the calls it covers (the Python adapter, `GroundedAgentConfig(profiles=…)`, and the Standard Agents binding, `groundedTool({profiles})`), or the validator is given it (`tools/validate_workflows.py --profile`). Applied, `block_autonomous`, `require_human`, `require_review`, `auto_approve` and `checkpoint_policy` raise the flags of the steps and calls they name (a person approves each one that `require_human` or `block_autonomous` covers, and no standing mandate does); its grounding policy (`require_grounding`, with `required_anchor_types` as the anchor kinds that count, §5.20) fails a step or call whose output is not grounded (F505), and an output whose confidence is below `minimum_confidence` fails too (F504; the adapter checks the outputs of every MCP tool bound to a capability: a tool `create_grounded_mcp_server` serves checks its own result, and the PostToolUse hook checks another server's; Claude Code's own tools return no capability output, so these rules do not reach them, and a warning is logged once for each such tool a rule would cover); a profile only tightens, and one with an error is refused. A rule an implementation does not put in force refuses the profile instead of being dropped. Its destination policy (`allowed_destinations`, §4.4.2) is in force beside the host's own: the executor fails a `send` step it does not allow, and the adapter and the Standard Agents binding refuse such a `send` call (F504), before approval; no shipped profile sets one. The plugin hooks apply no profile, and a workflow's `profile` field applies nothing, so a deployment that relies on a profile setting applies the profile in its host or safety layer. Retention periods (`compliance`) remain declarations for the deployer's log storage. See [Status of Domain Profiles](../../domains/README.md#status-of-domain-profiles).

## 4. Leadership Responsibilities (Clause 5.1)

Top management shall:

| Responsibility | Evidence | Cadence |
|---------------|----------|---------|
| Ensure the AI policy is established and maintained | This document, reviewed and signed | Annual review |
| Ensure integration of AIMS into business processes | Domain profiles configured for operational context | Per deployment |
| Ensure resources are available for the AIMS | Competency framework adherence (see Clause 7 document) | Quarterly |
| Communicate the importance of the AIMS | Training records, awareness sessions | Semi-annual |
| Ensure the AIMS achieves its intended outcomes | Management review outputs (see Clause 9 document) | Per review cycle |
| Direct and support persons to contribute to AIMS effectiveness | Role assignments, delegation authority | Ongoing |
| Promote continual improvement | Corrective action records (see Clause 10 document) | Ongoing |

## 5. Roles, Responsibilities, and Authorities (Clause 5.3)

### 5.1 AI System Owner

- Accountable for the AI system's compliance with this policy
- Approves domain profile configurations
- Reviews and approves risk treatment plans
- Authority to halt AI system operations

### 5.2 AI System Operator

- Configures domain profiles (`schemas/profiles/*.yaml`)
- Monitors audit logs and evidence stores
- Responds to checkpoint and approval requests
- Escalates nonconformities per Clause 10 procedure

### 5.3 AI Safety Officer

- Maintains the capability ontology and risk classifications
- Reviews and updates the risk treatment plan (Clause 6)
- Conducts or oversees internal audits
- Reports AIMS performance to top management

### 5.4 Domain Expert

- Validates domain-specific trust weights and confidence thresholds
- Reviews evidence requirements for domain profiles
- Approves workflow configurations for their domain

```mermaid
---
title: Who handles the domain profiles
---
flowchart LR
  accDescr: The AI System Operator configures the domain profiles, the Domain Expert validates their trust weights and confidence thresholds, and the AI System Owner approves them.
  op[AI System Operator] -->|configures| dp[Domain profiles]
  de[Domain Expert] -->|validates| dp
  ow[AI System Owner] -->|approves| dp
```

## 6. AI Objectives

The organization shall establish measurable AI objectives that are:

| Objective Category | Example Metric | Target | Measurement Source |
|-------------------|---------------|--------|-------------------|
| Safety | Checkpoint compliance rate | 100% | Audit log analysis |
| Accuracy | Minimum confidence threshold met | Per domain profile | EvidenceStore confidence scores |
| Transparency | Provenance coverage (claims with full provenance) | 100% | ProvenanceRecord completeness |
| Human oversight | Approval response time for high-risk actions | < 15 minutes | Approval request timestamps |
| Auditability | Audit log completeness | 100% of tool calls that run | Audit hook verification |
| Improvement | Nonconformity resolution rate | > 95% within SLA | Corrective action records |

## 7. Communication

This policy shall be:

- Available as a documented artifact within the AIMS
- Communicated to all persons working under the organization's control
- Available to relevant interested parties (stakeholders) as appropriate
- Reviewed at planned intervals (minimum annually) for continuing suitability

## 8. Policy Review

| Review Trigger | Action Required |
|---------------|----------------|
| Annual scheduled review | Full policy review and update |
| Significant change in AI regulations | Assess impact, update policy if required |
| Change in organizational context | Review scope and applicability |
| Nonconformity or incident | Assess root cause, update policy if required |
| New domain profile deployment | Verify policy coverage for new domain |

---

## Document Control

| Field | Value |
|-------|-------|
| Document ID | AIMS-POL-001 |
| Version | 1.0 |
| Effective Date | [YYYY-MM-DD] |
| Next Review Date | [YYYY-MM-DD] |
| Approved By | [Name, Title] |
| Classification | [Internal / Confidential] |

---

*This template is aligned with ISO/IEC 42001:2023 Clause 5 requirements and grounded in the structural enforcement mechanisms of the Grounded Agency framework. Adapt all bracketed fields to your organizational context before adoption.*
