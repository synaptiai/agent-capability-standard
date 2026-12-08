# RFC-0013: Override actors, profile versions and the scope of grounding

**Status:** Accepted
**Target:** Standard v1.2.0
**Date:** 2026-12-08
**Review window:** 2026-11-29 to 2026-12-08
**Window closed early:** The maintainer closed the review early so that Standard 1.2.0 is released with plugin 3.0.0.
**Accepted by:** @danielbentes
**Tracking issue:** [#162](https://github.com/synaptiai/agent-capability-standard/issues/162)

## Summary

This RFC amends Standard 1.2.0, a Candidate Standard, before its
release. The 1.2.0 text carries the amendments, and they bind. Its review
opened with its pull request on 2026-11-29; a maintainer closed the review
early and accepted it on 2026-12-08, as `spec/GOVERNANCE.md` allows. Three
of its changes tighten rules that 1.2.0 already has:

1. **Manual overrides (§8.4).** Every override names who made it, and is
   refused without an actor identity. A trust model may require that a
   person make it (`overrides.requires_person`). Every override that takes
   effect cites evidence and is recorded first: the anchors and the record
   are no longer optional, and a model that sets `requires_anchors: false`
   or `audit_required: false` is invalid. The members of `overrides` are
   closed.
2. **Profile versions (§5.21.2).** A domain profile's `version` follows
   rules: a new version that changes `trust_weights` or loosens any rule
   raises MAJOR, one that makes any other change with effect (`standard`
   and `ontology` included) raises MINOR, and one that changes only
   informative members raises PATCH.
3. **What grounding shows (§3.1, §5.20).** The text states that a grounded
   output's anchors show that its producer had the evidence it cites, not
   that its claims follow from that evidence, and names the run's trace and
   action records as the account of what was decided and done.

A fourth change loosens a rule that nothing implements: §7.2 (alias
confidence scoring) becomes informative. §7.3 (merge and split rules) keeps
its three constraints as requirements on a host that merges or splits
entity records; RFC-0012 proposes them as checks for Standard 1.3.0.

## Motivation

**Overrides.** §8.4 lets a person or an agent replace a trust score or the
winner of a conflict. The trust model's `overrides` says whether overrides
are allowed, whether they cite anchors and whether they are recorded. It
says nothing about who may override. The Python implementation accepted an
override with no actor identity and recorded its actor as `agent`, which
can be false. With `audit_required: false` an override took effect and left
no record, and a test fixed that behaviour; with `requires_anchors: false`
it took effect citing no evidence. An override is the point at
which a person or an agent sets aside what the trust model computed, so an
override without an attributable record cannot be reviewed or reversed. The
perspective review of Standard 1.2.0 (check HF-102, issue #162) scored this
PARTIAL. Requiring an actor after 1.2.0 is released would break hosts that
rely on the current text, so the requirement is added before the release.

**Profile versions.** §5.21.2 requires a profile to carry a `version` of
the form `MAJOR.MINOR.PATCH` and says nothing about what a change to each
number means. §11.6 says which ontology changes are MAJOR; profiles have
no such rule, although since 1.2.0 their `trust_weights` take effect and
their thresholds and policies raise flags at run time. A host that pins a
profile version cannot tell whether a later version with the same MAJOR is
safe to take. The perspective review (check ORG-201, issue #164) asked for
the rule.

**Grounding.** §3.1 defines a grounded output as one whose anchors cite
evidence its producer had, and §5.20 checks that. Neither says what the
check does not establish. For `explain` in particular, a reader can take
"grounded" to mean that the explanation is faithful to the evidence. RFC-0008
lists per-field support as a non-goal, so the check never established that.
The perspective review (check HF-103, issue #163) asked for the residual
risk to be stated.

**§7.2.** §7.2 says "Alias matching MUST use weighted feature scoring" but
does not say how the weights combine into a score, so no implementation
can be tested against it. Its only artifact,
`schemas/identity_resolution_policy.yaml`, has eight weights that sum to
2.1 on a score range of 0 to 1. No reference layer scores aliases. The
maintainer decided on 2026-11-27 (issue #150, decision 6) that §7.2 is
informative and §7.3 normative and checkable. That decision names no
version. The same day's decision 2 sends identity resolution to 1.3.0 and
gives this RFC only tightenings, so RFC-0012 first proposed the §7.2 change
for 1.3.0. This RFC makes it in 1.2.0 instead; by accepting this RFC the
maintainer chose 1.2.0.

## Goals

- An override that takes effect always names its actor, always cites
  evidence and always leaves an action record written before it takes
  effect.
- A trust model can require a person for every override.
- A profile version number says whether a new version loosens the
  profile or changes its trust weights, and a repository check enforces the
  rule on the shipped profiles.
- The Standard states what grounding establishes and what it does not.
- No section of 1.2.0 states a requirement that no implementation can be
  tested against: §7.2 becomes informative, and §7.3 says who it binds.

## Non-goals

- New features for 1.2.0. Protected paths and allowed capabilities (#168),
  taint marking (#169), loop backoff and run budgets (#170), retention
  (#173) and identity merge and split checks (#150, RFC-0012) are proposals
  for 1.3.0.
- A structured review record for a profile's trust model, to replace
  `trust_model_reviewed` and `trust_model_reviewed_at`. Those members stay
  informative in 1.2.0.
- Checking at run time that an explanation's claims follow from its
  evidence. That needs a faithfulness measure, which issue #163 tracks as a
  benchmark, not as a rule of the Standard.
- Comparing profile versions at load time. One version of a profile
  carries no history, so an executor or a safety layer cannot check the
  rule; it binds whoever publishes a new version.

## Key decisions

### 1) Every override names its actor

An override is refused unless it gives `actor_identity`: an agent identity
of §5.17 (`agent_identity_schema.yaml`), with a non-empty `principal` and a
`kind` of `agent`, `human` or `service`. The record's `actor` is that
`kind` and its `actor_identity` the identity given. 1.2.0 allowed an
override with no identity, and the Python implementation recorded it as
`agent`, a value nobody supplied.

The rule has no switch. A trust model member that turned it off would let
an override be recorded with no one responsible for it, which is what the
change removes.

### 2) A model may require a person

`overrides.requires_person`, a boolean with default false. When true, an
override whose actor's `kind` is not `human` is refused. The shipped
`schemas/authority_trust_model.yaml` sets it to true, so an agent cannot
replace what the shipped trust model computed. A deployment that lets an
agent override sets it to false in its own model.

### 3) The anchors and the record are not optional

Every override that takes effect is recorded as an action record (§6.4)
before it takes effect, and one whose record cannot be written does not
take effect, as 1.2.0 already said under `audit_required: true`. The member
`audit_required` stays: `true` (or absent) restates the rule, and a model
that sets it to `false` is invalid, so an implementation refuses the model
rather than overriding without a record. Refusing makes the conflict
visible to the deployment that wrote `false`; ignoring the member would
silently record what the model said not to record, and warning would leave
the override's record to whoever reads warnings.

The same holds for anchors. Every override cites at least one evidence
anchor for the value it sets. `requires_anchors: true` (or absent) restates
the rule, and a model that sets it to `false` is invalid: an override that
cites nothing cannot be checked against the evidence it replaced.

### 4) The members of `overrides` are closed

`overrides` holds `allow_manual_override`, `requires_anchors`,
`requires_person`, `audit_required` and extension members `x-...`. Another
member, or a value of one of the four that is not a boolean, makes the
model invalid. A misspelt `requires_person` would otherwise turn the person
requirement off without notice. This is the rule §5.20 already applies to a
host's grounding policy.

### 5) The order of the refusals

An implementation checks, in this order, and refuses with the first that
applies: the model's `overrides` is invalid (`invalid_model`); overrides
are off (`overrides_off`); there is no valid actor identity (`no_actor`);
a person is required and the actor is not one (`person_required`); no
anchor is cited (`no_anchor`). The vectors fix the order, so
that two implementations give the same reason for the same override.

### 6) Profile version semantics

A new version of a profile (one with the same `domain`) raises:

- **MAJOR** when it changes `trust_weights` in any way (adds, removes or
  changes a key), or loosens a rule;
- **MINOR** when it changes any other member with effect, or `standard` or
  `ontology`, and loosens nothing;
- **PATCH** when it changes only informative members (`description`,
  `domain_sources`, `workflows`, `trust_model_reviewed`,
  `trust_model_reviewed_at`, `compliance`) or extension members `x-...`.

A change **loosens** a rule when it is one of these: `auto_approve` covers
more levels or is removed; `require_review` or `require_human` covers fewer
levels or is removed; an id leaves `block_autonomous` or
`require_grounding`; a `checkpoint_policy` key is removed or its value
becomes weaker (`always`, `medium_risk`, `high_risk`, `never`, strongest
first); a kind is added to `required_anchor_types` or the member is
removed; `minimum_confidence` is lowered or removed; an entry is added to
`allowed_destinations` or the member is removed. Removing a member removes
each of its parts. The definition is by member, so it can call a change
loosening that another member makes harmless (for example removing a
`checkpoint_policy` key that `*` still covers); the version then rises
more than it had to, never less.

Weights get MAJOR in both directions because §8.3 lets a profile raise a
weight as well as lower it, and either can change which value wins a
conflict. Within one MAJOR version a later version keeps the trust weights
and never loosens an earlier one, so a host that pins a MAJOR version
can take the newest version within it.

`tools/check_profile_versions.py` compares each shipped profile with its
version at the latest release tag and fails when the version does not rise
as these rules require. It runs in CI.

### 7) The scope of grounding

§3.1 and §5.20 each gain a sentence: grounding shows that the producer
had the evidence its anchors cite, not that the output's claims follow from
it, and the run's trace and action records are the account of what the run
decided and did. `spec/SECURITY.md` §1.3 and the `explain` skill say more:
grounding does not show that an explanation describes the reasoning that
produced a decision, and where an explanation differs from the records,
the records are right.

### 8) §7.2 becomes informative; §7.3 says whom it binds

§7.2 takes the text RFC-0012 proposed for 1.3.0: a host that proposes
merges usually scores candidates from features such as the four listed;
the policy file gives one heuristic whose weights are not normalised and
whose thresholds leave scores from 0.4 to 0.6 without an action; a host
chooses its own features, weights and thresholds, and any merge is subject
to §7.3. The policy file's members are unchanged (1.0.0); comments say the
same.

§7.3 keeps its three constraints and states that they bind a host that
merges or splits entity records, that 1.2.0 defines no inputs or outcomes
for checking them, that no reference layer merges or splits, and that
RFC-0012 proposes them as checks for 1.3.0. RFC-0012 no longer carries the
§7.2 change.

This change removes a requirement. Decision 6 for issue #150 made §7.2
informative without naming a version; this RFC does so in 1.2.0, beside
three tightenings, which decision 2 did not foresee. The maintainer accepted
that timing with this RFC.

### 9) Where each rule is implemented

| Rule | Implemented in | Tested by |
|------|----------------|-----------|
| Override actor, person, anchors, record, closed members, refusal order | `grounded_agency/trust.py` (`manual_override`, `TrustModel.from_mapping`); `packages/acs-core/src/trust.ts` (`manualOverride`, `checkOverrides`) | `tests/conformance/trust/override.json`, read by `tests/test_trust.py` and `packages/acs-core/test/trust.test.ts`; `tests/test_audit_records.py` |
| The shipped model's `overrides` | `tools/validate_canonical_schemas.py` | `tests/test_validators.py` |
| Profile versions | `tools/check_profile_versions.py` | `tests/test_validators.py` |
| Grounding scope, §7.2, §7.3 | Text only | None: no rule to test |

The reference validator and executor (the Rust core) perform no manual
override and do not compare profile versions, so no rule of this RFC
applies to them, and the core is unchanged.

## Backward compatibility

1.2.0 was a Candidate Standard when this RFC was accepted and had not been
released, so these changes altered no released version.

- **Overrides.** A host that called the Python `manual_override` without
  `actor_identity` now gets `OverrideRefused` (`no_actor`), and one that
  passed an agent or service identity under the shipped trust model gets
  `person_required`. A trust model with `requires_anchors: false` or
  `audit_required: false`, or with a member of `overrides` that the table
  does not list, is refused when it is loaded. The CHANGELOG's upgrading notes list these. No workflow is
  affected: the workflow DSL has no override.
- **Profile versions.** Every shipped profile already moved from 1.0.0 to
  2.0.0 since the last release, which the rule allows for any change. A
  third-party profile is not checked by any implementation.
- **Grounding and §7.** The grounding paragraphs are informative. Removing
  §7.2's MUST loosens the text; no implementation scored aliases, so
  nothing breaks. §7.3's requirements are unchanged.

## Conformance test updates

- New: `tests/conformance/trust/override.json`, normative for §8.4. Each
  vector gives a model's `overrides`, an override (target, previous value,
  value, actor identity, anchors, time) and either the action record it
  produces or the refusal reason. Every reason has a vector, and so does
  the order of two that apply together.
- `tests/test_trust.py` runs the vectors against `grounded_agency/trust.py`;
  `packages/acs-core/test/trust.test.ts` runs them against the TypeScript
  package.
- `tests/test_audit_records.py`: the test that fixed an override with no
  record now expects the model to be refused.
- §10.3 names the override vectors with the other trust vectors.
- `tests/test_validators.py`: the profile version check, and the
  canonical schema check of `overrides`.

## Alternatives considered

- **Move every change to 1.3.0** (option a of the maintainer's decision 2).
  Requiring an actor on overrides after release would be a breaking change,
  so it would wait for a MAJOR version.
- **A `requires_actor_identity` switch, default true** (issue #162's first
  wording). Rejected: the only effect of setting it false is a record with
  no responsible party.
- **`allowed_actors`, a list of kinds** instead of `requires_person`.
  Rejected for 1.2.0: the case that matters is "only a person", and a list
  can be added in a later MINOR version without changing this one.
- **Keep `audit_required: false` and `requires_anchors: false` with a
  warning at load and a note in `recorded_by`** (issue #162, HF-102-D's
  second option). Rejected: a warning does not stop an unrecorded override
  or one that cites no evidence.
- **Check profile versions at load time.** Not possible: a single version
  carries no history.
- **Leave §7.2 normative until 1.3.0**, as RFC-0012 first proposed and
  as decision 2 places identity resolution. Not proposed here: 1.2.0 would
  be released with a requirement that no implementation can meet in a
  testable way. The maintainer chose the RFC's text.

## Open questions

1. Should a profile's trust model review become a structured record
   (reviewer role, date, stakeholders, notes) with a staleness warning, as
   issue #164 part C asks, in 1.3.0? Tracked in
   [#164](https://github.com/synaptiai/agent-capability-standard/issues/164)
   (part C).
2. Should `requires_person` be settable per domain, through the profile,
   so that a high-risk domain's profile can require a person while the
   deployment's trust model allows agents elsewhere? Tracked in
   [#239](https://github.com/synaptiai/agent-capability-standard/issues/239),
   for Standard 1.3.0.
