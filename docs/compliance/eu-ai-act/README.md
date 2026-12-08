# EU AI Act Conformity Assessment Preparation

**Regulation:** EU AI Act (Regulation 2024/1689)
**Framework:** Grounded Agency (Agent Capability Standard 1.2.0, plugin 3.0.0)
**Suite Status:** Reference implementation — Adapt bracketed fields to organizational context

---

## Overview

This document suite prepares for EU AI Act conformity assessment by mapping the Grounded Agency framework's 36 capabilities, 7 domain profiles, and safety model to the regulation's requirements for high-risk AI systems.

**Key principle:** The Grounded Agency framework is *infrastructure*, not an AI system. Risk classification depends on the deployment context, not the framework alone. These documents demonstrate the framework's structural readiness for each risk tier.

**Domain profiles are applied.** A domain profile takes effect where it is applied (Standard 1.2.0 §5.21): a host gives it to a run (the reference executor, `Run.start(profiles=…)` and `WorkflowRunner(profiles=…)`), a safety layer applies it to the calls it covers (the Python adapter, `GroundedAgentConfig(profiles=…)`, and the Standard Agents binding, `groundedTool({profiles})`), or the validator is given it (`tools/validate_workflows.py --profile`). Applied, `block_autonomous`, `require_human`, `require_review`, `auto_approve` and `checkpoint_policy` raise the flags of the steps and calls they name (a person approves each one that `require_human` or `block_autonomous` covers, and no standing mandate does); its grounding policy (`require_grounding`, with `required_anchor_types` as the anchor kinds that count, §5.20) fails a step or call whose output is not grounded (F505), and an output whose confidence is below `minimum_confidence` fails too (F504; the adapter checks the outputs of every MCP tool bound to a capability: a tool `create_grounded_mcp_server` serves checks its own result, and the PostToolUse hook checks another server's; Claude Code's own tools return no capability output, so these rules do not reach them, and a warning is logged once for each such tool a rule would cover); a profile only tightens, and one with an error is refused. A rule an implementation does not put in force refuses the profile instead of being dropped. Its destination policy (`allowed_destinations`, §4.4.2) is in force beside the host's own: the executor fails a `send` step it does not allow, and the adapter and the Standard Agents binding refuse such a `send` call (F504), before approval; no shipped profile sets one. The plugin hooks apply no profile, and a workflow's `profile` field applies nothing, so a deployment that relies on a profile setting applies the profile in its host or safety layer. Retention periods (`compliance`) remain declarations for the deployer's log storage. See [Status of Domain Profiles](../../domains/README.md#status-of-domain-profiles).

## Document Register

| Doc ID | Document | Article | Purpose | Lines |
|--------|----------|---------|---------|-------|
| EUAIA-CLS-001 | [Risk Classification](risk_classification.md) | Art. 6 | Maps 7 domain profiles to EU AI Act risk categories | ~230 |
| EUAIA-PMM-001 | [Post-Market Monitoring](post_market_monitoring.md) | Art. 61 | Data collection, KPIs, escalation, incident reporting | ~255 |
| EUAIA-NTB-001 | [Notified Body Assessment](notified_body_assessment.md) | Art. 43, 39 | Decision tree for conformity assessment route selection | ~195 |
| EUAIA-QMS-001 | [Quality Management System](quality_management_system.md) | Art. 17 | Maps Art. 17(a)-(k) to framework implementations | ~270 |
| EUAIA-TEC-001 | [Annex IV Technical Documentation](annex_iv_technical_documentation.md) | Art. 11 | Covers all 7 Annex IV required elements | ~455 |

## Relationship to ISO 42001 Suite

This EU AI Act suite complements the [ISO 42001 compliance suite](../iso42001/) by mapping the same framework to EU regulatory requirements. The two suites share a common foundation:

| ISO 42001 Document | EU AI Act Cross-Reference | Overlap |
|--------------------|--------------------------|---------|
| AIMS-RSK-001 (Risk Treatment Plan) | EUAIA-CLS-001, EUAIA-QMS-001 §3.5 | Risk classification and treatment |
| AIMS-NCR-001 (Nonconformity Procedure) | EUAIA-PMM-001 §7, EUAIA-QMS-001 §3.7 | Incident handling and corrective action |
| AIMS-MGR-001 (Management Review) | EUAIA-PMM-001 §8, EUAIA-QMS-001 §3.11 | Review cadence and accountability |
| AIMS-AUD-001 (Internal Audit Checklist) | EUAIA-QMS-001 §3.11 | Audit objectives and programme |
| AIMS-CMP-001 (Competency Framework) | EUAIA-QMS-001 §3.10, §3.11 | Roles and competencies |
| AIMS-CTX-001 (Stakeholder Analysis) | EUAIA-QMS-001 §3.8 | Stakeholder communication |
| AIMS-POL-001 (AI Policy Template) | EUAIA-QMS-001 §5 | Policy documentation |

## Reading Order

For initial assessment:
1. **EUAIA-CLS-001** — Understand your risk classification first
2. **EUAIA-NTB-001** — Determine your conformity assessment route
3. **EUAIA-QMS-001** — Map your QMS to Art. 17 requirements
4. **EUAIA-PMM-001** — Establish your post-market monitoring plan
5. **EUAIA-TEC-001** — Compile your technical documentation package

For regulatory submission:
1. **EUAIA-TEC-001** — Primary submission document (Annex IV)
2. **EUAIA-QMS-001** — Supporting QMS evidence (Art. 17)
3. **EUAIA-PMM-001** — Post-market monitoring plan (Art. 61)
4. **EUAIA-CLS-001** — Risk classification justification (Art. 6)
5. **EUAIA-NTB-001** — Assessment route determination (Art. 43)

## Usage Instructions

### For Framework Deployers

1. Start with **EUAIA-CLS-001** to determine your deployment's risk classification
2. If classified as high-risk, follow **EUAIA-NTB-001** to determine your conformity assessment route
3. Complete all bracketed `[YYYY-MM-DD]` and `[Name, Title]` fields with your organizational details
4. Use **EUAIA-QMS-001** as a checklist to verify your QMS coverage
5. Use **EUAIA-TEC-001** as the basis for your Annex IV submission

```mermaid
---
title: The deployer's path through the suite
---
flowchart TB
  accDescr: A deployer starts with the risk classification, follows the notified body assessment only when the deployment is high-risk, completes the bracketed fields, checks QMS coverage against the QMS document and bases the Annex IV submission on the technical documentation.
  cls["EUAIA-CLS-001: determine the risk classification"] -->|high-risk| ntb["EUAIA-NTB-001: determine the assessment route"]
  cls -->|not high-risk| fill
  ntb --> fill[Complete the bracketed fields]
  fill --> qms["EUAIA-QMS-001: check QMS coverage"] --> tec["EUAIA-TEC-001: base the Annex IV submission on it"]
```

### For Auditors and Assessors

1. Start with **EUAIA-TEC-001** for the comprehensive technical overview
2. Cross-reference **EUAIA-CLS-001** for risk classification justification
3. Verify **EUAIA-QMS-001** Art. 17 compliance matrix
4. Review **EUAIA-PMM-001** for monitoring plan adequacy
5. Confirm assessment route per **EUAIA-NTB-001**

## Version History

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | [YYYY-MM-DD] | Initial release — 5 documents covering Art. 6, 11, 17, 43, 61 |

---

*This suite is maintained alongside the framework. When the capability ontology, domain profiles, or safety model changes, these documents should be reviewed and updated per EUAIA-PMM-001 plan review triggers.*
