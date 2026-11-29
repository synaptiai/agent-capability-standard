# Glossary

Key terms used in the Agent Capability Standard. Each term includes context on **why it matters** and **what problems it solves**.

The definitions give the sense each term has in this standard. Some of the same words mean something else in the Standard Agent Specification: see [Terms Shared with the Standard Agent Specification](#terms-shared-with-the-standard-agent-specification).

---

## Core Concepts

### Capability
An atomic primitive that does one thing well. Capabilities have:
- A unique `id`
- A `layer` classification (PERCEIVE, UNDERSTAND, REASON, MODEL, SYNTHESIZE, EXECUTE, VERIFY, REMEMBER, COORDINATE)
- `input_schema` and `output_schema` defining typed contracts
- `risk` level and `mutation` flag for safety classification

Example: `detect`, `checkpoint`, `mutate`

**Why it matters:** Capabilities with explicit contracts enable static validation. You know before runtime whether outputs will match expected inputs.

**What it prevents:** Runtime type errors, silent failures from incompatible data, and debugging sessions that trace data through multiple steps

### Workflow
An ordered, conditional, or parallel composition of capabilities. Workflows define:
- A `goal` describing the intended outcome
- A `risk` level (low, medium, high)
- A sequence of `steps`, each invoking a capability
- `inputs` schema for external data

Example: `debug_code_change`, `digital_twin_sync_loop`

### Skill
A self-contained unit that implements a capability. Each skill has a `SKILL.md` file with:
- YAML frontmatter (name, description)
- Instructions for execution
- Examples

Skills sit side by side in the `skills/` directory, one directory per skill (`skills/<name>/SKILL.md`). A capability's layer is stated in the ontology; a skill's frontmatter repeats it for some skills only (see [Skill Structure](../skills/README.md#skill-structure)).

```mermaid
---
title: Workflow, step, capability and skill
---
flowchart LR
  accDescr: A workflow is a sequence of steps, each step invokes a capability, and a skill implements a capability.
  wf[Workflow] -->|steps| step[Step]
  step -->|invokes| cap[Capability]
  skill[Skill] -->|implements| cap
```

---

## Capability Theory

### Atomic Capability
A capability that cannot be decomposed into simpler operations without losing essential semantics. Atomicity criteria:
- **Irreducibility**: Cannot be expressed as a composition of other capabilities
- **Single purpose**: Does one thing well
- **Typed contract**: Has well-defined input and output schemas
- **Domain-general**: Not specific to one tool or framework

**Why it matters:** Atomic capabilities are the true primitives. If a capability can be decomposed, it's not atomic—it's a pattern or workflow.

**What it prevents:** Redundant capabilities, unclear boundaries, and explosion of capability count.

### Workflow Composition
The combination of multiple capabilities to achieve a goal. Workflows are "molecules" built from capability "atoms."

Example: `debug_code_change` composes:
```
observe → search → plan → checkpoint → execute → verify → rollback
```

**Why it matters:** Value comes from compositions, not from primitive count. The goal is better workflows, not more capabilities.

```mermaid
---
title: What debug_code_change composes
---
flowchart TB
  accDescr: debug_code_change composes observe, search, plan, checkpoint, execute, verify and rollback, in that order.
  observe --> search --> plan --> checkpoint --> execute --> verify --> rollback
```

### Layer
A functional category grouping capabilities by their primary purpose. The 9 cognitive layers are:
- **PERCEIVE**: Acquire information from external sources (retrieve, search, observe, receive)
- **UNDERSTAND**: Make sense of information (detect, classify, measure, predict, compare, discover)
- **REASON**: Analyze and plan (plan, decompose, critique, explain)
- **MODEL**: Represent the world (state, transition, attribute, ground, simulate)
- **SYNTHESIZE**: Create content (generate, transform, integrate)
- **EXECUTE**: Change the world (execute, mutate, send)
- **VERIFY**: Ensure correctness (verify, checkpoint, rollback, constrain, audit)
- **REMEMBER**: Persistence across invocations (persist, recall)
- **COORDINATE**: Multi-agent and user interaction (delegate, synchronize, invoke, inquire)

Layers are derived from cognitive architecture theory (BDI, SOAR, ReAct) and control theory.

**Why it matters:** Layers provide cognitive organization and enable validation (e.g., PERCEIVE before UNDERSTAND).

### Capability Derivation
The systematic process by which capabilities are identified and justified. Grounded Agency derives capabilities from:
1. The DIS '23 AI Capabilities framework (8 foundational verbs)
2. Domain specialization (verb + domain → specific capability)
3. Operational requirements for production agents
4. Atomicity validation (ensure each is truly irreducible)

See [docs/methodology/FIRST_PRINCIPLES_REASSESSMENT.md](methodology/FIRST_PRINCIPLES_REASSESSMENT.md).

### Extension Governance
The rules and process for adding new capabilities to the ontology. New capabilities must:
- Be non-composable (cannot be built from existing capabilities)
- Pass atomicity tests
- Be used in at least one reference workflow
- Fit clearly into exactly one layer

See [docs/methodology/EXTENSION_GOVERNANCE.md](methodology/EXTENSION_GOVERNANCE.md).

### Capability Tier
A classification based on validation status:
- **Core Tier**: Capabilities validated in reference workflows (stable)
- **Extended Tier**: Capabilities designed but not fully validated (stable API, limited usage proof)
- **Experimental Tier**: New proposals under evaluation (no stability guarantees)

**Why it matters:** Tiers communicate maturity. Core capabilities are battle-tested; Extended are designed but less proven.

---

## World Modeling

### Observation
An append-only event grounded in evidence. Observations record:
- `timestamp`: When the observation was made
- `source`: Where the observation came from
- `raw_payload`: Original data
- `canonical_payload`: Normalized data
- `evidence_anchors`: Links to original evidence
- `provenance`: Traceability record

### World State
A derived snapshot from observations and transition rules. World state includes:
- Current state variables and estimates
- Uncertainty information
- Lineage (how this state was derived)
- `version_id` and `parent_version_id` for versioning

```mermaid
---
title: Observations and world state
---
flowchart TB
  accDescr: Append-only observations and transition rules derive a world state snapshot, and each world state version names its parent version.
  obs[Observations, append-only] --> ws[World state snapshot]
  rules[Transition rules] --> ws
  ws -->|parent_version_id| prev[Parent world state version]
```

### Provenance
Traceability record for claims and transformations. Provenance answers:
- Where did this data come from?
- What transformations were applied?
- Who or what made this claim?

### Grounding
Anchoring claims to evidence its producer had. A grounded output has evidence anchors to the observations or sources that support it; an output that has none is explicitly marked as inferred (STANDARD v1.2 §3.1).

**Why it matters:** Without grounding, agents confidently state hallucinations. When asked "why did you conclude X?", there's no answer. Debugging requires manual verification of every claim.

**What it prevents:**
- Hallucinated facts propagating through workflows
- Untraceable decision reasoning
- Failed audits due to missing provenance
- Hours of debugging to find where bad data entered

### Evidence Anchor
A reference to one piece of evidence: `{ref, kind}`, with an optional `timestamp`, `excerpt` and `digest` (STANDARD v1.2 §6.5). The `kind` is one of `file`, `url`, `tool`, `log`, `sensor`, `human_note`, `api`, `record` or a vendor kind `x-...`; the `ref` scheme `acs:` names a workflow value. Evidence anchors enable verification by pointing to:
- Source documents
- API responses
- Log entries
- Sensor readings

**Why it matters:** Evidence anchors make claims verifiable. Instead of "the error rate is 5%", you get "the error rate is 5% (source: Prometheus query at 2024-01-24T10:00:00Z)".

**What it prevents:** Unverifiable claims that erode trust over time, and audit failures when you can't prove where data came from

```mermaid
---
title: A grounded claim and its evidence anchors
---
flowchart LR
  accDescr: A grounded claim carries evidence anchors, and each anchor points to an original source such as a source document, an API response, a log entry or a sensor reading.
  claim[Grounded claim] -->|evidence anchor| doc[Source document]
  claim -->|evidence anchor| api[API response]
  claim -->|evidence anchor| logs[Log entry]
  claim -->|evidence anchor| sensor[Sensor reading]
```

### Evidence Record
An evidence anchor kept with the context it was recorded in: a `record_id`, the time, and the run, step, capability, tool and call it came from (STANDARD v1.2 §6.6).

### Evidence Store
Where an implementation keeps evidence records. A store appends and never changes a kept record or reuses an id, answers queries in append order, exports JSON Lines, and states its **durability**: `memory` (lost with its process), `session` (deleted with its session or thread) or `durable` (STANDARD v1.2 §6.6). Evidence that must outlive a session is exported to a durable store when it is written.

### Grounding Policy
The capabilities whose outputs an executor or a safety layer checks (`require`), optionally the anchor kinds that count (`kinds`) and whether only anchors the host attests count (`attested`). A workflow states one with the extension `grounding@1`; a host applies a list to a run or to calls. An output that fails is F505 (STANDARD v1.2 §5.20).

### Inferred Output
An output not grounded in evidence that says how it was reached: an `inference_method` (`model_knowledge`, `deduction`, `statistical`, ...) and a `confidence` (STANDARD v1.2 §3.1, §4.1.1).

### Confidence
The producer's probability, from 0 to 1, that an output's claim is correct (STANDARD v1.2 §4.1.1). Self-reported unless the host documents a calibration; not a trust score. Thresholds belong to gates, conditions and domain profiles.

### Secret
A value that grants access or proves identity (a password, an API key or token, a session cookie, a private key, a credential in a URL or a header), or that the host classifies as secret. It never enters evidence, records, notifications, diagnostics, traces or stored memory (STANDARD v1.2 §6.7).

### Redaction
Replacing a secret, or the part of a string that is one, with `[REDACTED]` before a value is written into evidence or a record: a transform with documented loss (STANDARD v1.2 §3.2, §6.7). Memory is not redacted: data that holds a secret is refused.

---

## Trust and Identity

### Trust Score
The weight of a piece of evidence: `score = weight × confidence × decay`, in that order ([Standard 1.2.0 §8.1](../spec/STANDARD-v1.2.0.md#81-trust-score-calculation)). The factors:
- The static weight of the evidence's source type or sender trust class (the lower of the two with both; §8.3), which a domain profile's `trust_weights` may replace
- The confidence the source reports (1 when it reports none)
- A half-life decay of its age, `max(0.5 ** (age / half_life), min_trust)`; an age below zero counts as zero

Evidence without a static weight has no score. Field authority is not a factor: it ranks sources when a conflict is resolved (Conflict Strategy).

**Why it matters:** When sources conflict, you need a principled way to decide which to believe. Trust scores make conflict resolution transparent and consistent instead of arbitrary.

**What it prevents:** Arbitrary "last source wins" resolution, inconsistent decisions about which data to trust, and unexplainable conflicts that require human intervention every time

```mermaid
---
title: What a trust score combines
---
flowchart TB
  accDescr: A static weight, the reported confidence and a half-life decay multiply into a trust score, which decides which source to believe when sources conflict.
  w[Static weight] --> t[Trust score]
  c[Reported confidence] --> t
  d[Half-life decay] --> t
  t -->|sources conflict| r[Which source to believe]
```

### Conflict Strategy
How a conflict between values for one field is resolved ([Standard 1.2.0 §8.2](../spec/STANDARD-v1.2.0.md#82-conflict-resolution)): `highest_score` (the default), `prefer_authoritative_sources` (the field's authorities in `field_authority.fields` first, then the highest static weight), `prefer_recent`, `prefer_high_confidence`, `merge_with_uncertainty` or `escalate_to_human`. Ties within 10⁻¹² go through the trust model's `tie_breakers`; a tie that remains is escalated. `grounded_agency.trust.resolve` is the reference.

### Entity Id
The identifier of an entity of the world state, `<class>:<namespace>/<local_id>`, such as `svc:acme/payments/prod/api` ([Standard 1.2.0 §7.1](../spec/STANDARD-v1.2.0.md#71-entity-identification)): the class is a class or alias of `schemas/entity_taxonomy.yaml` (or a vendor class `x-…`), and the namespace is one or more `/`-separated segments, outermost first.

### Domain Profile
A document of rules for one domain that tighten flags, checks, evidence, confidence and destinations and replace trust weights ([Standard 1.2.0 §5.21](../spec/STANDARD-v1.2.0.md#521-domain-profiles)). It takes effect where a host applies it to a run, a safety layer to its calls, or a validator is given it; a workflow's `profile` field applies nothing. Examples are under `schemas/profiles/`.

### Identity Resolution
Defining entities and resolving aliases across sources. Identity resolution:
- Assigns unique IDs to entities (Standard §7.1)
- Scores alias confidence, by a heuristic the host chooses (§7.2, informative)
- Applies merge/split rules with hard constraints, which bind a host that merges or splits entity records (§7.3)

### Authority Trust Model
A model for ranking sources by trustworthiness. The model supports:
- Source ranking weights
- Time decay (half-life)
- Field-specific authority preferences
- Conflict resolution strategies

---

## Workflow DSL

### Binding
A reference from one step to another step's output. Bindings use the syntax:
- `${store_as.field.path}` — reference a field
- `${store_as.field.path: type}` — typed annotation

Example: `${observe_out.observation}`, `${state_out.entities: array<object>}`

### Gate
A conditional check that can halt or redirect workflow execution. Gates define:
- `when`: Condition expression (STANDARD v1.1 §5.8: comparisons `==` `!=` `<` `<=` `>` `>=`, membership `in`, `!`, `&&`, `||`, literals and `${refs}`)
- `action`: What to do if condition matches (stop, rollback, skip, warn, or end: finish the run successfully)
- `message` (optional): Explanation for the action
- `phase` (optional): `before` (default) or `after` the step; a gate that reads its own step's output needs `phase: after`, and an after-gate cannot skip

Example: Stop if no checkpoint exists before mutation.

### Recovery Loop
Logic for handling failures and retrying. Recovery loops define:
- `condition`: When to trigger recovery
- `goto_step`: Where to resume
- `inject_context`: Additional context for retry
- `max_loops`: Maximum retry attempts

### Failure Mode
A documented way a step can fail, with recovery instructions:
- `condition`: Prose description of the failure
- `action`: Immediate response (stop, rollback, request_more_context, ...)
- `when` (optional): Expression that fires the failure mode; evaluated after the step, so it can read the step's own output
- `recovery` (optional): How to recover — prose, or a recovery loop

```mermaid
---
title: Gates, failure modes and recovery loops
---
flowchart TB
  accDescr: A gate checks its when condition before the step, or after it with phase after, and takes its action when the condition matches; an after-gate cannot skip. A failure mode's when is evaluated after the step; when it fires, its action runs and then its recovery, which may be a recovery loop that resumes at goto_step with inject_context, up to max_loops times.
  gate{"Gate, phase before: when matches?"} -->|yes| gact["action: stop, rollback, skip, warn or end"]
  gate -->|no| step[Step runs]
  step --> ag{"After-gate: when matches?"}
  ag -->|yes| aact["action, not skip"]
  step --> fm{"Failure mode: when matches?"}
  fm -->|yes| fact[action]
  fact --> rec["recovery: prose, or a recovery loop"]
  rec -->|recovery loop| goto["Resume at goto_step with inject_context, up to max_loops"]
```

### Store As
The identifier used to store a step's output for later reference. Other steps can use this identifier in their bindings.

Example: `store_as: observe_out` allows later steps to use `${observe_out.observation}`

```mermaid
---
title: store_as and a binding
---
flowchart TB
  accDescr: A step stores its output under its store_as name, observe_out, and a later step reads a field of it through the binding observe_out.observation.
  s1["Step with store_as: observe_out"] -->|"${observe_out.observation}"| s2[Later step]
```

### Parallel Group
Steps that are not ordered relative to each other: an executor may run them
in any order or at the same time, and the reference executor runs them one
after another, in list order ([STANDARD v1.2 §5.2.3](../spec/STANDARD-v1.2.0.md#523-parallel-groups)).
Parallel groups define:
- `parallel_group`: Group identifier
- `join`: When the group is complete: `all_complete`, when every member has
  finished, is the one value defined; any other is W618 and ignored

A member that reads a group mate's store is W619: the mate need not have run
first.

```mermaid
---
title: A parallel group
---
flowchart TB
  accDescr: The steps of one parallel_group are not ordered relative to each other, and the group joins, all_complete, when every member has finished.
  subgraph pg [parallel_group]
    a[Step A]
    b[Step B]
  end
  a --> j{"join: all_complete"}
  b --> j
```

### Catalog Manifest
A catalog's `catalog` entry, when it is a mapping without `steps`: its `id` (dot-separated lowercase segments), its own `version`, optionally the `ontology` it is written against and the workflows other catalogs may invoke (`exports`). Its Standard version is the file's header (STANDARD v1.2 §5.1.1).

### Catalog Set
A catalog given to a validator or executor together with other catalogs, each of which has a manifest with a unique `id`. Its workflows can invoke each other's exported workflows by qualified id (STANDARD v1.2 §5.1.1).

### Qualified Workflow Id
A catalog id, `/` and a workflow name (`acs.reference/world_model_build`): a workflow of a given catalog of the set. A bare name always means the invoking workflow's own catalog (STANDARD v1.2 §5.1.1).

### Domain Id
The value of a step's `domain`: lowercase segments joined by `.`, each `[a-z0-9][a-z0-9_]*` (`image.object`). A host selects the implementation for it exactly, else for its longest prefix at a dot, else the one for no domain (STANDARD v1.2 §5.2.4).

### Agent Manifest
What an agent that a `delegate` step names may do: the ontology capabilities it may exercise, directly or through its own delegates and invoked workflows, and the task inputs it accepts (`schemas/agent_manifest_schema.yaml`, STANDARD v1.2 §5.15.1).

### Target Maxima
What a `delegate` step's target may do, from its agent manifest: the highest risk and the OR of `mutation`, `requires_checkpoint` and `requires_approval` over its capabilities (over the non-mutating ones for a `read_only` delegation). In a workflow that declares `agents`, the step's flags are raised to them, and the executor does not delegate when they are unknown (STANDARD v1.2 §5.15.2).

### Model Family
The lowercase name of a provider's line of models, without version, size, date or variant, compared exactly. A host derives it from the model's identifier by one rule (STANDARD v1.2 §5.15).

---

## Runs and Hosts

### Executor
What runs a workflow step by step, with no input or output of its own: it
says what it needs next and acts on the answer
([STANDARD v1.2 §5.19](../spec/STANDARD-v1.2.0.md#519-host-protocol)).

### Host
What performs the actions an executor asks for and gives it the time: a
process, a queue worker, a Standard Agents thread.

### Run
One execution of a workflow, from its start to its terminal action
(`Completed` or `Failed`). A run has a `run_id`, unique among the runs whose
records the host keeps.

### Action
What a run asks its host to do next (`InvokeCapability`, `RequestApproval`,
`Sleep`, ...), or how it ended; the host answers with a response.

### Host Protocol
The actions, responses and run operations (start, next, submit, tick, wake
at, cancel, save and restore, resume) between an executor and its host,
with the host's obligations
([§5.19](../spec/STANDARD-v1.2.0.md#519-host-protocol)).

### Wake-up Time
The earliest time at which giving a run the time changes it: a `Sleep`'s
`until`, or one millisecond after a deadline or an approval's expiry
(`run.wake_at()`).

### Audit Record
An action record or a canonical event that says what happened
([§6.4](../spec/STANDARD-v1.2.0.md#64-audit-records)). The executor, safety
layers, the `audit` capability and hosts' logs write them, or export them.

### Run Record
The audit record every run leaves, derived from how it ended, failed and
cancelled runs included; every host keeps it with the run's records
([§5.19.8](../spec/STANDARD-v1.2.0.md#5198-the-runs-record)).

---

## Safety Concepts

### Checkpoint
A copy, kept by the host, of the state within its scope, from which that state can be restored ([STANDARD §4.4.1](../spec/STANDARD-v1.2.0.md#441-checkpoints-and-rollback)). A host reports what it captured, what it left out (`excluded`) and a `digest`; it never captures the record of what happened (the audit log, the host's checkpoint state). Validity limits what a checkpoint authorises; retention limits what it can restore. A checkpoint step is required before any capability with `requires_checkpoint` or an incoming `requires` edge from `checkpoint` — `mutate`, `send` and `rollback`. Not every mutation needs one: `checkpoint`, `audit` and `persist` are `mutation: true` but need no checkpoint.

**Why it matters:** Checkpoints are your safety net. When step 7 fails after steps 1-6 modified state, a checkpoint lets you restore to a known-good state in seconds instead of hours of manual cleanup.

**What it prevents:** Corrupted state from partial execution, inconsistent data visible to users, and the nightmare of manually reversing changes across multiple systems

```mermaid
---
title: The capabilities a checkpoint must come before
---
flowchart LR
  accDescr: A checkpoint step must come before mutate, send and rollback; audit and persist, like checkpoint itself, are mutations that need no checkpoint.
  cp[checkpoint] --> m[mutate]
  cp --> s[send]
  cp --> r[rollback]
  subgraph none [mutation, no checkpoint needed]
    au[audit]
    pe[persist]
  end
```

### Rollback
Returning what a checkpoint captured to the state it had then, whoever changed it since ([STANDARD §4.4.1](../spec/STANDARD-v1.2.0.md#441-checkpoints-and-rollback)). It never changes the record of what happened, and cannot recall a transmission or reach a delegate's change elsewhere (it lists those as `not_covered`). `restored` is true only when everything the rollback concerns is back; a rollback step completes either way, so a workflow checks it. Rollback is triggered when:
- Verification fails
- Unexpected side effects are detected
- Gates block execution

**Why it matters:** Rollback makes failures recoverable. Instead of "the workflow failed, now what?", you get "the workflow failed, reverting to checkpoint, state is now consistent."

**What it prevents:** Permanent damage from failed mutations, manual recovery procedures that introduce new errors, and downtime while you figure out what state things are in

```mermaid
---
title: What triggers a rollback
---
flowchart LR
  accDescr: A failed verification, an unexpected side effect or a gate that blocks execution triggers a rollback, which reverts to the previous checkpoint.
  v[Verification fails] --> rb[Rollback]
  se[Unexpected side effects] --> rb
  g[A gate blocks] --> rb
  rb -->|reverts to| cp[Previous checkpoint]
```

### Idempotency Key
What every attempt of one pass of a step carries (`<run_id>:<n>`), so that a host performs its effect, such as a transmission, at most once: a retry carries the same key, a loop that runs the step again a new one ([STANDARD §4.4.2](../spec/STANDARD-v1.2.0.md#442-transmissions)).

### Destination Policy
A list of patterns a `send`'s destination must match: an exact destination, a prefix ending in a delimiter (`https://hooks.example.com/*`), or a host or address suffix (`*@example.com`). The host's policies and each applied profile's `allowed_destinations` are in force together; a send they do not allow fails with F504 before approval ([STANDARD §4.4.2](../spec/STANDARD-v1.2.0.md#442-transmissions)).

### Memory Scope
Who can read an entry `persist` stored, and how long it lasts: `run`, `session`, `user`, `project`, `global` or an `x-` name ([STANDARD §4.5](../spec/STANDARD-v1.2.0.md#45-memory)).

### Mutation
A change to external state (files, databases, APIs). Steps inherit `mutation`, `requires_checkpoint`, `requires_approval` and `risk` from the ontology; a step that declares a weaker value is ignored with warning W602 (`audit` alone is `mutation_overridable` and may declare `mutation: false`). Mutating steps:
- Require a prior checkpoint where the capability calls for one (`mutate`, `send`, `rollback`)
- May require approval
- Should have rollback plans

**Why it matters:** Explicitly marking mutations makes dangerous operations visible. The validator enforces checkpoints before the capabilities that require them—you can't accidentally skip safety.

**What it prevents:** "Oops, I didn't realize that step modified the database" surprises, and the false confidence of thinking a workflow is read-only when it isn't

### Audit
Recording what changed, why, and by whom. Audit trails include:
- Tool usage logs
- Decision rationale
- Diff records
- Provenance links

### Verify
Checking that outcomes match expectations. Verification:
- Returns PASS or FAIL with evidence
- May trigger rollback on failure
- Uses `constrain` to define expectations and policies

```mermaid
---
title: Verify and constrain
---
flowchart TB
  accDescr: constrain defines the expectations and policies, verify checks the outcome against them and returns PASS or FAIL with evidence, and a FAIL may trigger a rollback.
  c[constrain] -->|expectations and policies| v[verify]
  v --> pass[PASS, with evidence]
  v --> fail[FAIL, with evidence]
  fail -.->|may trigger| rb[Rollback]
```

### Constrain
Enforcing policy and least privilege. Constraints check:
- Whether actions comply with policies
- Whether permissions are sufficient
- Whether rate limits are respected

---

## Schema Concepts

### Input Schema
The expected structure of data a capability accepts. Input schemas are defined using JSON Schema and may include:
- Required properties
- Property types
- Constraints

### Output Schema
The guaranteed structure of data a capability produces. Output schemas enable:
- Type checking for bindings
- Contract verification
- Documentation

### Schema Dialect
The JSON Schema keywords capability contracts are written in ([Standard 1.2.0 §4.1.2](../spec/STANDARD-v1.2.0.md#412-schema-dialect)): Draft 2020-12 keywords from a fixed list, plus `type: any`, a union `type: "a|b"`, `$ref` with the keywords beside it merged over its target, `nullable`, and `x-` annotations (`x-acs-` reserved for the Standard). `schemas/capability_ontology.schema.json` checks the ontology against it.

### Strict Contract Rendering
The rendering of the schema dialect that §4.1.2 defines: the input and output schema of every capability as JSON Schema Draft 2020-12, in [`schemas/generated/capability_contracts.schema.json`](../schemas/generated/capability_contracts.schema.json): `$defs` holds `<capability>.input` and `<capability>.output`. The ontology writes its contracts with two values of `type` that the Draft 2020-12 metaschema does not allow, `any` and a union written `string|object`, so a tool that checks a schema against that metaschema refuses the contracts as the ontology writes them. [`scripts/gen_capability_json_schemas.py`](../scripts/gen_capability_json_schemas.py) generates the rendering from the ontology, which remains the source, and its `--check` option fails when the two differ. A union becomes a type list (`["string", "object"]`). `any` becomes a schema with no `type`, which accepts every value, and carries `"x-acs-type": "any"` so that it stays apart from a slot whose type the ontology does not state. Objects stay open: a contract lists the fields it requires and does not forbid others. Draft 2020-12 says a validator should treat a keyword it does not know as an annotation, so `x-acs-type` constrains nothing. A tool that refuses unknown keywords, as Ajv does in its default strict mode, has to be told about this one. In that mode Ajv also refuses the format `date-time`, which the ontology itself uses, until a format package is added or format validation is turned off.

### Type Coercion
Converting data from one type to another. Coercion is used when:
- Source and target types are compatible but different
- Transformation is deterministic
- Loss is documented

### Transform Mapping
A declarative specification for converting between schemas. Transform mappings:
- Define field-by-field conversions
- Specify coercion functions
- Document any loss of information

```mermaid
---
title: A transform mapping
---
flowchart TB
  accDescr: A transform mapping converts data from a source schema to a target schema with field-by-field conversions and coercion functions, and documents any loss of information.
  src[Source schema] --> tm["Transform mapping: field-by-field conversions, coercion functions"]
  tm --> tgt[Target schema]
  tm -.-> loss[Documented loss of information]
```

---

## Layers

### PERCEIVE
Capabilities that acquire information from external sources without modifying it.
Examples: `retrieve`, `search`, `observe`, `receive`

### UNDERSTAND
Capabilities that make sense of information and form beliefs.
Examples: `detect`, `classify`, `measure`, `predict`, `compare`, `discover`

### REASON
Capabilities that analyze, plan, and decide.
Examples: `plan`, `decompose`, `critique`, `explain`

### MODEL
Capabilities that represent the world and its dynamics.
Examples: `state`, `transition`, `attribute`, `ground`, `simulate`

### SYNTHESIZE
Capabilities that create new content.
Examples: `generate`, `transform`, `integrate`

### EXECUTE
Capabilities that cause changes in the world.
Examples: `execute`, `mutate`, `send`

### VERIFY
Capabilities that protect, verify, and enable recovery.
Examples: `verify`, `checkpoint`, `rollback`, `constrain`, `audit`

### REMEMBER
Capabilities for persistence and recall.
Examples: `persist`, `recall`

### COORDINATE
Capabilities for multi-agent and workflow orchestration.
Examples: `delegate`, `synchronize`, `invoke`, `inquire`

---

## Conformance

### Conformance Level
The degree to which an implementation satisfies the standard:
- **L1**: Validates capability existence and prerequisites
- **L2**: Resolves schemas and infers types
- **L3**: Validates binding types against consumer contracts
- **L4**: Emits patch suggestions and uses coercion registry

**Why it matters:** Conformance levels let you adopt incrementally. Start with L1 (basic validation) and progress to L4 (full type safety with auto-fix suggestions) as your workflows mature.

**What it prevents:** All-or-nothing adoption that blocks progress, and uncertainty about what guarantees your implementation actually provides

```mermaid
---
title: Adopting the conformance levels
---
flowchart TB
  accDescr: Adoption starts at L1, basic validation, and progresses through L2 and L3 to L4, full type safety with patch suggestions.
  l1["L1: capability existence and prerequisites"] --> l2["L2: schema resolution and type inference"]
  l2 --> l3["L3: binding types against consumer contracts"]
  l3 --> l4["L4: patch suggestions and coercion registry"]
```

### Prerequisite
A capability that must be executed before another. Prerequisites are defined in the capability ontology:
- `requires`: Hard prerequisite — a source step must run before the target (error V102)
- `soft_requires`: Recommended — any one of the incoming sources must run before the target, else warning W601
- `precedes`: Ordering only — when both capabilities appear, the source must run first (error V102)

A step in the same `parallel_group` does not count as running before another.

---

## Capability Definitions

### Inquire
Request clarification when input is ambiguous. The `inquire` capability generates targeted clarifying questions to resolve uncertainty in user requests before proceeding. Located in the COORDINATE layer because it handles agent-user coordination.

**When to use:** When a user request has:
- Missing required parameters
- Conflicting interpretations
- Insufficient constraints for reliable execution

**Why it matters:** Agents that assume a single interpretation frustrate users who intended something different. Explicit clarification prevents wasted work and incorrect results.

**What it prevents:**
- Hallucinated assumptions about user intent
- Incorrect results from underspecified requests
- Frustrated users who expected different outcomes

**Output includes:**
- Clarifying questions targeting specific ambiguities
- Ambiguity analysis (missing parameters, conflicting interpretations)
- Confidence score indicating how certain the agent is that clarification is needed

```mermaid
---
title: Inquire before proceeding
---
flowchart TB
  accDescr: A request with missing parameters, conflicting interpretations or too few constraints goes to inquire, which asks clarifying questions that resolve the uncertainty before the agent proceeds.
  req["Request: missing parameters, conflicting interpretations or too few constraints"] --> inq[inquire]
  inq --> q[Clarifying questions]
  q -->|uncertainty resolved| go[Proceed]
```

---

## Related Terms

### Grounded Agency
The philosophy behind the Agent Capability Standard. Grounded Agency emphasizes:
- Evidence-backed claims
- Auditable transformations
- Safety by construction
- Composable primitives

### Digital Twin
A synchronized model of a real-world system. The standard includes workflows for:
- Building initial world models
- Synchronizing with incoming signals
- Detecting drift
- Executing safe corrective actions

### Terms Shared with the Standard Agent Specification
Capability, step, handler, hook, skill and invoke are also terms of the [Standard Agent Specification](https://standardagentspec.org), where each has a different sense. A capability there is a feature or limit of a model, a step is one model request and response, and a handler is a function that takes one side's turns in a conversation. This glossary defines the Agent Capability Standard's sense only.

The table [Words the two standards use differently](integrations/standard_agents.md#words-the-two-standards-use-differently) in the Standard Agents interoperability document sets the two senses of each word side by side, and this standard's host beside that specification's runtime.

---

See also: [STANDARD-v1.2.0.md](../spec/STANDARD-v1.2.0.md) for formal definitions.
