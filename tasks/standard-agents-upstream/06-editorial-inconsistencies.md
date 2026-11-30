# Eleven inconsistencies in the 0.2.0 text (numbering, cross-references, requirement levels, version ranges)

Small corrections found while reading 0.2.0 closely. Each is a place where
two passages disagree, so an implementer cannot tell which to follow. Items 1
to 3 and 11 are mechanical; 4 to 10 need a decision.

## 1. The Runtime page has two sections numbered 14

`infrastructure/runtime.md` has "## 14. Code Execution Runtime" and then
"## 14. Durable Key-Value Store", followed by "## 15. Thread Client API" and
"## 16. Conformance Summary". The key-value section's subsections are
numbered 14.1 and 14.2, which repeats the code execution section's 14.1 and
14.2.

**Suggested fix:** renumber from the second section 14 onward (Durable
Key-Value Store becomes 15, Thread Client API 16, Conformance Summary 17), or
whichever numbering you prefer. With that numbering the Threads reference in
item 3 resolves as written, and the Conformance Summary's own links to
`#14-durable-key-value-store` and `#15-thread-client-api` need the new
numbers.

## 2. The Conformance Summary links to an anchor that does not exist

The Conformance Summary's Code Execution item links to
`#13-code-execution-runtime`. Section 13 is "Runtime Streams"; the code
execution section's anchor is `#14-code-execution-runtime`. The Code
Execution page (`specification/threads/code-execution.md`, introduction)
links the same anchor, labelled "Runtime §13 Code Execution Runtime".

One more of the same kind: the Models page links
`providers#9-provider-tools`, and Provider Tools is section 10 of the
Providers page.

## 3. Threads §7.3 points at "Runtime §15" for the key-value store

`specification/threads.md` §7.3 ends by sending the reader to "Runtime §15"
for the key-value store's runtime semantics, with the link target
`/0.2.0/infrastructure/runtime#15-durable-key-value-store`. On the Runtime
page that section is numbered 14 and §15 is the Thread Client API, so the
anchor does not resolve.

## 4. `maxInstances`: SHOULD in one place, MUST in another

- [Subagents §1](https://standardagentspec.org/0.2.0/specification/subagents#1-subagentrelationship):
  "When reached, creation attempts **SHOULD** return a tool error explaining
  the cap".
- [Runtime §7.2](https://standardagentspec.org/0.2.0/infrastructure/runtime#72-lifecycle-tooling):
  "Creation attempts beyond `maxInstances` **MUST** return tool errors with
  actionable guidance."

**Suggested fix:** use MUST in both. A cap that a runtime may ignore is not a
cap an agent author can rely on.

The same two pages differ on argument validation, in the other direction.
[Subagents §5.1](https://standardagentspec.org/0.2.0/specification/subagents#51-persistent-invocation-arguments):
"runtimes **MUST** validate them against the schema and persist the validated
arguments for the life of the child thread."
[Runtime §7.4](https://standardagentspec.org/0.2.0/infrastructure/runtime#74-initial-payload-mapping):
"`subagent_create.arguments` should be validated against the `requiredSchema`
of the child's side A prompt". **Suggested fix:** use MUST in Runtime §7.4.

## 5. The order of child-required hooks is described two ways

- [Hooks §1.3](https://standardagentspec.org/0.2.0/specification/hooks#13-hook-scoping):
  child `before_parent` requirements run "in side A then side B relationship
  order and child declaration order".
- [Runtime §7.3.1](https://standardagentspec.org/0.2.0/infrastructure/runtime#731-required-parent-hook-composition):
  runtimes "**MUST** run child `before_parent` hooks in prompt tool order and
  declaration order".

Relationships are declared on sides, not in a prompt's `tools`
([Tools §5](https://standardagentspec.org/0.2.0/specification/tools#5-subagent-composition)),
so "prompt tool order" looks like wording from before that change.

**Suggested fix:** use the Hooks §1.3 wording in Runtime §7.3.1.

## 6. Key-value isolation, and a `ThreadState` for another thread

- [Runtime, Durable Key-Value Store](https://standardagentspec.org/0.2.0/infrastructure/runtime#14-durable-key-value-store),
  item 3: "Values **MUST NOT** be readable by any other thread, including
  parent, child, or sibling threads."
- [Subagents §6.4](https://standardagentspec.org/0.2.0/specification/subagents#64-child--parent-explicit-escalation):
  explicit-mode children "deliver results through another channel — the
  parent's key-value store, for example".
- `getParentThread()` and `getChildThread()` return a `ThreadState`
  ([Threads §9](https://standardagentspec.org/0.2.0/specification/threads#9-subagent-hierarchy-communication-and-termination)),
  which has `getValue` and `setValue`.

A reader cannot tell whether
`(await state.getParentThread())?.setValue(key, value)` is the sanctioned
channel that Subagents §6.4 has in mind, or a violation of item 3.

**Suggested fix:** reword item 3 to say what is isolated (a thread's own
`getValue` and `setValue` never resolve another thread's keys, and nothing is
inherited or copied), and state whether a `ThreadState` obtained through
`getParentThread()`, `getChildThread()` or the `childState` argument of
`after_subagent_created` may read and write that thread's store. The same question applies to its file system, and to
`stopSession()`, `execution.stop()` and `terminate()` called on that
`ThreadState`: whether a parent can end a child's session from code.

## 7. Where thread endpoints are mounted

- [Thread Endpoints §2](https://standardagentspec.org/0.2.0/specification/threads/endpoints#2-file-based-routing):
  `{runtime_prefix}/{threadId}/{endpoint_path}`. Packaging and Examples §9
  use the same form.
- [Thread Client API §2](https://standardagentspec.org/0.2.0/specification/threads/client-api#2-routes),
  item 2: thread endpoints "are mounted beneath the same
  `{runtime_prefix}/threads/{threadId}/` prefix".

If `{runtime_prefix}` means the same thing on both pages, one of the two
paths has a `threads/` segment the other lacks. #57 (point 3) raises the same
question from a conformance test runtime.

**Suggested fix:** use one form everywhere. The Thread Client API form keeps
package endpoints beside the routes it reserves (`messages`, `fs`, `stop`,
`stream`), which is what its reservation rule assumes.

## 8. "The specification defines no route to create a thread"

[Examples §9](https://standardagentspec.org/0.2.0/getting-started/examples)
says: "Thread creation is runtime-defined. The specification defines no route
to create a thread."
[Thread Client API §6](https://standardagentspec.org/0.2.0/specification/threads/client-api#6-creating-a-thread)
defines `POST {runtime_prefix}/threads`.

**Suggested fix:** in the example, say that a runtime that exposes the Thread
Client API creates a thread with that route, and that the API itself is a
SHOULD ([Runtime, Thread Client API](https://standardagentspec.org/0.2.0/infrastructure/runtime#15-thread-client-api)).

## 9. `parallelToolCalls` is described as parallel execution

[Prompts §1.2](https://standardagentspec.org/0.2.0/specification/prompts#12-optional-properties)
describes `parallelToolCalls` as "Allow parallel tool execution".
[Runtime §5.1](https://standardagentspec.org/0.2.0/infrastructure/runtime#51-ordering)
says "Tool calls **MUST** execute sequentially in the returned order", and
Tools §9 requires implementations to "execute local tools sequentially in the
order they were returned", without defining a local tool.

The sentence after the Prompts table suggests the intent: "An explicit
`parallelToolCalls` value controls the provider option." That option lets a
model return several calls in one response; it does not make the runtime run
them at once.

**Suggested fix:** describe the property as "Allow the model to return
several tool calls in one response; the runtime still executes them in
order." The comment on `parallelToolCalls` in the published types ("Allow
parallel execution of multiple tool calls.") needs the same wording.

## 10. Whether a handoff activates `parentHooks`

- [Agents §6](https://standardagentspec.org/0.2.0/specification/agents#6-required-parent-hooks):
  "Declaring a `SubagentRelationship` targeting the agent (or adding it to an
  enabled parent prompt as a handoff) is what composes it, and composing it
  **MUST** activate every `parentHooks` requirement automatically."
- [Hooks §1.3](https://standardagentspec.org/0.2.0/specification/hooks#13-hook-scoping):
  "A child contributes hooks only when its entry agent is the target of an
  enabled direct subagent relationship on either side."

Runtime §7.3.1 and Packaging also name only subagent relationships.

**Suggested fix:** say in one place whether adding an exposed agent to a
prompt as a handoff activates its `parentHooks`, and make the four passages
agree. The same place could say whether a child's `parentHooks` run when the
owning side is handler-backed, and while the parent thread is at rest.

## 11. The Examples page pins a range that excludes the current package

[Examples §8](https://standardagentspec.org/0.2.0/getting-started/examples#8-packaging)
gives this `package.json`:

```jsonc
"@standardagents/openrouter": "^0.44.0",
"@standardagents/spec": "^0.44.0"
```

For a `0.x` version a caret range admits only the same minor version, so
`^0.44.0` means `>=0.44.0 <0.45.0`. Both packages are published at 0.45.13,
which the range excludes, so a package copied from the example does not
install the current packages. The Packaging page's example uses a different form,
`"@standardagents/spec": ">=0.2.0"` in `peerDependencies`.

**Suggested fix:** use the current minor version in the Examples page
(`^0.45.0`), or one range form in both examples.
