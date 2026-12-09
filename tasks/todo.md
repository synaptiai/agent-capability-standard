# Standard Agent Specification interoperability

Branch `claude/gallant-hypatia-wbucn3`. Request: map the Agent Capability
Standard against the Standard Agent Specification v0.2.0
(standardagentspec.org, github.com/standardagents/spec at `faccc8b`), say how
each can improve and how they combine, show a grounded agent built on their
standard, write the integration document, and prepare upstream issues.

- [x] 1. Read both specifications from source: their `content/0.2.0/` and the
      published `@standardagents/spec` types (0.45.10); our STANDARD v1.1.0,
      ontology, RFCs, executor and SDK
- [x] 2. Map by concern (ten concerns). Each mapping read by a citation
      reviewer and an implementability reviewer and reconciled with both;
      then a consistency check across concerns, a coverage check of both
      standards, and one merged, re-verified findings list per standard.
      319 rows, published in `docs/research/analysis/standard_agents_mapping/`
- [x] 3. Design the binding: annotation contract, in-tool enforcement,
      checkpoint and approval records, evidence, workflow hosting
- [x] 4. Reference binding and worked example in TypeScript
      (`examples/standard_agents/`), type-checked against their published
      types and tested against an in-memory thread
- [x] 5. Integration document `docs/integrations/standard_agents.md` with a
      site route; annotation schema under `schemas/interop/`
- [x] 6. Upstream proposals in their house format, product-neutral
      (`tasks/standard-agents-upstream/`). **Not filed:** this session has no
      write access to `standardagents/spec`
- [x] 7. Review: every quotation re-checked mechanically against the source;
      repository validators, site build and tests pass
- [x] 8. Review section below

## Review

**Delivered.**
- `docs/integrations/standard_agents.md`: the mapping in eight tables, how to
  build a grounded agent on Standard Agents today, what it guarantees and
  what it does not, and the changes proposed to each standard.
- `docs/research/analysis/standard_agents_mapping/`: 319 rows in ten files,
  each with references and verbatim quotes from both sides; 83 findings about
  the Standard Agent Specification and 64 about ACS; an index. A test keeps
  them well formed.
- `examples/standard_agents/`: the reference binding (`groundedTool`,
  approval records and endpoints, audit hook, prompt and agent checks) with
  43 tests (80 after round 2), the annotation schema, a generator with `--check`, a CI job.
- `tasks/standard-agents-upstream/`: nine issue texts for `standardagents/spec`.

**Checked.**
- Each of the ten mappings had two independent reviews (citations;
  implementability) and a reconciliation. A consistency check across concerns
  changed the text of 43 rows and the relation of 16; a coverage check of
  every section of both standards added two rows.
- Every quotation in the rows, the findings, the document and the proposals
  is compared mechanically with the source trees (the documents under review
  excluded).
- A separate fact-check of the document and the first six proposals
  confirmed 340 statements and found 6 errors, 18 imprecise statements and 11
  omissions, all corrected. Proposals 07 to 09 were drafted from verified
  findings and each fact-checked adversarially (40 problems found, 39 fixed
  and one judged outside the issue's scope).
- The binding compiles against `@standardagents/spec` 0.45.10 under strict
  TypeScript; its approval digest equals the reference executor's on ten
  vectors (16 after round 2). The mapping changed three of its rules: a rejection cannot be lost
  to a simultaneous approval (a test showed the old code lost it), a call is
  recorded before its tool runs, and a checkpoint is valid for ten minutes at
  most and never outside an execution.
- Python suite, validators, site check, site tests and site build pass.

**Not done.**
- Upstream issues are drafted, not filed: this session has no write access to
  `standardagents/spec`. File 06 first, then 01. Eleven further findings are
  marked as candidates for issues and are not drafted.
- The example has not run in a Standard Agents runtime.
- Found on our side and not fixed here (the full list is
  `findings_agent_capability_standard.yaml`; seven are rated blocker). The
  one code defect among them: `ToolCapabilityMapper.register_mcp_tool`
  accepts a declared risk below the ontology's (`mutate` with `risk="low"`
  needs no checkpoint) and an unknown capability id, against STANDARD §5.2.1.
  Fixed in round 2 (ACS-07).

## Round 3: implement every remaining ACS finding (Standard 1.2.0)

Request: implement and fix all findings; the RFC process must not stop the
changes. Scope: the 38 open findings, what remains of the 14 partly fixed
ones, and the 7 proposed in RFC-0005 (59, plus ACS-07's binding profile).

Approach, following the 1.1.0 precedent (a draft Standard text and the RFCs
that accept it, implemented in the same change):
- `spec/STANDARD-v1.2.0.md` (MINOR): every change backward compatible; a
  change that would break a valid 1.1 workflow is phased in as a warning.
- Ontology 2.2.0 and the canonical schemas: additive only.
- RFC-0005 and RFC-0006 to RFC-0010 record the decisions (Accepted, by the
  maintainer's instruction), with the sections GOVERNANCE requires.
- The reference validator, executor, Python SDK, TypeScript binding and hooks
  implement each rule, with conformance fixtures.

Workstreams:
- [x] S1 Tool-calling hosts and the hook layer (RFC-0005): ACS-01, 02, 03,
      07, 08, 36, 38, 39, 41, 55, 57
- [x] S2a Approval, deferral and run identity (RFC-0006): ACS-10, 11, 12,
      13, 35, 44
- [x] S2b Host protocol and executor conformance (RFC-0006): ACS-14, 15, 20,
      30, 31, 32, 33, 34, 37, 45, 62
- [x] S3 Validator, delegation and catalogs (RFC-0007): ACS-04, 09, 16, 17,
      24, 29, 46, 47, 49, 50, 54
- [x] S4 Evidence, grounding and secrets (RFC-0008): ACS-06, 21, 22, 23, 40,
      51, 53, 58
- [x] S5 Checkpoint, rollback, send and memory (RFC-0009): ACS-18, 19, 26,
      27, 48, 52
- [x] S6 Profiles, trust, versioning, schema dialect and packaging
      (RFC-0010): ACS-05, 25, 28, 42, 56, 59, 64

Phases:
- [x] 1. Design: one design per workstream, an adversarial review, a
      revision; then a cross-stream consistency pass that fixes shared shapes
      and allocates the new diagnostic codes
- [x] 2. Foundation: STANDARD-v1.2.0.md base, ontology and canonical schema
      deltas, new codes, version lines, validator support for 1.2
- [x] 3. Implementation: S1, S3, S5, S6 in parallel worktrees; S2a, S2b, S4
      in one chain (they share the executor); merge
- [x] 4. Verification: every CI check, site checks, adversarial review of the
      whole change, fixes
- [x] 5. Findings file, CHANGELOG, Appendix D, RFC statuses

**Round 3 review.**

*Done.* Standard 1.2.0 (Candidate) and ontology 2.2.0, with RFC-0005 to
RFC-0010 Accepted by the maintainer's instruction (RFC-0002 stays a Draft).
The seven workstreams (designs in `tasks/standard-1.2/designs/`, records in
`tasks/standard-1.2/progress/`) were each implemented, reviewed twice and
fixed, then merged in order; a finishing step gave the Python adapter the
output-contract row so that both reference layers claim class SL. All 64 ACS
findings are `fixed`, each resolution naming what implements it (the counts
in `index.yaml`, the integration guide and the CHANGELOG say so). Phase 4
reviewed the whole change by area: 59 issues in round 1 (34 in the
Standard text, findings, site and documents; 2 in the Rust core; 20 in the
SDK, hooks and skills, 19 of them distinct and 18 real, one, the `header`
keyword, already documented; 3 in the TypeScript package): every real one
fixed, with a test where code changed, and the other recorded with its
evidence (`progress/PHASE4.md`). Phase 5 merged
the streams' CHANGELOG entries into one [Unreleased] entry (an intro,
Upgrading grouped by component and naming every behaviour change, then
Added, Changed and Fixed; checked mechanically that no entry's text was
lost), completed Appendix D (§11.7's two JSON Schemas), rewrote the
integration guide's ACS section (accepted, what stays open) and its stale
"no JavaScript build" rows, added "What Standard 1.2.0 Adds" to the README
and corrected its skill counts, and corrected two resolutions (ACS-01's call
fixture count, 30; ACS-49's last sentence, which named an optional
follow-up as if it were pending).

*Follow-ups of the round* (scratch list, each checked): the CLAUDE.md hooks
bullet, the adapter's output-contract row, the `index.yaml` counts, the
§10.3 digest-vectors slot, chrono, `agents` below 1.2 as W616 (RFC-0010 and
S6's resolution) and `identity_error`'s version argument were done. The
timing test `edge_checks_scale_linearly` was not only load: the validator
took twice main's time (3.0 s against 1.5 s in debug, 1.7x margin to its
5 s bound) because every step deep-copied its capability's resolved output
schema into the scope, and ontology 2.2.0 made those schemas about four
times larger (callgrind, both trees). The scope now borrows the schemas
from the context (`core/src/validate/{mod,exprs,bindings,recovery}.rs`):
1.75 s, every timing test within 0.25 s of main's. The npm audit advisory
(astro 7.4.5, moderate) is in `site/package-lock.json` unchanged from
main, and concerns `@astrojs/node`'s image endpoint, which the static site
does not use: not ours, not fixed here. The figure-gap run in §5.14 that sat
at 1799.98px was restructured by 09a0574 (1644px); the page's longest
enforced run is now 1795px, and seven others are within 40px of the 1800px
limit, by construction (figures were added until each run fit). The sweep
here measures exactly as CI does: Playwright 1.64.1's headless shell 1248
gives, on a page this phase did not touch, the same runs to the pixel as
CI's last Site run on main (4178, 2045, 3369 and 2906px on
/rfcs/proposals/oasf-safety-extensions/). So no rendering difference
separates CI from a local sweep, and an edit that lengthens one of those
runs fails both; giving each several lines of margin needs new figures in
eight sections, a design task left open.

*Checked.* See `progress/PHASE4.md` for each area's checks. Phase 5, on
the final tree: Rust as CI runs it (fmt; clippy plain, `python` and `wasm`;
`cargo test --locked`, 257 unit tests and the integration tests; the
WebAssembly interface tests; MSRV 1.88 `check`); the extension rebuilt;
every `tools/validate_*.py`, `validate_workflows.py --strict` and every
domain catalog and example `--strict`; the generators' `--check`
(`sync_skill_schemas`, `gen_runtime_fixtures` 353, `gen_call_fixtures` 33
and 30, `gen_trigger_vectors`, `gen_standard_agents_binding`,
`gen_capability_json_schemas`); `pytest tests/` (4498 passed, 18 skipped),
`benchmarks/tests/` (69) and `scripts/run_conformance.py`; the TypeScript
package rebuilt with its WebAssembly core (1817 tests) and the binding (191
passed, 2 skipped); the site's check, tests (1172) and build, axe and the
figure-gap sweep (CI's headless shell) on the five pages this phase changed
(/spec/1.2.0/, /start/overview/, /guides/standard-agents/,
/community/release-notes/, /community/roadmap/): no violations, no
enforced run over 1800px (/start/overview/ 1503px).

*Not done.* Versions change only at a release: `plugin.json` stays 2.0.0
(the release that carries this is 3.0.0), `pyproject.toml` and
`grounded_agency.__version__` 0.1.0, and Standard 1.2.0 stays a Candidate
dated unreleased in the ROADMAP. `@synaptiai/acs-core` is not on npm until
the repository enables publishing. SA 0.2.0 does not say that definition
code may load WebAssembly, so no ACS workflow has run inside an SA thread,
and the binding has still not run in an SA runtime. Outside the findings:
`examples/digital_twin_sync_loop.workflow_catalog.yaml` still copies three
reference workflows, which a qualified invoke could replace once the
reference catalog (1.1.0) carries a manifest. The RFCs' open questions
stay open for later versions, among them RFC-0007's dependencies between
catalogs (question 1) and a `name:tag` whose tag starts with a letter and
holds a digit (question 8).

## Security review loop on the safety layers (after round 3)

*What.* An adversarial loop on the layers that must fail closed (the
plugin's hooks, the skills' command hooks, the Python Bash classifier and
adapter, the TypeScript binding, the redactors). Each round: six finders
with distinct lenses, a deduplication against every finding seen before, an
independent verifier per finding that tried to refute it by reproducing it
on a clean copy, then fix batches (root cause, every implementation sharing
the rule, a test that fails on the old code). Rounds 1 to 5 covered all of
these layers and were to stop after two rounds in a row with nothing new of
medium severity or worse, or after five rounds. From round 6, rounds run
per layer group as open pull requests land, and convergence is counted per
group (decision 23 (b)). Every defect, fix and test is recorded in
`progress/SECURITY-LOOP.md`.

| Round | Reported | New | Confirmed | High | Medium | Low |
|---|---|---|---|---|---|---|
| 1 | 47 | 47 | 37 | 1 | 30 | 6 |
| 2 | 32 | 26 | 25 | 4 | 17 | 4 |
| 3 | 28 | 22 | 20 | 2 | 15 | 3 |
| 4 | 32 | 26 | 24 | 2 | 18 | 4 |
| 5 | 28 | 26 | 24 | 0 | 21 | 3 |
| 6 | 7 | 6 | 4 | 0 | 3 | 1 |
| 7 | 6 | 6 | 2 | 0 | 1 | 1 |
| 8 | 6 | 6 | 4 | 0 | 3 | 1 |
| 9 | 11 | 11 | 11 | 0 | 6 | 5 |
| 10 | 15 | 15 | 14 | 0 | 7 | 7 |
| 11 | 18 | 18 | 17 | 0 | 5 | 12 |
| 12 | 11 | 10 | 10 | 0 | 1 | 9 |
| **All** | 241 | 219 | 192 | 9 | 127 | 56 |

All 192 are fixed, each with a test that fails on the code before the
fix (round 9's #3, #10 and #11 after the maintainer's decisions of 3
December 2026; round 10's #1, round 11's #2, #12 and #13 and round 12's
#8 and #9 after the decisions of 4 December 2026).
Rounds 1 to 5 and 9 to 12 had an independent verifier per finding; rounds 6 to 8 had
one reviewer, who reproduced each finding.

*Not converged.* Rounds 1 to 5 stopped at the five-round cap, not because
they ran dry. Each of them confirmed about 20 medium defects, mostly in
reading shell text the way bash or zsh reads it: quoting, expansions,
locales, program lookup and the programs' own configuration files. Round 5
was the first with no high defect after verification. Round 6 (#142) is the
first per-group round: it covered only the Standard Agents binding and the
TypeScript package, one reviewer ran its six lenses and reproduced each
finding with a test, in place of six finders and a verifier per finding,
and it confirmed 3 medium defects and 1 low, so that group has not
converged either. Round 7 covered the redactors (Python, TypeScript and the
shell scan at #222's head) and confirmed 1 medium defect and 1 low; round 8
covered the Python adapter's sandbox boundary, the records' deny rules, and
the paths the hooks write against those rules, and confirmed 3 medium
defects and 1 low. Rounds 6 to 8 used the same reduced method (one
reviewer, a reproducing test per finding), and do not count toward
convergence (the maintainer's rule of 30 November 2026). Round 9 ran the
full method (six finders, one independent verifier per finding) on every
layer outside shell reading at a09b5db0 and confirmed 6 medium defects
and 5 low; round 10 ran it again at 6a4bd0ae and confirmed 7 medium
defects and 7 low, round 11 at dc2372ce confirmed 5 medium and 12
low, and round 12 at 80f1cdb0 confirmed 1 medium and 9 low, so those
layers have not converged. Round 12 was the last full-method round the
decision of 4 December 2026 allowed: its defects are fixed, and release
3.0.0 is tagged with the statement that the review has not converged. The pattern of rounds 1 to 5 says the
text-reading layers (the hooks and the Bash classifier) will keep yielding
edge cases. The structural answer is to classify fewer forms: refuse or
take the worst case for anything outside a small grammar, rather than model
more of bash. That is a design task, left open.

*Checked.* After the last batch, every step of every job in `ci.yml` and
`site.yml`, from a clean state with the extension rebuilt (Rust 1.99.1):
- **Rust:** fmt; clippy plain, `python` and `wasm`; `cargo test --locked`;
  the wasm tests; MSRV 1.88 `check`.
- **CEL differential** (Go 1.26.0) and **lint** (ruff, mypy).
- **Python:** `pytest tests/` on 3.14 and 3.15b4 (8296 passed, 19 skipped
  each); benchmarks; conformance.
- **TypeScript:** the package (2169 tests) and the binding (293 passed, 2
  skipped).
- **Site:** check, test (1173) and build; axe with no violations; the
  figure-gap sweep with CI's headless shell, nothing over 1800px.

Two steps failed at first and were fixed: a 1 s evidence-store timing test
(the redactor now remembers short clean texts, 9912af4) and two figure
gaps (the SDK guide and the audit skill's page, cbf19b9).

*Push protection.* The first push of the merge was refused because three
made-up tokens in the secrets vectors were in a provider's own format. The
loop's unpushed commits were rewritten with those tokens' raw text escaped:
every changed file decodes to the same JSON in each commit. A test now
keeps such shapes out of the raw files; the lesson is in `lessons.md`.

*Not done.* The medium-severity stream above. Proposals for a smaller
shell grammar are not written.

## Pull request #132: code scanning, the newer runner, PVC review

*Done.*
- **Code scanning:** each alert was fixed where it stood.
  - Site: tag and comment stripping on built HTML now uses indexOf
    scanners (`site/test/html-text.ts`, `withoutComments` in
    `runs.test.ts`). Incomplete escaping was fixed in
    `site/src/data/versions.ts` and `site/test/data.test.ts`. Eight of
    these alerts were on lines already on main.
  - Python tests: a URL substring check became a comparison with the
    whole command as the layer keeps it; six asserts with side effects
    were split; implicit string joins were made explicit.
  - Rust tests: a per-run random snapshot key replaces the hard-coded
    ones.
- **The newer CI runner** (bash 5.3, jq 1.8, and a larger C stack, on which
  Python's json decoder returns 100 000-deep lists instead of raising
  RecursionError) failed 9 Python tests. The fixes:
  - A line or file that parses to anything but what its reader writes is
    read as one that does not parse: the checkpoint archive, the
    idempotency log, snapshot manifests and memory rows.
  - The jq depth test follows the installed jq.
  - The hooks' brace readers give the union of the words of bash 5.2 and
    of two candidate bash 5.3 readings (5.3a and 5.3c). The 5.3 rule was
    inferred from one word seen on the runner, without bash 5.3's source.
    `test_the_installed_bash_reads_as_one_reading` checks that the bash on
    `PATH` gives one of them.
  - Separately, as a precaution, the log hook digests only input that
    parses again as JSON.
  - The fix then failed mypy, which had not been run (lesson added), and
    code scanning flagged two adjacent bytes literals. Both are fixed.
- **PVC review:** `docs/reviews/pvc/2026-11-24_standard-1-2-0.pvc.yaml`
  holds 15 perspective checks, all PARTIAL, and 58 actions (33 P1,
  25 P2).

*Open after this pull request.* This list gathers the "Not done"
paragraphs above, the progress records, the open questions in the
findings file and the PVC review, checked against the tree.
1. **Upstream issues.**
   - Done: the quoted passages were checked against upstream `f462a67` on
     2026-11-27 (#139); the eleven candidate findings are in texts 01, 02
     and the new 10 to 12, and 20 of SA-Q01 to SA-Q30 name the text that
     asks them (#140).
   - Done: the twelve texts were filed in `standardagents/spec` on
     2026-11-30 as #58 to #69, after a re-check against upstream `f462a67`
     that day; their links into this repository point at `907314f`, and the
     folder's README and the integration guide link each issue.
   - Decided (2026-11-30): SA-Q05, Q08, Q15, Q17, Q18, Q19, Q23, Q27, Q28
     and Q30 are asked together in one clarifications issue, grouped by
     topic, after the maintainers first respond to #58 to #69 upstream.
     Drop from it any question their answers settle.
2. **Release 3.0.0.** Decided on 3 December 2026; the plan is in
   "Release 3.0.0" below.
3. **ACS-Q10** (attendance of a thread no trigger started): answered as
   guidance in the two guides and the findings file (#152). Open: whether
   the rule (attended when a person can answer within the request's
   `expires`) becomes a requirement, a candidate for a 1.3 RFC alongside
   the RFC questions of #151.
4. **npm:** a tag `acs-core-v0.1.0` on main, with `NPM_PUBLISH_ENABLED` and
   `NPM_TOKEN` set; otherwise the job is a dry run. Planned in
   "Release 3.0.0" below. The site's deploy has
   the same kind of gate (`SITE_DEPLOY_ENABLED` and the Cloudflare
   secrets).
5. **The binding** has not run in a Standard Agents runtime.
6. **Safety layers.**
   - The medium stream and the smaller shell grammar (design not written).
   - The plugin hooks do not claim class SL; their host gaps are in
     SECURITY.md §5.5.
   - Audit-log integrity needs a witness kept out of the agent's reach
     (`verify_audit_log.py --witness`), which a deployment must set up.
7. **The PVC review's actions:** 33 P1 and 25 P2.
8. **Standard 1.2.0 §7.3:** no reference layer merges or splits entities.
   §7.2 is informative under RFC-0013, and §7.3 binds a host that merges or
   splits entity records; SECURITY.md §1.4 says the same (PVC action
   ASSUR-601-D). RFC-0012, a Draft for Standard 1.3.0, proposes §7.3 as
   checks with vectors.
9. **Smaller items.**
   - The margins of the figure-gap runs.
   - The three workflows the digital-twin example copies.
   - The 319-row mapping: done. The rows stay a 1.1.0 record, and each concern file lists the rows Standard 1.2.0 changes (#154).
   - Default redaction leaves an S3 presigned URL's `X-Amz-Signature`.
10. **The open questions of RFC-0001 to RFC-0010 (#151).** Decided on
    3 December 2026; the decisions are in
    `docs/reviews/2026-11-27_rfc-open-questions.md`, and each RFC's "Open
    questions" section marks its questions.
    - [ ] Record the decisions in the RFCs and the table, and file the new
          issues (#151).
    - RFCs to write for Standard 1.3.0, by working name: runs and
      triggers; audit records; checkpoint and send; delegation and
      inquiry; evidence and grounding; taint marking (#169); retention
      (#173).
    - For Standard 2.0.0: ten questions, listed in the table.
    - New issues: #243 (RFC-0005 Q6), #244 (RFC-0006 A5), #245 (RFC-0006
      B5 and RFC-0007 Q4), #246 (RFC-0008 Q7), #247 (RFC-0010 Q3), #248
      (RFC-0010 Q4), #249 (RFC-0010 Q5).
    - RFC-0002 is still a Draft; its tracking issue is #250, which records
      the answer it intends to take for each of its six questions.

## Release 3.0.0

*Decisions (3 December 2026).*
- Before the tag, full-method security rounds ran on the non-shell layers
  of #142 (six finders, one verifier per finding), rounds 9 to 12, the
  last the decision of 4 December 2026 allowed. Round 12 confirmed a
  medium defect, so the review has not converged; its defects are fixed,
  and the release is tagged with that statement (`spec/SECURITY.md`
  §5.5).
- Versions: plugin 3.0.0, Python package 0.2.0, npm package 0.1.0.
- PyPI: `grounded-agency` under the PyPI organization `synapti`, by
  trusted publishing (environment `pypi`). Wheels for Linux x86_64 and
  aarch64 and macOS x86_64 and arm64, and an sdist. The wheel carries the
  ontology, schemas, profiles and workflow catalogs, not the skills. CI
  builds the wheels and smoke-tests them. `release.yml` publishes them on
  the `v3.0.0` tag, after the wheels pass and after the GitHub Release is
  created, with no gate.
- npm: the tag `acs-core-v0.1.0` on the `v3.0.0` commit. The first run is
  a dry run; the maintainer then adds `NPM_TOKEN` and
  `NPM_PUBLISH_ENABLED`, and the run is repeated.
- Marketplace: a pull request in `synaptiai/synapti-marketplace` that pins
  the `v3.0.0` commit.
- Issues: every open issue is triaged before the tag. At release, #77 and
  #56 are closed and #83 and #113 get a comment.

*Decision (8 December 2026).*
- RFC-0013 is accepted on 8 December 2026, before its 14-day window ends:
  the maintainer closed the review early so that Standard 1.2.0 is
  released with plugin 3.0.0. `spec/GOVERNANCE.md` lets a maintainer
  close an RFC's window early, and the RFC's header records the reason
  (`**Window closed early:**`); `tools/validate_rfcs.py` checks it. The
  maintainer's approval of the acceptance pull request is the acceptance.
  The release follows the acceptance.

*Phase A (now).*
- [x] #240: the install documentation says where the packages will be
      published, RFC-0013's open questions link #164 and #239, and this
      plan.
- [x] #241: the wheels pull request.
- [x] Security rounds, from round 9, until two rounds in a row confirm
      nothing of medium severity or higher, or until round 12. Rounds 9
      to 12 ran; each confirmed medium defects, so the review ended at
      round 12 without converging.
- [x] Triage of all open issues: none blocked the release
      (8 December 2026).

*Maintainer setup before the tag.*
- [x] GitHub environment `pypi`. It exists and allows only the tags
      `v*` (8 December 2026). Release by pushing the annotated tag
      `v3.0.0`: a run started by hand runs on `main`, which the
      environment refuses, so its PyPI upload would fail after the tag
      and the GitHub Release exist. To release by hand, add `main` to the
      environment first.
- [x] PyPI pending trusted publisher in the organization `synapti`:
      project `grounded-agency`, owner `synaptiai`, repository
      `agent-capability-standard`, workflow `release.yml`, environment
      `pypi`.
- [ ] npm token ready. Open: the repository has no `NPM_TOKEN`, and
      `NPM_PUBLISH_ENABLED` is `false` (9 December 2026), so the npm
      workflow does a dry run; `@synaptiai/acs-core` is not on npm.
      Publishing waits until the maintainer can sign in to npm: add the
      token, set the variable to `true`, then rerun the workflow for
      `acs-core-v0.1.0`. The release notes say npm receives 0.1.0 from the
      tag `acs-core-v0.1.0` once publishing is enabled.

*Phase B (8 December 2026).*
- [x] Accept RFC-0013: accepted on 8 December 2026, the window closed
      early by the maintainer's decision.

*Phase C (release day).*
- [x] Release pull request (#257):
  - [x] plugin 3.0.0 and Python package 0.2.0 (`plugin.json`,
        `pyproject.toml`, `__version__`);
  - [x] the roadmap;
  - [x] both `CITATION.cff` files;
  - [x] the 17 compliance headers to "Agent Capability Standard 1.2.0,
        plugin 3.0.0" (count them with
        `git grep -n 'Agent Capability Standard v2' -- docs/compliance`);
  - [x] Standard 1.2.0's status to Standard and 1.1.0's to Supported, as
        spec/GOVERNANCE.md says;
  - [x] dated changelog sections (`[Unreleased]` becomes `[v3.0.0]`,
        which `release.yml` requires); the release notes warn about the
        hooks' behaviour changes and the 1.1 runs that end differently
        (two F503 fixtures, an approved step that fails, a version-1
        restore), which are already in Upgrading;
  - [x] the README badges;
  - [x] delete the "not yet published" clauses and their "until then"
        sentences in the install documentation and the CHANGELOG entry
        (`git grep -n "not yet published" -- '*.md' ':!tasks'`).
- [x] Tag `v3.0.0`: GitHub Release published on 9 December 2026.
- [x] Install `grounded-agency` 0.2.0 from PyPI and check it.
- [ ] npm: dry run, token, publish, then install and check. The dry
      run passed; the rest waits for the token (#138).
- [x] Marketplace pull request (synaptiai/synapti-marketplace#386).
- [x] Close #77 and #56; comment on #83 (it stays open for Go and Java)
      and #113.
- [x] Check the live site: plugin 3.0.0 and Standard 1.2.0
      (9 December 2026).

## Round 2: fix our side, pull request, merge

Request: fix the issues identified on our end, file the upstream issues, open
the pull request, review and fix, merge.

Scope decision. Standard 1.1.0 is released, and GOVERNANCE routes normative
changes through an RFC. So this round changes no normative requirement: it
fixes implementation defects and inconsistencies, adds informative material
(fixtures, renderings, guides), and puts the normative gaps a binding needs
into a Draft RFC for Standard 1.2.0. Every finding gets a status in the
published findings file: fixed, proposed (RFC) or open.

- [x] A. Python SDK: mapper fails closed and cannot weaken ontology flags;
      the adapter asks for the approval the ontology requires; deny reasons
      carry the diagnostic code; tool input in anchors is opt-in (ACS-07, 03,
      08, 23)
- [x] B. Hooks and skills: blocking exit code in skill command hooks and in
      SECURITY.md; audit hook logs every tool call with a digest, not the
      arguments (ACS-36, 55, 23, 08)
- [x] C. Interop data: `schemas/interop/standard_agents_mapping.yaml`; one
      version table; OASF files name the two versions (ACS-43, 25)
- [x] D. Documentation: profiles are informative and the compliance documents
      say so; trace kinds listed and tested; delegation mapped to a host;
      modality guide and glossary (ACS-05, 59, 60, 61, 62, 63)
- [x] E. Conformance vectors: approval digests and trust scores, language
      neutral, with a reference function (ACS-10, 11, 56)
- [x] F. Strict JSON Schema 2020-12 rendering of the ontology's contracts,
      generated and checked in CI (ACS-28)
- [x] G. RFC-0005 (Draft): tool-calling hosts. Safety layer over tool calls,
      checkpoint lifetime, approval for a call, tool binding record, evidence
      anchor item (ACS-01, 02, 03, 06, 08, 38, 39, 41, 57)
- [x] H. Upstream issues: re-verify against their latest commit; a script
      that files them in order (this session cannot write to their repository)
- [x] I. Pull request, review of the whole diff, fixes, CI green, merge

**Round 2 review.** Three reviewers on a clean merge of the branch with main
(CI and tests; documents against code; behaviour and security), each
reporting only what it reproduced. Found and fixed:
- The SDK's Bash classifier read only the first word of each `&&`/`||`/`;`
  part: `env rm`, `ls | sh`, `ls & rm`, `>file` and `find -delete` passed as
  read-only. It now reads the line with shell quoting and checks every
  command; `sed`, `awk` and `env` left the allow-list.
- The plugin checkpoint hook exited 5 (non-blocking) on a marker that was not
  a JSON object; it now fails closed on any error.
- The binding accepted approvals after the deadline, extending the window.
- With a permission prompt tool, a denied call kept the checkpoint reserved.
- persist's path block (`//`, `..`), send's address match (case, false
  positives), the verifier's line splitting.
- The figure-gap sweep failed on the SDK guide and the domains index: two
  diagrams added, a third moved, the profile-status section tightened and
  moved.
- Documentation drift: the audit skill's procedure, the hooks README, mapping
  rows and finding resolutions, W602 wording, AGENTS.md, a version literal in
  a binding test, CHANGELOG upgrading notes.

Checks: Python 2222 passed, mypy and ruff (CI paths) clean, all validators
and generator checks pass, the binding's 80 tests pass, the site builds and
its checks pass on the changed pages.

# Issue #120: documentation site

Epic: https://github.com/synaptiai/agent-capability-standard/issues/120

- [x] 0. Spike: confirm the build approach works on real content (phases 2 to 6 build every page from the repository's own content)
- [x] 1. Fix stale public content (branch `fix/issue-120-stale-docs`, merged to main in #121)
- [x] 2. Scaffold and data loading: Astro project in `site/`, loaders for the ontology, workflows, profiles and versions, and a route table of 166 pages
- [x] 3. Markdown rendering and prose pages: one Markdown pipeline whose link and anchor checks fail the build; heading ids match GitHub's
- [x] 4. Generated reference pages: capability, layer, workflow, domain, edge type, diagnostics, schemas, RFC and citation pages from the repository data
- [x] 5. Original pixel design system: tokens with a contrast check, pixel glyphs, page shell; display font Jersey 10
- [x] 6. Home page, Markdown copies, llms.txt and search: a Markdown copy of every page, llms.txt, llms-full.txt, sitemap and Pagefind search
- [x] 7. Post-build checks and CI: `scripts/check-dist.mjs` runs last in `npm run build`; `.github/workflows/site.yml` builds pushes and pull requests to main and deploys main once `SITE_DEPLOY_ENABLED` is true. The site check passed on its first pull request run (#122)
- [x] 8. Launch: the site is live at https://acs.synapti.ai (Pages project `acs-docs`, deployed from `main` by the site workflow; `production` environment limited to `main`). `pyproject.toml`, `plugin.json`, the README, the contributor guide and the repository homepage point at it

# Issue #114 — orchestration extensions + validator/engine unification

Branch: `claude/gifted-albattani-qwnlo3`. Base: `9e2f65b`.

Source analysis: 9 investigators + 9 adversarial verifiers + synthesis +
completeness critic (workflow run `wf_b4bf993c-1bd`). Decisions below were
agreed with the maintainer in the interview; each records the option chosen.

## Agreed decisions

| # | Question | Decision |
|---|----------|----------|
| D-scope | What this branch delivers | Everything: tooling unification, safety fixes, RFC-0003, E1–E6 |
| D-rfc | RFC-0003 status | **Accepted**, target **Standard v1.1.0** (MINOR) |
| D-mech | Extension mechanism (issue Q1) | Optional DSL fields + monotonic-restriction rule + must-understand `workflow_extensions.requires` |
| D-appr | Step-level `requires_approval: false` downgrades | Bug: **warn** (W-code), fix catalog + fixtures |
| D-prec | `precedes` | Ordering-only when both present; add `soft_requires` constrain→{execute,mutate,send} (plan→ soft edges dropped after review: any-of let a plan replace the policy check); pre-flight checks use `constrain` (early `verify` stays V102) |
| D-conf | `conflicts_with` | Concurrency exclusion (same `parallel_group`), de-duplicated |
| D-audit | audit mutation override | Ontology node field `mutation_overridable: true` (audit only) |
| D-arch | Validator vs engine | **CLI wraps the engine**: one implementation in `grounded_agency/workflows/` |
| D-norm | Normative artifact | STANDARD §5 normative; omitted safety flags **inherit** the ontology value; JSON schema relaxed to §5 |
| D-warn | Warnings | `severity` on structured errors + W6xx codes; `--strict` promotes warnings |
| D-dur | Durations | Dual grammar: shorthand `^\d+(ms|s|m|h|d)$` or ISO-8601 dayTime subset |
| D-E1 | Durable wait | `wait` block on `receive` (and `synchronize` with ≥2 agents) |
| D-E2 | Agent reference / Q2 | Split: delegate hints + `effective` attestation + `accept_from` now; identity later |
| D-E3 | Approval | Structured, fail-closed `approval` block |
| D-E4 | Verdict quorum | `quorum` on `constrain`, typed verdicts |
| D-E5 | Escalation | `recovery.on_exhausted` → invoke step; `action: escalate`; goto_step resolution |
| D-E6 | Triggers | `triggers[]` list |
| D-decl | Declaration | `workflow_extensions.requires` + optional `spec_version` |
| D-del | Delivery | One branch, staged commits, no PR; draft (not post) Q3 issue + #114 reply |
| D-E5h | Escalation target in normal flow | Step flag `handler: true` (invoke only; skipped in sequence; terminal) |
| D-clar | clarify_intent send downgrade | Replace checkpoint+send with inquire → receive |
| D-tz | Timezone validation | Add `tzdata` dependency (pyproject + constraints) |
| D-vend | 17 vendored catalog copies | Regenerate via `sync_skill_schemas.py` + drift check |
| D-rev | E4 reviewer identification | Explicit `quorum.reviewers: [store_as]` |
| D-unk | Unknown keys | W604 UNKNOWN_FIELD + did-you-mean; `x-` keys exempt |
| D-lang | Core language | **Rust + PyO3**, maturin mixed project (`core/` → `grounded_agency._core`), no Python fallback |
| D-yaml | YAML parsing | Core parses YAML too (saphyr, YAML 1.2), ports safe_yaml guards + alias limit; PyYAML parity test |
| D-exec | Runtime scope | **Full executor in the core**, sans-IO state machine (`next(now)` → Action, `submit(result, now)`) |
| D-fm | When a failure mode fires | `on_error` code match or new optional `when` expression; `condition` stays prose |
| D-expr | Expression grammar | Pending: CEL vs minimal ACS grammar evaluation (workflow `wf_3087ac31-67f`) |

## Stages (one commit each, validated before commit)

Re-planned after D-lang (Rust core): the validator and executor move into
`core/`; the contract is `tasks/design-114.md`.

- [x] S1 Rust core crate, hardened YAML 1.2 loader (saphyr), maturin
      packaging, PyYAML parity test, CI job.
- [x] S2 Validator ported to the core (inference, `$ref`, consumer checks, L4
      patches) with the error-code fixes; CLI is a thin wrapper; differential
      against the Python validator over every fixture and catalog.
- [x] S3 Expression grammar B (CEL-compatible), gate `phase`, L3 expression
      checks, conformance fixtures, cel-go differential in CI.
- [x] S4 Edge + flag semantics: `precedes` ordering-only (V102), `conflicts_with`
      concurrency (F504), `soft_requires` any-of presence (W601) with the
      re-oriented edges, flag inheritance + downgrade warnings (W602),
      `mutation_overridable`, unknown fields (W604), spec version (W605/V109);
      catalog/fixture data fixes; JSON schema relaxed to §5; new conformance
      fixtures and warning assertions; `WorkflowEngine` façade over the core
      (`_core.Validator`); checkpoint reservation race fix; vendored catalogs
      regenerated by `sync_skill_schemas.py` with a `--check` drift gate.
      Review round (3 reviewers, ~35 findings): concurrency-aware edges,
      linear edge checks, bounded hints, holder-keyed checkpoint
      reservations with a PostToolUseFailure release, PreToolUse deny in the
      SDK's format, engine/file-validator parity, stale-source detection.
- [x] S5 Extensions E1–E6 static validation (durations, cron/tz, triggers,
      recovery/handlers, wait, approval, delegation, quorum,
      `workflow_extensions.requires`/V106).
  - [x] S5a Declarations (SPECIFIED vs IMPLEMENTED, V106, malformed
        cascades), durations, 5-field cron (Vixie day semantics), IANA time
        zones, triggers@1, W614. Review: overflow-safe durations and cron
        steps, `*/n` semantics, source kinds resolved from the event schema.
  - [x] S5b recovery@1: `on_error`, store_as targets (W603 legacy), loops,
        escalation, handlers, `_recovery` context, W609/W613, invoke W607 /
        V105 / V107, F501. Review (11 findings): handlers only on valid
        flags and never targeted by handlers (V107), no scope copies per
        handler, linear injected context and SCC cycle check, escalations
        take no loop fields, recovery/inject_context shapes, V104 in list
        order, handler prerequisites checked at the targeter, group mates
        maybe-absent in handlers; JSON schema tightened to match.
  - [x] S5c wait@1 and approval@1: hosts, strict timeouts, liveness
        windows, W608 (checkpoint before a wait, concurrency-aware, own
        waits, handlers), approval structure, W606, world_state 1.1.0
        ActionRecord statuses and approval record. Review (11 findings):
        W608 for waits sharing the checkpoint's group, timeout checked for
        malformed waits, no duplicate timeout diagnostics, saturating
        liveness window, references required in correlate/shows/recheck,
        W606 not repeated for malformed approvals, doc fixes.
  - [x] S5d delegation@1 and quorum@1: ontology inputs and outputs
        (`fresh_context`, `model_family`, `role`, `effective`,
        `accept_from`, `sender`, `tally`), review_verdict_schema, V106 for
        undeclared hints, quorum structure, reviewers as earlier distinct
        delegates, transitive independence check (F504). Review: context
        injected by recovery loops counts as a read; the walk is one cached
        reverse pass per distinct forbidden set (cycle-safe); duplicate
        reviewers and malformed lists reported once; fixtures fail for one
        reason each; migration note for the new delegation inputs.
- [x] S6 Sans-IO executor in the core (`core/src/exec/`: step algorithm,
      program, runtime quorum, RFC 8785 canonical JSON, snapshots with
      SHA-256/HMAC), `_core.Run`, Python driver (`WorkflowRunner`, `Host`),
      53 runtime fixtures run by cargo (with a snapshot/restore replay that
      compares every action as canonical JSON) and pytest; guide
      `docs/guides/RUNNING_WORKFLOWS.md`. Review (15 findings): implicit
      after-gates, quorums count only reviewers that ran (with the inputs
      they ran with), RFC 8785 number ties (`ryu-js`), I-JSON inputs and
      capped times, step-ordered `steps_executed`, polling instead of
      spinning in the driver, structural checks on restore and signed
      snapshots need their key, re-asks show the change, approval before
      checkpoint consumption, nested rollback failures reach the parent,
      `max_loops` ≤ 1000, drop counting, records for every approval
      outcome, fireable codes are the ones a step can fail with (F501/F504
      in, R405 out).
- [x] S7 RFC-0003, STANDARD v1.1.0 (Candidate Standard), EDGE_TYPES
      errata, docs, changelogs; Q3 issue + #114 reply drafts (not posted).

## Decisions after the S4 review

- `soft_requires` plan→{execute, mutate} dropped (any-of merged it with the
  policy check).
- `precedes` stays strict: a pre-flight check is `constrain`; an early
  `verify` is V102. Document in STANDARD v1.1 and EDGE_TYPES (S7).
- v1.1 extension fields stay W604 until S5 validates each one. (Done for
  triggers, recovery and handlers; the rest follow in S5c/S5d.)

## Follow-ups found along the way (outside this issue's scope)

- [x] `schemas/workflows/*.yaml` (four domain catalogs) already failed
  validation on `main` (45/55/30/42 diagnostics, mostly B204 untyped
  references) and CI did not validate them. Done as its own change after S7:
  all four pass `--strict`, and CI validates them.

Each stage: ruff, mypy, full pytest, every `tools/validate_*.py`,
`scripts/run_conformance.py`, then independent code + test review, fixes, commit.

## Review

**Delivered** on `claude/gifted-albattani-qwnlo3` (base `9e2f65b`), one
commit per stage, each validated and independently reviewed before commit:

| Stage | Commit(s) | What |
|-------|-----------|------|
| Plan | `1af436a` | Decisions D-* and this plan |
| S1 | `d12f1cf` | Rust core, hardened YAML 1.2 loader, PyYAML parity |
| S2 | `9abc333` | Validator ported to the core |
| S3 | `516aec3` | Expression language (CEL subset, cel-go differential) |
| S4 | `5f1c224`, `3e83198`, `1656061` | Edge and safety-flag semantics, engine on the core, review fixes |
| S5a+b | `6913c2a` | Declarations, durations, cron, triggers@1, recovery@1, STANDARD v1.1.0 and RFC-0003 |
| S5c | `3d1a37f` | wait@1, approval@1, world_state 1.1.0 |
| S5d | `060f312` | delegation@1, quorum@1, review verdicts |
| S6 | `fd3852a` | Sans-IO executor, `_core.Run`, `WorkflowRunner`, runtime fixtures |
| S7 | this commit | Standard v1.1.0 Candidate Standard; drafts |

**Reviews.** Every stage from S4 on had an independent code review;
S4: ~35 findings, S5b: 11, S5c: 11, S5d: 7 groups, S6: 15.
All findings were fixed or, where by design, documented. The two that
mattered most: a forbidden input reaching a quorum reviewer through
recovery-injected context (S5d), W608 missing a wait that shares the
checkpoint's parallel group (S5c), 1.0-form gates running before their
step and quorums counting reviewers that never ran (S6).

**Verification at each commit:** cargo fmt/clippy (with and without
`python`)/test, MSRV 1.86 check, every `tools/validate_*.py`,
`sync_skill_schemas.py --check`, `run_conformance.py`, CEL differential,
ruff, ruff format, mypy, full pytest.

**Not done / follow-ups:**
- The domain catalogs under `schemas/workflows/`, which already failed on
  `main`, were cleaned up after S7 and are now validated in CI with
  `--strict`.
- Agent identity for E2 (named agent, attested fresh context) waits for
  RFC-0002.
- The #114 reply and the Q3 issue (22 reproduced disagreements between
  the 1.0 validator and engine) were posted at the user's request:
  [#114 comment](https://github.com/synaptiai/agent-capability-standard/issues/114#issuecomment-6449305262),
  [#115](https://github.com/synaptiai/agent-capability-standard/issues/115).

# Follow-up: the five gaps from the #114 port (comment 6450307659)

The issue author ported their nine workflows to v1.1.0 (all validate) and
reported five gaps. v1.1.0 is still a Candidate Standard, so these change
the candidate (no new extension versions). Decisions (user, 2026-10-27):

- **G1 Unattended mandates and deferral.** In an unattended run a
  `standing_mandate` approver is still asked; the host answers a decision,
  or `unavailable` (no mandate covers the action), and only then does
  `when_unattended` apply. `defer_to_queue` records a `planned` action and
  defers that step and every step that reads its output, directly or
  transitively; everything else runs, and the run ends `deferred`.
- **G2 Per-reviewer independence and full sweeps.** `forbidden_inputs` is
  a list (every reviewer) or a map reviewer → list. Verdicts gain optional
  `scope: full | delta` (absent = delta); `quorum.min_full` is the number of
  *passing* verdicts with scope `full`.
- **G3 Lost liveness.** New R406 `LIVENESS_LOST`, separate from the R401
  timeout; failure modes fire on it and `retry` covers it. A re-check is a
  recovery loop to the wait step itself (already allowed). No `continue`
  action.
- **G4 Unknown binding keys.** W604 for `input_bindings` keys the
  capability's input schema does not define (`x-` keys exempt). Fix the
  shipped and domain catalogs: rename to an ontology input with the same
  meaning, else add an optional ontology input; regenerate skill schemas.
- **G5 Principals.** Spec text: a principal is an opaque string compared
  by exact match; the host maps its identities to principals and reports
  the authenticated sender of the delivered item, never a sender claimed
  in the payload.

## Stages (one commit each, validated and reviewed before commit)

- [x] **G4+G5** W604 for binding keys; catalog and ontology fixes;
  principal text (§5.15); docs. Review: 6 findings, all fixed (undeclared
  invoke inputs are S303, not W604, as the executor refuses them; non-mapping
  `input`; Appendix C; stale doc examples; skill input tables reconciled
  with the ontology). Found `digital_twin_bootstrap` passing `inputs:`.
- [x] **G3** R406: diag code, `on_error`, retry, executor, §5.13/§9.5,
  fixtures, docs. Review: no executor bug; fixed the migration note (an
  `on_error: R401` that handled lost liveness must add R406), late
  `LivenessLost` → R401 in the spec, a host `Error` R406 on a wait keeps
  its code, W609 for an R406-only failure mode where no wait has liveness,
  stale code lists, deadline renewal documented, fixtures.
- [x] **G2** quorum `forbidden_inputs` map, verdict `scope` (schema 1.1.0),
  `min_full` (validator + executor), §5.16, fixtures, docs. Review: fixed quadratic time
  and memory for per-reviewer sets (forward walk, uncached: 60 s / 6 GB →
  2 s / 118 MB on a 1 MB catalog), a list-form slowdown, a blocking verdict
  with an unknown scope losing its veto (now counted as a delta), integral
  float `min_pass`/`min_full` ignored at run time (pre-existing for
  `min_pass`), duplicates in mapping lists, names unchecked when
  `reviewers` is malformed.
- [x] **G1** mandates in unattended runs, `unavailable` decision,
  dependent deferral (executor state, snapshot), §5.14, fixtures, docs. Two review rounds. First:
  deferring only data readers was unsafe (a "reboot" after a deferred
  "drain"); the user chose to also defer steps that act on the world and
  steps the ontology orders later. Also fixed: deferred handler ending
  `escalated`, duplicate queued records after a loop, dependents without
  records, run results without a list of deferrals, a Python `Host`
  regression for mandates. Second: snapshot refused with a handler before a
  deferred step, a retried invoke keeping stale deferrals, a nested
  escalation lost, an approved invoke queued twice, ontology order not
  seen through nested runs, a forged-snapshot panic (pre-existing).
- [x] Spec changelog, RFC-0003, CHANGELOG, design-114 §16, guides (kept
  current in each stage's commit)
- [x] Code and test review of every stage, all findings fixed; reply on
  #114 posted at the user's request:
  [comment](https://github.com/synaptiai/agent-capability-standard/issues/114#issuecomment-6454258786)

# Follow-up 2: remaining open items, agent identity, full review

Decisions (user, 2026-10-27):
- **Identity (RFC-0002 prerequisite):** a minimal agent identity object as a
  canonical schema (`agent_identity_schema.yaml`): `principal` (§5.15),
  `kind` (agent | human | service), optional `role`, `model_family`,
  `owner`, `authenticated_by`, `trust_class`. ActionRecord and
  ProvenanceRecord gain optional structured identities beside the strings
  (staged deprecation per RFC-0002). `AgentDescriptor.identity()` view. No
  reliability scores.
- **Senders:** the host reports the sender's identity with each event;
  `receive`/`synchronize` gain `sender_check` (accepted authentication
  mechanisms); other items are dropped and counted; kept items carry
  `sender_identity`. `accept_from` stays (covers `also_accept`).
- **trust_class:** reported on the identity; `accept_trust_classes` filters;
  kept items carry it; §8 maps classes to default source ranks.
- **Versioning:** must-understand extension `identity@1` in the v1.1
  candidate; new RFC-0004 (Accepted); RFC-0002 stays Draft for the
  reliability profile and records its prerequisite as met.
- **Missing required inputs:** W615 `MISSING_INPUT`; bind real values in the
  56 catalog steps that omit them.
- **v1 example catalog:** migrate `examples/digital_twin_sync_loop` to the
  36-capability names; validate it in CI.
- Defaults (no question needed): fix `digital_twin_bootstrap` reading a
  skipped step; validate `retry.backoff`; commit the runtime fixture
  generator with a CI drift check; reconcile skill procedure text with the
  ontology's input names.

## Stages
- [x] **H1** cleanup: W615 + catalog bindings, v1 example, bootstrap, backoff,
  fixture generator, skill procedure drift; docs; review
- [x] **H2** `identity@1`: RFC-0004, schema, ontology, validator, executor,
  Python, spec §5.17/§8/Appendix C, guides, fixtures; plus an "always ask"
  trust class (an item from it needs approval even under a mandate); review
- [x] **H2b** CEL membership `in` in the expression grammar, with cel-go
  differential fixtures; V108 on `and` hints `&&`
- [x] **H2c** the commenter's orchestrator fixtures (nine workflows, scripted
  runs) as static and runtime conformance fixtures
- [x] **H2d** reviewer items. Decisions:
  - read-only reviewer: `delegate` input `read_only` (delegation@1),
    attested in `effective`; `quorum.require_read_only` makes every reviewer
    bind it (F504) and refuses at run time a verdict whose delegate did not
    attest it;
  - replace only the hung reviewer: `wait` allowed on `delegate`, so each
    reviewer is one step and `retry` re-delegates only the one that hung;
    the quorum gathers verdicts from the reviewer steps;
  - host/device placement: an RFC-0003 open question (deployment stays
    outside the standard, as for E6's `host`)
- [x] **H3** thorough review of the whole branch (parallel reviewers by
  area); fix every finding

### H1 review
The review found, and H1 fixed before committing: rollback steps of
`debug_code_change` and `digital_twin_sync_loop` ran even when verification
passed (now gated); the §12.5 patterns and the guide, FAQ, tutorial,
quickstart and whitepaper snippets left required inputs unbound; the audit
skill put report parameters in `event`; `input_bindings: null` added W615s on
top of S303; waits and quorums, which the executor runs itself, raised W615;
`retry.backoff: null` was S303 though the executor reads it as `none`.
`debug-workflow` and the other workflow skills and the composition patterns
still used v1 capability names; they follow the catalog now. A corpus test
keeps W615 to the fixtures that expect it, since the core's unit tests
filter it out.

### H3 review findings (five parallel reviewers) and owners
- Executor (fixed): forged snapshots that passed `check_state` and then
  panicked; resolved inputs deeper than I-JSON; `min_approvers` above 2^53;
  map order on restore (`correlate`); the executor's own invoke refusals
  retried; `replaces` across a recovery loop; times capped at year 9999;
  reask records' reason.
- Validator (core): YAML loader stack overflow on deep input; same-file
  `$ref` and deep refs in schema resolution; consumer typing of templates,
  annotations and literal/list bindings; W606 through `invoke`; ref syntax
  codes consistent (B205 for an empty annotation); strict whole-reference
  check for `correlate`/`shows`/`verdicts`/`pinned_to`/`invoke.input`;
  W612 hint outside bindings; `accept_from: []`; duplicate `agents`;
  `workflow_id` vs `input_bindings.workflow`; W615 only for a valid wait;
  `retry.max` capped; JSON Schema vs validator (`type` lists, `success`,
  `description`).
- Fixtures/tools: isolate the noisy fail_* fixtures and compare codes
  exactly; per-run suggestions file; runtime fixtures for a before-gate
  `skip` and for an after-gate plus a failure mode; sync the bundled
  ontology copies; review_verdict `scope` enum vs text.
- Catalogs (subagent): double rollback, `stop` gates on normal outcomes,
  data flow, failure modes without triggers, literal type mismatches.
- Skill output contracts vs the ontology (subagent).
- Spec and docs (subagent): 1.0 compatibility rows, scope claim, §3.3,
  failure-mode action semantics, handler deferral rule, conformance runner
  scope, governance, stale counts, RFC-0004 credits and the rest.

#### H3 results
All of the above fixed, plus the reviewers' nits: one B202 wording, one
report per root cause (invoke input, duplicate reviewers), V105 once per
workflow, diagnostics in catalog order, a cron that cannot fire (S303),
skill safety constraints matching the ontology, and the subagent's
`python.rs` re-probe replaced by a typed `LoadError` from the core. Left
open, recorded rather than changed: `transform.output` is typed `object`
in the ontology though a CSV-to-records transform naturally returns an
array; the `schedule_management` compare step's `stop` gate (no free
slots) still ends the run as a failure; some failure modes on non-effectful
steps have no trigger and are documentation only. (All three, and H2c,
resolved since: see H2c results and H5.)

#### H2c results
The archive held the nine workflows, their combined catalog and the
author's validation log, but no scripted runs, so the runs were written
here: a recorder drove each scenario through the executor, every action
sequence was checked against the spec by hand, and the generator now
builds them from `(step, capability, outputs)` lists. The combined catalog
is `tests/fixtures/pass_orchestrator_port.workflow_catalog.yaml`, kept as
contributed (two W601s; H5 replaced it with revision 1.1c and added three type annotations). Thirteen `orchestrator_*` runtime fixtures (fifteen since H5); the
scenarios set every value a description names, rather than leaning on
placeholder outputs.

What the runs show about the port (feedback for the author, not changed):
- `ground` in outbound_message and daily_digest has no soft prerequisite
  before it (W601).
- `stop` gates on outcomes that are not failures: incident_triage's prod
  gate ends the run R403 with no notice or audit, though its message says
  "report and ask"; owner_decision's "research again" gate likewise.
- In checkin_recovery an unattended run defers the reminder's send; the
  invoke that ran it is deferred too, then the owner escalation and the
  next check-in (they may act on the world after a deferred step), verify
  (the ontology orders it after mutate) and the board save and audit
  (they read verify). Probably more than intended: keeping the audit means
  not having it read verify's output.
- outbound_message's skip gate on an input flag `run.unattended` pre-empts
  `when_unattended: defer_to_queue`: with the flag set, the send is skipped
  and no planned action is recorded. Dropping the gate and the flag leaves
  the deferral to the standard.
- owner_decision applies a decision the owner never gave: when the ask
  policy says the question waits for the next brief, `inquire` and
  `receive` are skipped, yet the run goes on to integrate, persist and
  delegate the recommendation.
- merge_ship waits for CI on `change.head_sha`, but a squash merge makes a
  new commit, so CI events for the merge never match; with no R401 failure
  mode the run then fails.
- merge_ship's and incident_triage's descriptions say the ontology forbids
  mutate and rollback in one workflow; `conflicts_with` only keeps them out
  of one parallel group (§4.3), and rollback after mutate is the normal
  recovery.
- checkin_recovery waits on a `sweep.sample_delay` event as a timer; with
  no such event the run fails R401. (Resolved in H4: step `delay`.)
- delegate_to_thread filters reports by `accept_from: [${delegate_out.task_id}]`;
  a host that returns no task_id resolves it to `[]` and every report is
  dropped until the timeout. A waiting `delegate` (H2d) avoids this.
- review_gate predates per-reviewer waits: a reviewer that times out
  restarts both. Each reviewer as a waiting `delegate` replaces only the
  hung one.

# H4: standard changes from the #114 fixture findings (user, 2026-10-28)

Decisions: all four candidates from the evaluation posted on #114.
- [x] **Fail fast on empty filters** (§5.13, §5.15): an `accept_from` that is
  not a non-empty list of strings when the step runs, or a `correlate` value
  that resolves to null, fails the step (R402) instead of dropping every
  event until the timeout. (`sender_check`/`accept_trust_classes` already do.)
- [x] **Successful early end** (§5.6): gate `action: end`, before or after the
  step: the run ends `completed` (or escalated/deferred as it would at its
  end), no later step runs, and the terminal action carries
  `ended: {step, message}`. Core v1.1, like `phase`.
- [x] **Timer** (§5.13, `wait@1`): step field `delay` (a duration): the
  executor sleeps that long before the step's approval, checkpoint and
  execution. A delay counts as a wait: it invalidates earlier checkpoints
  (and W608 warns, as for a wait).
- [x] **Deferral opt-out** (§5.14, `approval@1`): step field
  `after_deferral: run | defer` (default `defer`). With `run`, the step is not
  deferred for acting on the world after, or being ordered after, a deferred
  step; reading a deferred step's output still defers it.
- [x] Each: validator (shapes, V106 when the extension is undeclared),
  executor, check_state, unit tests, runtime fixtures, spec + Appendix C,
  guides, changelogs, schema JSON; review; fix; commit.

#### H4 review
Fixed: a null `correlate` on a waiting delegate failed only after it had
delegated (now checked first); an after-gate `end` pre-empted a failure
mode whose `when` held, losing a rollback (failure modes now win); an
`end` gate whose expression errored ended the run as a success (it no
longer fires); W608 missed a delegate's or handler's own delay; `end` and
`delay` in a parallel group were undefined (S303); the rationale for the
null-correlate rule was wrong (a null key matched every event lacking it);
`ended.message` invented text for a gate without one (now null); docs and
fixture nits. Left open then: a `spec_version: "1.0"` workflow using `end`
(or `phase`) got no diagnostic (W616 in H5).

# H5: the small items left open (user, 2026-10-28)

Decisions (AskUserQuestion): W616 warning; `object|array`; skip cascade;
trigger or remove.
- [x] **W616 `VERSION_FEATURE_MISMATCH`** (§11.5, §9.7): a workflow that
  targets 1.0 by `spec_version` or header and uses
  `workflow_extensions.requires`, gate `phase` or `end`, the `in`
  operator, or failure-mode `when`/`on_error` warns once per feature at
  its first use. Unit test, fixture
  `pass_version_feature_mismatch`, Appendix C.
- [x] **`transform.output: object|array`** (ontology 2.1.0); the four
  unannotated references in the reference, domain and example catalogs,
  and three in the test catalogs (the orchestrator port among them), are
  annotated; skill contract and generated schemas synced.
- [x] **schedule_management no-slot path**: compare and plan skip on no
  results, generate skips without a plan, explain gets the slots and
  conflicts, audit runs. Runtime fixture `domain_schedule_no_slot`.
- [x] **Untriggered failure modes**: 15 triggered (`on_error` for step
  errors, `when` on an empty or failing output), 8 removed (normal
  outcomes, a later step or gate's check, a threshold that does not
  exist); the twin's empty batch is a gate `end`.
- [x] Spec, changelogs, guides, analysis counts; verify; review; fix; commit.

#### H5b: the author's revision 1.1c (#114 comment 6473781445)
Decisions (AskUserQuestion): keep `object|array` (breaking, called out);
replace the port with 1.1c and re-script; ask the author for the gap runs;
`retrieve` and `search` as soft prerequisites of `ground`.
- [x] `pass_orchestrator_port` is 1.1c (+3 annotations); it validates
  strict with no warnings now (the two W601s were `ground` after
  retrieve/search).
- [x] Eight fixtures re-scripted and checked by hand against the spec;
  two new: `orchestrator_owner_research_again` (gate `end`) and
  `orchestrator_checkin_escalation_no_topic`.
- [x] Found by re-scripting, fixed in the core: a loop from a later step
  (the quorum) re-delegated the reviewers without `replaces`
  (`Frame.replaces` is now a list per waiting delegate; spec §5.13
  wording; fixture `delegate_wait_replaced_by_later_loop`).
- [x] Review (independent) and fixes: a pending replacement was dropped
  when its delegate was skipped on the next pass (now kept until it
  delegates; fixture); W616 fired on the 1.0 advisory `supports_*` flags
  (now `workflow_extensions.requires` only) and missed the `in` operator
  (`workflow_id`, also suggested, is in the 1.0 catalog, so stays out); §11.4 states the `transform.output` break; three
  `when` triggers failed normal outcomes (rag now keys on no passages,
  the multi-agent conflicts mode is removed, the twin's empty batch is a
  gate `end`); recovery prose matches the action; check_state requires
  pending replacements to name waiting delegates; 22 stale
  composition-pattern copies synced; counts. Fixtures
  `domain_twin_no_events`, `domain_rag_no_passages`. Left as is: a parent
  loop does not replace waiting delegates inside an invoked child (the
  spec is silent); pre-change dev snapshots with `replaces: null` do not
  restore (unreleased).
- [x] Ask the author (on #114) for gap runs 1, 2, 3, 5 as fixtures; report
  the checkin_recovery finding: `question: ${rows_out}` has no `topic`, so
  owner_decision's answer wait correlates on null and fails R402 when the
  owner is to be interrupted. Posted: issuecomment-6477800256.

#### H5c: revision 1.1d and the gap fixtures (#114 comment 6478250741)
Decisions (AskUserQuestion): re-script the checkin interrupt path; load
the gap fixtures verbatim.
- [x] `pass_orchestrator_port` is 1.1d (their annotations; checkin
  escalation passes `{topic: checkin_stalled_rows, context: ...}`); 14 of
  15 orchestrator fixtures pass unchanged, as they said.
- [x] `orchestrator_checkin_escalation_no_topic` re-scripted as
  `orchestrator_checkin_escalation_owner` (the owner is asked and
  answers; checked by hand). The null-correlate R402 stays covered by
  `wait_correlate_null*`.
- [x] The 20 `gap*` fixtures checked by hand against §5.12-§5.16 (all
  right; `gap2_unknown_scope_value` does not assert the `violations` note,
  which is fine), kept as sent in `tests/conformance/contrib/`, copied by
  the generator after a key check.
- [x] Review: no bugs. Fixed: no fixture asserted §5.16's `violations`
  note for an unknown scope (`quorum_bad_scope_noted`); `add()` refuses a
  duplicate name and the contrib loader a non-object or duplicate keys;
  the checkin-owner description named the wrong wait; the guide says where
  contributed fixtures are edited. 163 runtime fixtures. Noted for the
  author: gap3's `LivenessLost` comes 1 minute in with `interval: 1m` and
  the default `failure_threshold: 3`; in gap5 the content's sender equals
  the principal; checkin_recovery's mutate binds `${checkpoint_out...}`
  across the escalation's waits.
- [x] W608 sees waits inside invoked workflows (user: look through invoke):
  an invoke of a catalog workflow that can wait, directly or transitively
  and outside handlers, counts as a wait; the port gains one W608
  (checkin_recovery step 12). Reply posted: issuecomment-6479226517.
  Review fixes: handler waits count too (a child's handler can wait
  before the caller retries or recovers); the walk is a linear backward
  search (a 7000-workflow chain: 6.7 s to 0.21 s); the nested message says
  to checkpoint after the invoke; §5.13 says the check is conservative (a
  checkpoint the child takes after its last wait would cover the caller).

#### H5e: revision 1.1e and four fixed gap fixtures (#114 comment 6491392625)
- [x] `pass_orchestrator_port` is 1.1e: checkin_recovery checkpoints again
  after the escalation (step 12, `after_deferral: run`) and the mutate
  binds it; no W608 now, so EXPECTATIONS expects none.
- [x] `orchestrator_checkin_sweep` and `orchestrator_checkin_escalation_owner`
  re-recorded and checked by hand: the step-12 checkpoint authorises the
  mutate, so the owner path no longer asks for a new one; ends unchanged.
- [x] The four fixed contrib fixtures replace theirs (gap3 liveness lost
  at 3 and 6 minutes, re-check deadline 1h3m; gap5's content claims
  another sender, the item's sender is the principal); checked by hand.

# H6: open items after #114 (user, 2026-10-29)
Decisions (AskUserQuestion): one PR now; version decided at merge;
replacement documented per run; delegate identity in `effective` to be
evaluated properly (maintainers' call, demand from #114 and internally).
- [x] §5.13: replacement is per run (a parent loop's new child run names
  none of the old run's delegations); fixture
  `delegate_wait_replaced_per_run` and a test that the key is absent.
- [x] Open the PR to main (closes #114, #115): #116.
- [x] Evaluate `effective` delegate identity (RFC-0003 open question).
  Independent evaluation (gap, trust model, three designs); user chose the
  enforced binding, and family counted only as attested. Implemented:
  `effective.identity` (identity@1; R402 if malformed or contradicting
  model_family/role); a waiting delegate keeps only results from the
  attested principal (`delegate_identity` drops; `AwaitEvent.delegate_principal`);
  `quorum.require_distinct_identities` (V106, S303 for a reviewer that
  does not wait; fail-closed at run time); quorum families attested only.
  Spec §5.15–§5.17, Appendix C, RFC-0004 amendment, RFC-0003 question
  closed, ontology, JSON schema, guides, changelogs; eleven runtime
  fixtures, a validator unit test and an absence test.
  Review fixes: `require_distinct_identities` could be met by verdicts not
  read from a reviewer's own result (an input, a shared inbox): now S303
  statically and refused at run time; the binding is taken from the
  delegation, not the pending action (a forged unsigned snapshot could
  drop it); the no-extension fixture now proves the binding is off; a
  redundant S303 beside V106 dropped; messages pinned; design note.

# H7: merge and release v2.0.0 (user, 2026-10-29)
Decisions (AskUserQuestion): v2.0.0; merge commit (keeps the stage SHAs
cited on #114 and here); CHANGELOG split by release; a release workflow.
- [x] plugin.json, README badge and versioning line, analysis 06/09 at
  2.0.0; the Python package (grounded-agency 0.1.0) keeps its own track.
- [x] CHANGELOG: `[v2.0.0] — 2026-10-29` with upgrade notes; the entries
  that shipped in v1.2.0 (#59, #94–#100, the analysis docs, CLAUDE.md
  guidelines) moved to `[v1.2.0] — 2026-02-04`; `[Unreleased]` empty.
- [x] `.github/workflows/release.yml` + `scripts/release_notes.py` (tag
  matches plugin.json, notes are the CHANGELOG section) and tests;
  CLAUDE.md and the runbook document it.
- [x] CI green; #116 merged as a merge commit (`c0bc9be`); #114 and #115
  closed by it.
- [ ] Tag and release: this session's git proxy refuses tag pushes (403,
  only the working branch). User chose a manual trigger: release.yml gains
  `workflow_dispatch` (creates the annotated tag on main's head, then
  publishes); follow-up PR, merge, run it, check the Release.


# H8: dependencies to latest; Python 3.14/3.15 only (user, 2026-11-11)

Branch `chore/bump-dependencies`.

- [x] Python: dev caps raised (pytest <10, pytest-asyncio <2, mypy <3,
  ruff 0.17 with constraints pin 0.17.4); `requires-python >=3.14`,
  classifiers 3.14/3.15, mypy and ruff targets 3.14; ruff fixes for the new
  target (UTC alias, three `StrEnum`s); `validate_constraints.py` reads
  pyproject with `tomllib`.
- [x] Rust: `hmac` 0.13, `sha2` 0.11 (MSRV 1.86 → 1.88), `saphyr` 0.3.3;
  pyo3 `abi3-py314`; CI toolchain 1.99.1; clippy's let-chain fixes.
- [x] Go: cel-go 0.33.2 (go directive 1.26); differential 155/77/92 cases,
  same as before.
- [x] Actions: checkout v7, setup-python v7, cache v6, upload-artifact v7,
  setup-go v7; release.yml sets up Python 3.14.
- [x] `wrap_options()` no longer adds `Skill` to `allowed_tools`, and the
  rate limit moved from the permission callback into the PreToolUse hook so
  tools in `allowed_tools` are limited too (both user decisions).
- [x] Review pass (/code-review medium) findings fixed: Python set up in the
  rust-core job, TOML errors reported, Rust indentation, dev floors raised
  to versions run on 3.14 (pytest 8.4.2, pytest-asyncio 1.0, mypy 1.19.1).
- [x] Second review: the rate check fails closed; docs and tests aligned.
- [x] Reservation leak: Stop / SubagentStop hooks release a reservation
  left by a call another hook denied, scoped to the finishing session and
  agent. (Running the caller's hooks inside the adapter's was tried and
  dropped after review: it could not reproduce the CLI's hook semantics.)
- [x] Minimum Rust stays 1.88 (user decision; `ordered-float` held at 5.4).
- [x] Local: every CI command passes; pytest 1603 on Python 3.14.10 and
  3.15.2.
- [x] PR #118: reviewed (code review on the PR, six findings fixed), CI
  green on 6707927, landed on main as e9d31f5; CI green on main after.
- [x] Follow-up: in strict mode an error inside the PreToolUse safety check
  denies the call (it allowed it, skipping the rate limit and checkpoint
  for tools in `allowed_tools`).
