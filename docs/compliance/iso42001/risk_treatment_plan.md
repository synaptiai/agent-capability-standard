# Risk Treatment Plan — ISO/IEC 42001 Clause 6 (Planning)

**Standard:** ISO/IEC 42001:2023 — Artificial Intelligence Management System (AIMS)
**Clause:** 6 — Planning
**Framework:** Grounded Agency (Agent Capability Standard 1.2.0, plugin 3.0.0)
**Status:** Reference implementation — Maps framework risk model to ISO 42001 risk treatment requirements

---

## 1. Purpose

This document fulfills ISO/IEC 42001 Clause 6.1 (Actions to address risks and opportunities) by providing a formal risk treatment plan that maps the framework's three-tier risk classification to specific mitigation controls. It also addresses Clause 6.2 (AI objectives and planning to achieve them).

## 2. Risk Assessment Methodology

### 2.1 Risk Identification

Risks are identified through the capability ontology's structural classification. Every capability in `schemas/capability_ontology.yaml` carries explicit risk metadata:

- `risk`: Classification level (`low`, `medium`, `high`)
- `mutation`: Whether the capability changes persistent state (`true`/`false`)
- `requires_checkpoint`: Whether state preservation is mandatory before execution
- `requires_approval`: Whether human or system approval is required

### 2.2 Risk Analysis

Risk is analyzed along three dimensions:

| Dimension | Assessment Criteria | Source |
|-----------|-------------------|--------|
| **Likelihood** | Frequency of capability invocation in workflows | Workflow catalog usage patterns |
| **Impact** | Mutation potential, external system interaction, reversibility | Ontology flags (`mutation`, `requires_checkpoint`) |
| **Detectability** | Monitoring and audit coverage | Audit hooks, EvidenceStore, evidence policy |

### 2.3 Risk Evaluation

The three-tier model provides a consistent risk evaluation:

| Risk Level | Criteria | Count | Capabilities |
|------------|----------|-------|-------------|
| **Low** | Read-only, analytical, or safety-enabling operations | 29 | retrieve, search, observe, receive, detect, classify, measure, predict, compare, discover, plan, decompose, critique, explain, state, transition, attribute, ground, simulate, generate, transform, integrate, verify, checkpoint, constrain, audit, persist, recall, inquire |
| **Medium** | Indirect state impact, delegation, or execution requiring oversight | 5 | execute, rollback, delegate, synchronize, invoke |
| **High** | Mutation of persistent state; external transmission; checkpoint mandatory | 2 | mutate, send |

**Note:** `checkpoint`, `audit`, and `persist` have `mutation: true` but are classified as low risk because they are safety-enabling operations (creating checkpoints, recording audits, storing data) rather than destructive state changes. They are included in the low-risk count above.

## 3. Risk Treatment Plan — By Risk Tier

**Domain profile settings take effect where a profile is applied.** A domain profile takes effect where it is applied (Standard 1.2.0 §5.21): a host gives it to a run (the reference executor, `Run.start(profiles=…)` and `WorkflowRunner(profiles=…)`), a safety layer applies it to the calls it covers (the Python adapter, `GroundedAgentConfig(profiles=…)`, and the Standard Agents binding, `groundedTool({profiles})`), or the validator is given it (`tools/validate_workflows.py --profile`). Applied, `block_autonomous`, `require_human`, `require_review`, `auto_approve` and `checkpoint_policy` raise the flags of the steps and calls they name (a person approves each one that `require_human` or `block_autonomous` covers, and no standing mandate does); its grounding policy (`require_grounding`, with `required_anchor_types` as the anchor kinds that count, §5.20) fails a step or call whose output is not grounded (F505), and an output whose confidence is below `minimum_confidence` fails too (F504; the adapter checks the outputs of every MCP tool bound to a capability: a tool `create_grounded_mcp_server` serves checks its own result, and the PostToolUse hook checks another server's; Claude Code's own tools return no capability output, so these rules do not reach them, and a warning is logged once for each such tool a rule would cover); a profile only tightens, and one with an error is refused. A rule an implementation does not put in force refuses the profile instead of being dropped. Its destination policy (`allowed_destinations`, §4.4.2) is in force beside the host's own: the executor fails a `send` step it does not allow, and the adapter and the Standard Agents binding refuse such a `send` call (F504), before approval; no shipped profile sets one. The plugin hooks apply no profile, and a workflow's `profile` field applies nothing, so a deployment that relies on a profile setting applies the profile in its host or safety layer. Retention periods (`compliance`) remain declarations for the deployer's log storage. See [Status of Domain Profiles](../../domains/README.md#status-of-domain-profiles).

### 3.1 Low-Risk Capabilities (29 capabilities)

**Risk Profile:** No mutation, read-only or analytical. Failure mode is primarily incorrect output (wrong classification, failed retrieval, inaccurate prediction).

| Risk | Treatment | Control | Implementation |
|------|-----------|---------|---------------|
| Incorrect output | Accept + Detect | Evidence grounding | Output schemas require `evidence_anchors` and `confidence` |
| Stale data | Mitigate | Temporal decay | Trust model halves trust every 10 days; min trust floor 0.25 |
| Hallucination | Mitigate | Grounding requirement | `ground` capability anchors claims to evidence; `require_grounding` in a profile's evidence policy lists the capabilities a domain wants grounded (a grounding policy where the profile is applied, Standard 1.2.0 §5.20, §5.21: an output that is not grounded fails, F505) |
| Bias in classification | Detect + Escalate | Critique loop | `critique` capability for self-assessment; `inquire` for human escalation |
| Resource exhaustion | Mitigate | Loop limits | `max_loops` on recovery loops prevents infinite retry |

**Domain Override (applied profiles):** A domain profile can state that low-risk capabilities need review. Healthcare sets `require_review: low`. Where the profile is applied (Standard 1.2.0 §5.21), the reference executor, the validator and the Python adapter apply the threshold: low-risk steps and calls need approval.

**Controls Summary:**
- Structural: Output schema validation (mandatory evidence + confidence)
- Operational: Trust model temporal decay
- Detective: EvidenceStore monitoring
- Domain: Profile-level thresholds, where the deployer's host implements them

### 3.2 Medium-Risk Capabilities (5 capabilities)

**Risk Profile:** These capabilities affect execution flow, delegate authority, or restore state. Failure modes include unauthorized execution, improper delegation, and failed rollback. The `execute` capability carries `requires_approval: true` in the ontology. The remaining medium-risk capabilities carry no approval flag: `rollback` needs a `checkpoint` before it, and a workflow step can raise `requires_approval` on any of them. A domain profile may list them under `block_autonomous`, which the reference executor, the validator and the Python adapter enforce where the profile is applied (Standard 1.2.0 §5.21).

| Capability | Specific Risk | Treatment | Control | Implementation |
|-----------|--------------|-----------|---------|---------------|
| `execute` | Unintended code execution | Mitigate | Pre-execution approval | `requires_approval: true` in the ontology, enforced by the reference executor; a domain profile may list `execute` under `block_autonomous` (enforced where the profile is applied, Standard 1.2.0 §5.21) |
| `rollback` | Data loss from incorrect restoration | Mitigate | Checkpoint validation | Checkpoint scope verification before rollback; `conflicts_with: [persist, mutate]` |
| `delegate` | Authority escalation | Mitigate | Raised step flags, domain blocking (declared) + audit | The ontology gives `delegate` no checkpoint or approval flag, so the workflow author raises `requires_approval` on the step when the target can change state; a domain profile may list `delegate` under `block_autonomous` (enforced where the profile is applied, Standard 1.2.0 §5.21); delegation logged in audit trail |
| `synchronize` | Consistency violation | Mitigate | Domain blocking (declared) + verification | A domain profile may list `synchronize` under `block_autonomous` (enforced where the profile is applied, Standard 1.2.0 §5.21); state agreement verification |
| `invoke` | Unauthorized workflow execution | Mitigate | Domain blocking (declared) + access control | A domain profile may list `invoke` under `block_autonomous` (enforced where the profile is applied, Standard 1.2.0 §5.21); workflow-level access control |

**Domain Override (applied profiles):** The healthcare profile lists two medium-risk capabilities, `execute` and `delegate`, under `block_autonomous`; the other shipped profiles list none. Where the profile is applied (Standard 1.2.0 §5.21), a person approves each such step or call.

**Controls Summary:**
- Structural: `requires_approval: true` on `execute`
- Operational: Domain-specific `block_autonomous` lists, where the deployer's host implements them
- Detective: Audit hook logging of every tool call that runs
- Corrective: `rollback` capability for state recovery (it needs a `checkpoint` before it; the ontology gives it no approval flag)

### 3.3 High-Risk Capabilities (2 capabilities)

**Risk Profile:** Direct mutation of persistent state or external transmission. Failure modes include data corruption, unauthorized data exfiltration, irreversible changes, and compliance violations.

| Capability | Specific Risk | Treatment | Control | Implementation |
|-----------|--------------|-----------|---------|---------------|
| `mutate` | Data corruption | Mitigate | Checkpoint + approval | `requires_checkpoint: true`, `requires_approval: true`; `PreToolUse` hook blocks without checkpoint marker |
| `mutate` | Irreversible change | Mitigate | State preservation | Checkpoint created before mutation; `rollback` available within validity window |
| `mutate` | Unauthorized change | Mitigate | Approval gate | Human or system approval required before execution |
| `send` | Data exfiltration | Mitigate | Checkpoint + approval | `requires_checkpoint: true`, `requires_approval: true` |
| `send` | Incorrect transmission | Mitigate | State preservation | Checkpoint enables post-transmission investigation and recovery |
| `send` | Compliance violation | Mitigate | Domain constraints (applied with the profile) | Healthcare lists `send` under `block_autonomous`, so a person approves each send where the profile is applied (Standard 1.2.0 §5.21), and `human_note` (a clinician's verification) among the anchor kinds of its grounding policy, which the reference executor, the Python adapter and the Standard Agents binding check |

**Structural Enforcement (not bypassable):**

1. **PreToolUse Hook Gate:** `pretooluse_require_checkpoint.sh` intercepts `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, and `Bash` tool calls. If no valid checkpoint marker exists, the call is blocked at the tool level (exit code 2) — not logged as a warning, but physically prevented from executing.

2. **Conflict Prevention:** The ontology defines `conflicts_with` edges:
   - `mutate` conflicts with `rollback` — cannot mutate during rollback
   - `persist` conflicts with `rollback` — cannot persist during rollback
   These are enforced by the workflow validator at design time.

**Domain Profile Blocking (where applied):** Domain profiles can add `mutate` and `send` to `block_autonomous`, so that they never run autonomously: where the profile is applied (Standard 1.2.0 §5.21), a person approves each such step or call, and no standing mandate covers it.

**Controls Summary:**
- Structural: PreToolUse hook gate (runtime enforcement), conflict edges (design-time enforcement)
- Operational: Mandatory checkpoint before mutation, dual approval (checkpoint + explicit)
- Detective: Full provenance chain (EvidenceStore + ProvenanceRecord + audit log)
- Corrective: Rollback to pre-mutation checkpoint
- Domain: `block_autonomous` for high-risk domains, where the deployer's host implements it

## 4. Risk Treatment Options Reference

Per ISO 31000 risk treatment framework:

| Option | Definition | Framework Application |
|--------|-----------|----------------------|
| **Avoid** | Eliminate the activity | `block_autonomous` in a domain profile names the capabilities to keep out of autonomous execution; it is enforced where the profile is applied (Standard 1.2.0 §5.21) |
| **Mitigate** | Reduce likelihood or impact | Checkpoints, approvals, evidence grounding, confidence thresholds |
| **Transfer** | Share risk with another party | `delegate` to human operator; `inquire` for escalation |
| **Accept** | Acknowledge with monitoring | Low-risk capabilities with evidence grounding and audit |

## 5. Cross-Domain Risk Treatment Matrix

The matrix lists what each profile declares; the treatments take effect where the profile is applied (Section 3).

| Domain Profile | Low-Risk Treatment | Medium-Risk Treatment | High-Risk Treatment |
|---------------|-------------------|---------------------|-------------------|
| **Healthcare** | Require review (all capabilities) | Block autonomous (execute, delegate) | Block autonomous (mutate, send); clinician verification required |
| **Manufacturing** | Auto-approve low | Require review | Block autonomous (mutate, send); before_process_change checkpoint |
| **Data Analysis** | Auto-approve low | Require review | Require human approval; data lineage mandatory |
| **Personal Assistant** | Auto-approve low | Require review | Require human approval |

## 6. AI Objectives and Planning (Clause 6.2)

### 6.1 AI Risk Management Objectives

| Objective | Metric | Target | Measurement | Owner |
|-----------|--------|--------|-------------|-------|
| Zero uncontrolled mutations | % of mutations preceded by checkpoint | 100% | Audit log cross-reference | AI Safety Officer |
| Full audit coverage | % of tool calls that ran logged | 100% | Audit hook verification | AI System Operator |
| Evidence grounding compliance | % of outputs with evidence anchors | 100% | Schema validation results | AI System Owner |
| Confidence threshold adherence | % of decisions meeting domain minimum confidence | 100% | EvidenceStore analysis | Domain Expert |
| Timely human oversight | Mean time to approval for high-risk actions | < SLA | Approval timestamp analysis | AI System Operator |
| Risk treatment effectiveness | Nonconformities per quarter | Decreasing trend | Corrective action records | AI Safety Officer |

### 6.2 Planning to Achieve Objectives

| Action | Resources | Timeline | Responsible | Evidence of Completion |
|--------|-----------|----------|-------------|----------------------|
| Deploy checkpoint enforcement hooks | Engineering team | Per deployment | AI System Operator | Hook configuration verified in production |
| Configure domain profiles | Domain experts + operators | Per domain | AI System Owner | Profile validation passing; the host or the workflows implement the profile settings the deployment relies on |
| Establish audit log monitoring | Operations team | [Timeline] | AI System Operator | Monitoring dashboard operational |
| Train operators on AIMS | Training facilitator | [Timeline] | AI Safety Officer | Competency records (Clause 7) |
| Conduct initial risk assessment | AI Safety Officer + domain experts | [Timeline] | AI Safety Officer | This document, reviewed and approved |

## 7. Residual Risk Assessment

After applying all treatments:

| Risk Tier | Inherent Risk | Treatment Effectiveness | Residual Risk | Acceptable? |
|-----------|--------------|------------------------|---------------|-------------|
| Low | Low | High (structural evidence grounding) | Very Low | Yes |
| Medium | Medium | High (approval gates + audit) | Low | Yes |
| High | High | Very High (structural checkpoint + approval; domain blocking where the host implements it) | Low | Yes, with monitoring |

**Residual Risk Acceptance:** The AI System Owner shall formally accept residual risks by signing this risk treatment plan. Residual risks shall be reviewed at each management review cycle (see Clause 9 document).

---

## Document Control

| Field | Value |
|-------|-------|
| Document ID | AIMS-RSK-001 |
| Version | 1.0 |
| Effective Date | [YYYY-MM-DD] |
| Next Review Date | [YYYY-MM-DD] |
| Approved By | [Name, Title] |
| Risk Owner | [Name, Title] |

---

*This risk treatment plan maps the Grounded Agency framework's three-tier risk model to ISO/IEC 42001:2023 Clause 6 requirements. All bracketed fields should be adapted to organizational context. The capability-to-risk mappings are derived from `schemas/capability_ontology.yaml` and are current as of Agent Capability Standard 1.2.0, plugin 3.0.0.*
