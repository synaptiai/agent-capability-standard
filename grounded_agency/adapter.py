"""
Grounded Agent Adapter

Main entry point for integrating Grounded Agency safety patterns
with the Claude Agent SDK. The adapter is a safety layer on a tool-calling
host (STANDARD 1.2.0 section 5.18, class SL in section 10.4). Wraps SDK
options to inject:

- A PreToolUse hook that applies the rate limit, the prerequisites, the
  checkpoint rule (F501, F503) and the approval rule (F502) to every tool
  call, and refuses with R407 when it cannot complete a check; its
  matcher's ``on_failure`` is ``"block"``, so a callback that fails or
  gives no verdict in time, as the CLI sees it, blocks the call too
- A permission callback that re-checks the call (arguments the host
  changed are classified again) and uses its checkpoint up when the call is
  allowed, after passing the decision to the host's own ``can_use_tool``
- PostToolUse hooks for evidence collection, the checkpoint recorder (a
  successful state-saving call takes a checkpoint), the use of a held
  checkpoint by a call that ran, and the output check of a bound tool of
  another MCP server (R402, F505, F504), whose refused result it replaces
- A Stop and a UserPromptSubmit hook: the end of a turn and the start of
  the next are execution boundaries

The layer's scope is the adapter instance: every session and subagent it
serves shares one set of records, and the Stop or the next prompt of any of
them ends the validity of every checkpoint the adapter holds. Serve sessions
that must not share boundaries with separate adapters. A checkpoint the
adapter reads back from its ``checkpoint_dir`` (taken by an earlier process,
or by another adapter on that directory) authorises none of its calls. The
conformance statement is
``tests/conformance/calls/statements/grounded_agency_adapter.json``.

Example:
    from grounded_agency import GroundedAgentAdapter, GroundedAgentConfig

    adapter = GroundedAgentAdapter(GroundedAgentConfig(strict_mode=True))
    options = adapter.wrap_options(base_options)

    async with ClaudeSDKClient(options) as client:
        await client.query("Edit the config file...")
"""

from __future__ import annotations

import copy as copy_module
import hashlib
import hmac
import inspect
import json
import logging
import os
import re
import sys
import sysconfig
import threading
import weakref
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from . import _core, layer_records
from ._types import FallbackPermissionAllow, FallbackPermissionDeny, HookContext
from .capabilities.mapper import UNCLASSIFIED_TOOL, ToolCapabilityMapper, ToolMapping
from .capabilities.registry import CapabilityRegistry
from .errors import ErrorCode, ValidationError, text_form
from .grounding import GroundingPolicy, as_policies, check_output
from .hooks.evidence_collector import create_evidence_collector
from .hooks.skill_tracker import create_checkpoint_recorder
from .profiles import AppliedProfiles, ProfileError
from .state.checkpoint_tracker import MAX_AGE_MINUTES, CheckpointTracker
from .state.evidence_store import (
    EvidenceAnchor,
    EvidenceStore,
    EvidenceStoreProtocol,
)
from .state.rate_limiter import RateLimitConfig, RateLimiter
from .state.redaction import DEFAULT_REDACTOR, LOG_REDACTION, Redactor
from .state.snapshots import FileSnapshotStore
from .utils.project_settings import refused_project_env
from .utils.sandbox import (
    CHECKED_PERMISSION_MODES,
    CREDENTIAL_NAME,
    BoundaryPaths,
    boundary_faults,
    boundary_paths,
    cli_faults,
    deny_rules,
    flag_settings,
    git_dirs,
    git_toplevel,
    linked_files,
    mcp_server_lists,
    parse_settings,
    server_files,
    source_faults,
    source_state,
    strict_sandbox,
    widening_rules,
)

if TYPE_CHECKING:
    from .coordination.orchestrator import OrchestrationRuntime
    from .query import CostSummary

logger = logging.getLogger("grounded_agency.adapter")
# Each line it logs is redacted (section 6.7): a tool name may hold a secret.
logger.addFilter(LOG_REDACTION)

# The Claude Code permission modes in which this adapter relies on a
# PreToolUse "ask" reaching a person through can_use_tool (or the
# permission prompt tool), STANDARD 1.2.0 section 5.18.7. Not configurable:
# adding a mode would let a call that requires approval run on a decision no
# person made. `dontAsk` denies the call anyway (the adapter's F502 says
# why); in `bypassPermissions` the documentation does not say that an ask
# reaches the callback; in `auto` a classifier, not a person, can answer
# the prompt; and a mode the adapter does not know is not relied on.
PROMPTING_PERMISSION_MODES: frozenset[str] = frozenset(
    {"default", "acceptEdits", "plan"}
)

# How long the CLI waits for the safety hook (seconds), stated on its
# matcher with `on_failure="block"`: a callback that gives no verdict by then
# blocks the call (section 5.18.8). It is the SDK's default, stated so that a
# change of the default does not change it. The checks read a call's input
# in time linear in its length (a 1 MB input in under a second).
SAFETY_HOOK_TIMEOUT_S: float = 60.0

# A call argument an `acs:` anchor can cite (a §5.3 identifier).
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")

# The ontology the package carries, relative to the package directory:
# tools/sync_skill_schemas.py copies schemas/ to _data/schemas/.
BUNDLED_ONTOLOGY = Path("_data", "schemas", "capability_ontology.yaml")


# How many calls' PreToolUse records the adapter keeps (_HookCheck): a call
# the host never decides nor reports back (a permission rule of its own
# refused it) leaves one. The oldest goes first; the permission callback
# refuses a call whose record went (R407).
_HOOK_CHECK_LIMIT = 4096


# The extra_args flags that change no settings, permission, tool, directory,
# plugin or MCP server of the CLI: any other leaves the boundary unverified.
_HARMLESS_EXTRA_ARGS = frozenset({"debug-to-stderr"})


def _prompt_tool_routes(options: Any, *, routed: bool = False) -> list[str]:
    """How ``options`` name a permission prompt tool for the CLI: the
    ``permission_prompt_tool_name`` field, or an ``extra_args`` key the
    SDK passes as ``--permission-prompt-tool`` (in any letter case, with
    dashes or a ``=value`` in the key). The CLI reads the last
    ``--permission-prompt-tool`` it is given, and the SDK passes
    ``extra_args`` after its own ``--permission-prompt-tool stdio``, so
    either replaces the permission callback (STANDARD 1.2.0 section
    5.18.7). Empty where the options name none. With ``routed``, the
    caller has seen that ``can_use_tool`` is its own callback: the field set
    to ``"stdio"`` beside it is the SDK's own route to that callback (the
    copy ``query()`` and ``connect()`` make), not a prompt tool."""
    routes: list[str] = []
    named = getattr(options, "permission_prompt_tool_name", None)
    if named and not (routed and named == "stdio"):
        routes.append("permission_prompt_tool_name")
    extra = getattr(options, "extra_args", None) or {}
    if isinstance(extra, Mapping):
        for key in extra:
            flag = str(key).strip().lstrip("-").split("=", 1)[0].strip()
            if flag.casefold() == "permission-prompt-tool":
                routes.append(f"extra_args key {str(key)[:80]!r}")
    return routes


def _tracked_class(
    root: type, adapter: GroundedAgentAdapter, digest: str
) -> type | None:
    """A subclass of the options class ``root`` whose instances, and every
    copy made of one (``dataclasses.replace``, ``copy.copy``,
    ``copy.deepcopy``, the SDK's own copy for the permission callback),
    ``adapter`` reads as options it wrapped, with ``digest`` as what it
    verified: a copy carries its hooks and callback, so a change made on
    the copy is a change to options it wrapped (security round 12 #3).
    None where ``root`` is not a dataclass."""
    try:
        fields(root)
    except TypeError:
        return None
    owner = weakref.ref(adapter)

    def track(options: Any) -> None:
        held = owner()
        if held is not None:
            held._track_options(options, digest)

    made_with: Callable[..., None] = root.__init__  # type: ignore[misc]

    def __init__(self: Any, *args: Any, **kwargs: Any) -> None:
        made_with(self, *args, **kwargs)
        track(self)

    def __copy__(self: Any) -> Any:
        made: Any = object.__new__(cls)
        made.__dict__.update(self.__dict__)
        track(made)
        return made

    def __deepcopy__(self: Any, memo: dict[int, Any]) -> Any:
        # A member deepcopy cannot copy (a stream in debug_stderr) raises
        # before the copy is tracked or returned.
        made: Any = object.__new__(cls)
        memo[id(self)] = made
        for name, value in self.__dict__.items():
            made.__dict__[name] = copy_module.deepcopy(value, memo)
        track(made)
        return made

    cls = type(
        root.__name__,
        (root,),
        {
            "__init__": __init__,
            "__copy__": __copy__,
            "__deepcopy__": __deepcopy__,
            "__qualname__": root.__qualname__,
            "__module__": root.__module__,
            "_acs_root": root,
        },
    )
    return cls


def _options_digest(options: Any) -> str:
    """A digest of what the boundary's verification read from ``options``:
    a later change to them is not what was verified."""
    members = (
        "allowed_tools",
        "extra_args",
        "add_dirs",
        "plugins",
        "env",
        "setting_sources",
        "mcp_servers",
        "strict_mcp_config",
        "cli_path",
        "cwd",
    )
    document = [flag_settings(options)] + [
        getattr(options, name, None) for name in members
    ]
    text = json.dumps(document, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


class _WrappedBoundary(NamedTuple):
    """What ``wrap_options`` verified of the boundary in the options it
    built and the other settings sources the CLI reads (``faults``, empty
    when they hold it), and what is read again before each Bash call: the
    settings files of ``project_dir`` and ``setting_sources``, compared
    with ``source_state``, and the hard links of ``paths``."""

    faults: tuple[str, ...]
    project_dir: str
    setting_sources: tuple[str, ...] | None
    env: dict[str, str] | None
    paths: BoundaryPaths
    source_state: tuple[tuple[str, str | None], ...]


class _HookCheck(NamedTuple):
    """What the PreToolUse hook checked of a call it passed or asked about,
    kept by call id until the call reports back or the permission callback
    refuses it, whatever boundary passes in between: the callback decides
    on what the hook checked, or refuses."""

    args_key: str
    """:func:`_args_key` of the input the hook checked."""
    cwd: str | None
    """The directory the call runs in (its hook input's ``cwd``): the
    callback's context carries none, and a git read that may fetch from
    another host (a partial clone) is classified there."""
    asked_at: datetime | None
    """When the hook asked for a decision (its ``"ask"``): a binding's
    ``approval.expires`` counts from then (section 5.18.7)."""
    mapping: ToolMapping | None = None
    """The mapping the hook checked the call under (its binding as it was
    then): a decision counts only against the binding it was asked under,
    and the callback refuses a call whose binding changed since
    (section 5.18.7)."""


class _Fault(NamedTuple):
    """Why a call's result is refused (R402, F505 or F504), before it is
    recorded: the arguments of :meth:`GroundedAgentAdapter._fail_call`."""

    code: ErrorCode
    mapping: ToolMapping
    tool: str
    message: str
    reason: str | None = None


def _mcp_tool_result(response: Any) -> Any:
    """An MCP tool's result as a PostToolUse hook receives it
    (``tool_response``), in the form
    :func:`~grounded_agency.capabilities.output.tool_result_output` reads:
    Claude Code passes the result's content items, or a result that holds
    them; a text is the one text item the session reads."""
    if isinstance(response, list):
        return {"content": response}
    if isinstance(response, str):
        return {"content": [{"type": "text", "text": response}]}
    return response


def _replace_result(text: str) -> dict[str, Any]:
    """A PostToolUse answer that replaces the MCP result the session reads
    with ``text``, a refusal (section 5.18.8)."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "updatedMCPToolOutput": [{"type": "text", "text": text}],
        }
    }


def _find_ontology_path() -> str:
    """
    Find the capability ontology path.

    SEC-012: Resolves to an absolute, real path (no symlinks) to prevent
    path substitution attacks.

    Priority:
    1. The copy the package carries (``grounded_agency/_data/schemas/``,
       generated from ``schemas/`` by ``tools/sync_skill_schemas.py``), so
       an installed wheel finds its own data wherever it runs
    2. ``schemas/`` beside the package (a checkout without that copy)
    3. ``schemas/`` under the working directory
    """
    module_dir = Path(__file__).resolve().parent
    for candidate in (
        module_dir / BUNDLED_ONTOLOGY,
        module_dir.parent / "schemas" / "capability_ontology.yaml",
    ):
        if candidate.is_file():
            return str(candidate.resolve())

    # Final fallback: assume cwd-relative (original behavior)
    return str(Path("schemas/capability_ontology.yaml").resolve())


def verify_ontology_integrity(
    ontology_path: str,
    expected_hash: str | None = None,
) -> bool:
    """Verify ontology file integrity via SHA-256 checksum.

    SEC-012: Detects content substitution attacks on the ontology file.

    Args:
        ontology_path: Path to the ontology YAML file.
        expected_hash: Expected SHA-256 hex digest. If None, checks for a
                      .sha256 sidecar file next to the ontology.

    Returns:
        True if integrity check passes or no expected hash is available.
        False if hash mismatch detected.
    """
    path = Path(ontology_path)
    if not path.exists():
        return False

    # Compute actual hash
    sha = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha.update(chunk)
    actual_hash = sha.hexdigest()

    # Look for expected hash
    if expected_hash is None:
        sidecar = path.with_suffix(".yaml.sha256")
        if sidecar.exists():
            parts = sidecar.read_text(encoding="utf-8").strip().split()
            if parts:
                expected_hash = parts[0]

    if expected_hash is None:
        # No hash to verify against — pass by default
        return True

    if not hmac.compare_digest(actual_hash, expected_hash):
        logger.error(
            "SEC-012: Ontology integrity check FAILED. Expected %s, got %s for %s",
            expected_hash,
            actual_hash,
            ontology_path,
        )
        return False

    return True


# Cache the resolved path
_DEFAULT_ONTOLOGY_PATH: str | None = None


def get_default_ontology_path() -> str:
    """Get the default ontology path (cached)."""
    global _DEFAULT_ONTOLOGY_PATH
    if _DEFAULT_ONTOLOGY_PATH is None:
        _DEFAULT_ONTOLOGY_PATH = _find_ontology_path()
    return _DEFAULT_ONTOLOGY_PATH


def get_default_schema_root() -> str:
    """The directory the default ontology's ``$ref`` paths are relative to:
    the directory above the default ontology's. In an installed package it
    is ``grounded_agency/_data``, which holds the data the package carries
    under ``schemas/``: the workflow catalogs (``schemas/workflow_catalog.yaml``,
    ``schemas/workflows/``), the domain profiles (``schemas/profiles/``) and
    the schemas the ontology and catalogs reference."""
    return str(Path(get_default_ontology_path()).parent.parent)


@dataclass(slots=True)
class GroundedAgentConfig:
    """
    Configuration for the Grounded Agent Adapter.

    Attributes:
        ontology_path: Path to capability_ontology.yaml (auto-detected if not specified)
        strict_mode: If True, refuse a call that fails a check. If False,
            log a warning and let the checkpoint, prerequisite and internal
            checks pass (outside class SL; approval still applies). False
            needs ``acknowledge_unenforced_checks=True``.
        audit_log_path: Path for audit log file
        checkpoint_dir: Directory for checkpoint storage. Adapters that
            share it share its state file (merged under a file lock), not
            their checkpoints: each authorises only its own adapter's calls
        expiry_minutes: The layer's checkpoint maximum age, in minutes:
            more than 0 and at most 30 (STANDARD 1.2.0 section 5.18.6). The
            checkpoint tracker applies it to every checkpoint, one taken
            through ``adapter.checkpoint_tracker`` directly included.
        rate_limit: Per-risk-level rate limit configuration (SEC-010).
        ontology_hash: Expected SHA-256 hash for ontology integrity check (SEC-012).
                      If None, checks for a .sha256 sidecar file.
        output_format: JSON schema for structured output (SDK ``output_format``).
        max_budget_usd: Maximum cost budget in USD (SDK ``max_budget_usd``).
        model: Default model name (SDK ``model``).
        max_turns: Maximum agent turns (SDK ``max_turns``).
        enable_discovery: If True, inject a PreToolUse hook that runs
            capability discovery on user prompts automatically.
        checkpoint_reservation_seconds: How long a call holds the checkpoint
            it reserved if it never reports back. ``None`` (default): until
            the checkpoint expires. A value must be more than 0 and at most
            ``expiry_minutes * 60``. A hold that lapses counts as used.
        approval: What happens to a tool call whose effective
            ``requires_approval`` is true (in the reference ontology:
            ``execute``, ``mutate``, ``send`` and unbound tools), once the
            other checks pass. ``"ask"`` (default): in the permission modes
            of :data:`PROMPTING_PERMISSION_MODES` the PreToolUse hook answers
            ``permissionDecision: "ask"`` with a reason that begins
            ``F502 APPROVAL_REQUIRED:``, so a person decides the call through
            the host's permission flow; in any other mode, and with no
            ``can_use_tool`` callback, the call is refused with F502.
            ``"off"``: the adapter asks for no approval (outside class SL).
        evidence_include_tool_input: If True, evidence anchors keep each
            tool call's input, and a Bash command's text, in their
            metadata, redacted by the store (STANDARD v1.2 §6.7). Off by
            default: inputs can hold credentials.
        evidence_store: The evidence store the adapter writes to (§6.6):
            any :class:`EvidenceStoreProtocol`, such as a durable
            ``JsonlEvidenceStore``. None: a new in-memory ``EvidenceStore``.
        secret_values: The host's own secrets (§6.7), registered with the
            evidence store's and the coordination audit log's redactor so
            they never reach an anchor or a record; the layer's own records
            (its call records, refusals and checkpoints) are redacted with
            them too. Never part of ``recorded_by``.
        grounding: Grounding policies the layer applies to the output of
            each call whose capability one requires (§5.20): one
            :class:`GroundingPolicy` or several. A call's argument names are
            what its ``acs:`` anchors may cite; the layer gives no
            ``evidence_seen`` (a hook does not see the model's request). An
            output that fails is refused with F505, and the call's record is
            ``failed``. They apply to the output of every MCP tool bound to
            a capability (a tool ``create_grounded_mcp_server`` serves
            checks its own result, and the PostToolUse hook checks another
            server's); Claude Code's own tools return no capability output,
            so no policy checks their calls (a warning is logged once per
            such tool).
        call_record_limit: How many call records (and refusals) the adapter
            keeps in memory (``call_records``, ``diagnostics``).
        profiles: Domain profiles applied to every tool call the adapter
            covers (STANDARD 1.2.0 section 5.21), each a loaded profile or
            the path of a profile file (``adapter.profiles``): their
            ``risk_thresholds`` and ``checkpoint_policy`` raise the flags of
            the call's capability, and ``require_human`` and
            ``block_autonomous`` require a person's approval (records carry
            ``person_required``). Their grounding policies
            (``evidence_policy.require_grounding``, with
            ``required_anchor_types`` as kinds) join ``grounding``, and
            their ``minimum_confidence`` fails an output below it with F504:
            both apply to the output of every MCP tool bound to a
            capability (a tool ``create_grounded_mcp_server`` serves checks
            its own result, and the PostToolUse hook checks another
            server's); Claude Code's own tools return no capability output,
            and a warning is logged once for each such tool they would
            cover. Their
            ``allowed_destinations`` are destination policies in force
            beside ``allowed_destinations`` (section 4.4.2). A profile with
            an error refuses the configuration
            (:class:`~grounded_agency.profiles.ProfileError`). Profiles need
            ``approval="ask"``: with approvals off, the approvals they
            require would be skipped. With ``strict_mode=False``, which
            only logs a missing checkpoint, a profile whose
            ``checkpoint_policy`` raises ``requires_checkpoint`` (a value
            other than ``never``) refuses the configuration too.
        snapshots: Where the layer's checkpoints keep their content
            (STANDARD 1.2.0 section 4.4.1): with a
            :class:`~grounded_agency.state.snapshots.FileSnapshotStore`, each
            checkpoint copies the files in its scope, and
            ``adapter.checkpoint_tracker.restore_checkpoint`` puts them back.
            The tracker's state, its marker and the audit log are protected
            in it. None: checkpoints record metadata only.
        allowed_destinations: A destination policy (STANDARD 1.2.0 section
            4.4.2): the patterns a ``send`` call's destination must match.
            With the applied profiles' ``allowed_destinations``, the
            policies in force: a call of a tool that performs ``send`` is
            refused with F504, before approval and the checkpoint, when one
            does not allow the destination its binding's ``destination``
            pointer names, or when the binding names none (the layer cannot
            tell where it sends). None: no policy of the host's own. An
            invalid pattern is a ``ValueError``.
        schema_root: The directory the ontology's ``$ref`` paths are
            relative to (STANDARD 1.2.0 section 4.1.2). Default: the
            directory above the ontology's (the repository root for
            ``schemas/capability_ontology.yaml``). A contract whose ``$ref``
            names nothing there, is cyclic or nests too deep refuses the
            configuration (``ValueError``).
        check_outputs: Whether the result of a call of an MCP tool bound to
            a capability must carry that capability's output and satisfy its
            output contract (STANDARD 1.2.0 sections 5.18.9 and 5.18.10): the
            I-JSON text of the output object as its one text content item,
            with every field the contract requires. A tool that
            ``create_grounded_mcp_server`` serves is checked as it returns;
            a bound tool of another MCP server (``register_mcp_tool``,
            ``load_bindings``) at PostToolUse, which replaces a refused
            result with the refusal. The SDK's server delivers only a
            result's content (and ``is_error``) to the session, so the text is
            the output; a ``structuredContent`` member is not read. A result
            that does not carry the output is the failure of the call that
            ran, R402, recorded against the call. On (default). ``False``
            skips only that check (outside class SL): the grounding policies
            and a minimum confidence still read the output the one text item
            carries. Claude Code's own tools return results in their own
            forms, which carry no capability output, and are never checked.
        sandbox: Whether ``wrap_options`` turns on a strict sandbox for Bash
            when the options carry no sandbox of their own (STANDARD 1.2.0
            section 5.18.3, RFC-0011): on, refusing to run a command when
            the sandbox cannot start, with no route outside it, a network
            limited to ``sandbox_allowed_domains``, and the user's, Claude
            Code's and the layer's credentials out of reach. On (default).
            ``False`` leaves the options without one: every Bash call is
            then its worst case, a gated ``mutate`` and ``send`` that needs
            a checkpoint and approval (still class SL). Options that carry
            their own sandbox (``sandbox``, or a ``sandbox`` member of
            ``settings``) keep it either way.
        sandbox_allowed_domains: The hosts a sandboxed command may reach
            (the sandbox's ``network.allowedDomains``, with
            ``strictAllowlist`` on). Empty (default): none. While a
            destination policy is in force (``allowed_destinations``, a
            profile's), a non-empty list leaves the boundary unverified,
            and every Bash call is its worst case.
        sandbox_deny_paths: More files or directories holding credentials,
            which a sandboxed command and the Read tool may not read, each
            absolute or relative to the home directory (``~/`` too), beside
            those the adapter always denies.
        sandbox_deny_env: More environment variables the sandbox unsets
            for its commands, beside the token variables and every variable
            whose name looks like a credential's.
        acknowledge_unenforced_checks: Must be True for
            ``strict_mode=False``, which is refused (``ValueError``) without
            it: the caller states that calls may run without the checkpoint,
            prerequisite and internal checks they fail. The adapter logs a
            warning when it starts in that mode. Ignored with
            ``strict_mode=True``.
    """

    ontology_path: str = field(default_factory=get_default_ontology_path)
    strict_mode: bool = True
    audit_log_path: str = ".claude/audit.log"
    checkpoint_dir: str = ".checkpoints"
    expiry_minutes: int = MAX_AGE_MINUTES
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    ontology_hash: str | None = None
    output_format: dict[str, Any] | None = None
    max_budget_usd: float | None = None
    model: str | None = None
    max_turns: int | None = None
    enable_discovery: bool = False
    checkpoint_reservation_seconds: float | None = None
    approval: Literal["ask", "off"] = "ask"
    evidence_include_tool_input: bool = False
    call_record_limit: int = 10000
    profiles: Sequence[Mapping[str, Any] | str | os.PathLike[str]] = ()
    schema_root: str | None = None
    evidence_store: EvidenceStoreProtocol | None = None
    secret_values: tuple[str, ...] = ()
    grounding: tuple[GroundingPolicy, ...] = ()
    allowed_destinations: Sequence[str] | None = None
    snapshots: FileSnapshotStore | None = None
    check_outputs: bool = True
    sandbox: bool = True
    sandbox_allowed_domains: Sequence[str] = ()
    sandbox_deny_paths: Sequence[str] = ()
    sandbox_deny_env: Sequence[str] = ()
    acknowledge_unenforced_checks: bool = False

    def __post_init__(self) -> None:
        """Refuse a setting this adapter cannot honour."""
        _check_unenforced_acknowledged(self)
        if isinstance(self.sandbox_allowed_domains, str) or not all(
            isinstance(d, str) and d for d in self.sandbox_allowed_domains
        ):
            raise ValueError("sandbox_allowed_domains must be a sequence of names")
        self.sandbox_allowed_domains = tuple(self.sandbox_allowed_domains)
        for name in ("sandbox_deny_paths", "sandbox_deny_env"):
            value = getattr(self, name)
            if isinstance(value, str) or not all(
                isinstance(v, str) and v for v in value
            ):
                raise ValueError(f"{name} must be a sequence of non-empty strings")
            setattr(self, name, tuple(value))
        if self.approval not in ("ask", "off"):
            raise ValueError(f"approval must be 'ask' or 'off', got {self.approval!r}")
        _check_profiles_asked(self)
        minutes = self.expiry_minutes
        if (
            isinstance(minutes, bool)
            or not isinstance(minutes, (int, float))
            or not 0 < minutes <= MAX_AGE_MINUTES
        ):
            raise ValueError(
                f"expiry_minutes must be more than 0 and at most {MAX_AGE_MINUTES}, "
                f"got {minutes!r}: STANDARD 1.2.0 §5.18.6 caps a checkpoint's "
                f"maximum age at 30 minutes"
            )
        seconds = self.checkpoint_reservation_seconds
        if seconds is not None and not 0 < seconds <= minutes * 60:
            raise ValueError(
                f"checkpoint_reservation_seconds must be more than 0 and at most "
                f"expiry_minutes * 60 ({minutes * 60}), got {seconds!r}"
            )
        if not isinstance(self.call_record_limit, int) or self.call_record_limit < 1:
            raise ValueError(
                f"call_record_limit must be a positive integer, got "
                f"{self.call_record_limit!r}"
            )
        # One policy or several; each was checked against the ontology when
        # it was made (an unknown id is a ValueError naming V101).
        self.grounding = as_policies(self.grounding)  # type: ignore[arg-type]
        if isinstance(self.secret_values, str) or not all(
            isinstance(v, str) for v in self.secret_values
        ):
            raise ValueError("secret_values must be a sequence of strings")
        self.secret_values = tuple(self.secret_values)
        if self.allowed_destinations is not None:
            if isinstance(self.allowed_destinations, str) or not all(
                isinstance(p, str) for p in self.allowed_destinations
            ):
                raise ValueError("allowed_destinations must be a sequence of strings")
            for pattern in self.allowed_destinations:
                try:
                    _core.check_destination_pattern(pattern)
                except ValueError as e:
                    raise ValueError(f"allowed_destinations: {e}") from None
            self.allowed_destinations = tuple(self.allowed_destinations)


def _check_profiles_asked(config: GroundedAgentConfig) -> None:
    """Refuse domain profiles beside ``approval="off"``."""
    if config.profiles and config.approval == "off":
        raise ValueError(
            "domain profiles need approval='ask': with approvals off, the "
            "approvals a profile requires would be skipped (STANDARD 1.2.0 "
            "section 5.21)"
        )


def _check_unenforced_acknowledged(config: GroundedAgentConfig) -> None:
    """Refuse ``strict_mode=False`` the caller has not acknowledged."""
    if not config.strict_mode and config.acknowledge_unenforced_checks is not True:
        raise ValueError(
            "strict_mode=False lets a call run without the checkpoint, "
            "prerequisite and internal checks it fails, which is outside class "
            "SL (STANDARD 1.2.0 section 10.4); pass "
            "acknowledge_unenforced_checks=True to run in that mode"
        )


# An array index as RFC 6901 writes one: ASCII digits, no leading zero
# (str.isdigit takes any Unicode digit, and int() reads `١` as 1).
_POINTER_INDEX = re.compile(r"0|[1-9][0-9]*")


def _json_pointer(value: Any, pointer: str) -> tuple[bool, Any]:
    """The member of ``value`` an RFC 6901 pointer names: ``(found, member)``.
    Not found for a pointer that does not start with `/` or an array index
    RFC 6901 does not write (`01`, `١`), as the Standard Agents binding
    reads one (``atPointer``)."""
    if pointer == "":
        return True, value
    if not pointer.startswith("/"):
        return False, None
    node = value
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif (
            isinstance(node, list)
            and _POINTER_INDEX.fullmatch(token)
            and int(token) < len(node)
        ):
            node = node[int(token)]
        else:
            return False, None
    return True, node


def _error(code: ErrorCode, message: str, location: dict[str, Any]) -> ValidationError:
    return ValidationError(code=code, message=message, location=location)


def _subject(mapping: ToolMapping, tool_name: str) -> str:
    """What a rule applies to: the tool and the capability it performs, or,
    for an unbound tool, the case it is treated as.

    The tool is the subject because a flag can come from the tool's
    declaration and not from the capability (an ``execute`` tool declared
    high-risk needs a checkpoint; ``execute`` does not).
    """
    if mapping is UNCLASSIFIED_TOOL:
        return (
            f"{tool_name} has no binding (STANDARD 1.2.0 §5.18.2) and is treated "
            f"as the strictest case, which"
        )
    return f"{tool_name} (capability '{mapping.capability_id}')"


def _checkpoint_message(
    mapping: ToolMapping, tool_name: str, held_checkpoint: str | None
) -> str:
    """Why a checkpoint-gated tool call may not proceed (F501)."""
    if held_checkpoint is not None:
        return (
            f"{_subject(mapping, tool_name)} requires checkpoint, and checkpoint "
            f"{held_checkpoint} is held by another call in flight. "
            f"Retry {tool_name} after it completes, or take a new checkpoint."
        )
    return (
        f"{_subject(mapping, tool_name)} requires checkpoint, and no valid "
        f"checkpoint is left: each gated call needs its own, and a turn's end "
        f"or its maximum age ends one. Take a checkpoint (git stash create, a "
        f"checkpoint tool, or adapter.create_checkpoint()) "
        f"before using {tool_name}."
    )


def _approval_request(mapping: ToolMapping, tool_name: str, person: bool) -> str:
    """Why a tool call is put to the host's permission flow (F502). When an
    applied profile requires a person (``person``), the reason says so: a
    host's ``can_use_tool`` callback reads it, and only a person's decision
    counts for such a call (STANDARD 1.2.0 section 5.21.3)."""
    if person:
        return text_form(
            _error(
                ErrorCode.APPROVAL_REQUIRED,
                f"{_subject(mapping, tool_name)} requires approval by a person: "
                f"an applied domain profile requires one for it or for a "
                f"binding it invokes (require_human or block_autonomous, "
                f"STANDARD 1.2.0 §5.21.3), so no automatic decision counts. "
                f"It runs only if a person approves this call.",
                {},
            )
        )
    return text_form(
        _error(
            ErrorCode.APPROVAL_REQUIRED,
            f"{_subject(mapping, tool_name)} requires approval. "
            f"It runs only if this call is approved.",
            {},
        )
    )


def _is_allow(result: Any) -> bool:
    """Whether a permission result allows the call: the SDK's
    ``PermissionResultAllow`` (``behavior``) or the fallback type
    (``allowed``). Anything else is not an allow."""
    return (
        getattr(result, "behavior", None) == "allow"
        or getattr(result, "allowed", None) is True
    )


def _cwd_of(input_data: Any) -> str | None:
    """A hook input's `cwd` (the directory the call runs in), when it is a
    non-empty string."""
    cwd = input_data.get("cwd") if isinstance(input_data, dict) else None
    return cwd if isinstance(cwd, str) and cwd else None


def _args_key(args: Any) -> str:
    """A digest of a call's arguments: SHA-256 of their RFC 8785 canonical
    JSON, or, for arguments that are not I-JSON, of a sorted JSON text."""
    from . import _core

    try:
        text = _core.canonical_json(args)
    except ValueError, TypeError:
        text = json.dumps(args, sort_keys=True, default=repr)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now_iso(clock: Callable[[], datetime]) -> str:
    return clock().isoformat()


# A call record's decision as an audit record's status (STANDARD 1.2.0
# section 6.4): an allowed call that has no outcome yet is approved, a call
# put to the host's permission flow is planned until it is decided, and a
# refusal is rejected with its code. A boundary records no action.
_CALL_STATUS = {
    "allowed": "approved",
    "asked": "planned",
    "refused": "rejected",
    "ran": "executed",
    "failed": "failed",
}

# The call record members an audit record holds as its own members; every
# other member is kept under ``details``.
_CALL_MAPPED = frozenset(
    {"seq", "at", "tool", "capability", "call", "checkpoint_id", "recorded_by"}
)


def call_action_record(entry: dict[str, Any], scope: str) -> dict[str, Any] | None:
    """One of the adapter's ``call_records`` as an audit record (STANDARD
    1.2.0 section 6.4), the shape the layer exports its records in.

    ``scope`` names the layer scope (section 5.18.5): it is the record's
    ``run_id`` and prefixes its ``action_id``, ``<scope>/<seq>``. A refusal is
    ``rejected`` with its diagnostic's ``code``; a call the host's permission
    flow approved in its session has ``approval`` with ``mode: in_session``
    and the digest of what was shown (section 5.18.7). A call an applied
    domain profile required a person for has ``person_required`` (section
    5.21.3), and a failure's reason is ``reason_code`` (section 5.19.7).
    ``recorded_by`` is the layer's, as the call record holds it. Every other
    member of the call record (``decision``, ``permission_mode``,
    ``diagnostic``, ...) is kept under ``details``. Returns None for a
    boundary entry, which records no action.
    """
    status = _CALL_STATUS.get(entry.get("decision", ""))
    if status is None:
        return None
    tool = entry["tool"]
    record: dict[str, Any] = {
        "action_id": f"{scope}/{entry['seq']}",
        "run_id": scope,
        "timestamp": entry["at"],
        "actor": "agent",
        "intent": f"{tool} call",
        "status": status,
        "tool": tool,
    }
    if entry.get("capability"):
        record["capability"] = entry["capability"]
    if entry.get("call"):
        record["call_id"] = entry["call"]
    if entry.get("checkpoint_id"):
        record["checkpoint_id"] = entry["checkpoint_id"]
    diagnostic = entry.get("diagnostic")
    if isinstance(diagnostic, dict) and diagnostic.get("code"):
        record["code"] = diagnostic["code"]
    mapped = set(_CALL_MAPPED)
    if isinstance(entry.get("reason"), str):
        # The failure's reason token (section 5.19.7), as a step's record
        # holds it.
        record["reason_code"] = entry["reason"]
        mapped.add("reason")
    if entry.get("person_required") is True:
        # An applied domain profile required a person for the call
        # (section 5.21.3): an ActionRecord member, as a step's record holds it.
        record["person_required"] = True
        mapped.add("person_required")
    if entry.get("approvers") == ["in_session"] and entry.get("digest"):
        record["approval"] = {
            "digest": entry["digest"],
            "decision": "approved",
            "mode": "in_session",
        }
        mapped |= {"approvers", "digest"}
    details = {k: v for k, v in entry.items() if k not in mapped}
    if details:
        record["details"] = details
    record["recorded_by"] = dict(entry["recorded_by"])
    return record


# Claude Code's built-in tools that read from a host the model names, with
# the JSON Pointer of that host's URL in their input: while a destination
# policy is in force, the URL must be one the policies allow (section
# 4.4.2; the maintainer's decision of 3 December 2026). WebSearch is not
# here: it asks the search provider Claude Code uses, a host the model does
# not choose. ReadMcpResourceTool asks the MCP server its configuration
# names; what that server does with the URI is the server's binding.
_READ_DESTINATIONS: dict[str, str] = {"WebFetch": "/url"}


@dataclass
class GroundedAgentAdapter:
    """
    Adapts Claude Agent SDK to use Grounded Agency safety patterns.

    The adapter is a safety layer (STANDARD 1.2.0 section 5.18). It wraps
    SDK options to inject:
    1. A PreToolUse hook and a permission callback that apply the rate
       limit (F504), prerequisites (F501, F503, V102), the checkpoint rule
       (F501, one checkpoint per gated call) and approval (F502) to every
       call, and refuse with R407 when a check cannot complete
    2. PostToolUse hooks that collect evidence anchors, record the
       checkpoint a successful state-saving call took, and use up a
       checkpoint a call that ran still held
    3. A Stop hook: the end of any served session's turn is an execution
       boundary

    Every call the layer allows or refuses is recorded in ``call_records``
    with ``recorded_by`` (the layer's name, version and a digest of its
    configuration and bindings); every refusal is a §9.8 diagnostic in
    ``diagnostics`` and reaches the model as its text form,
    ``F501 CHECKPOINT_REQUIRED: ...``.

    Example:
        adapter = GroundedAgentAdapter(GroundedAgentConfig(strict_mode=True))

        # Create checkpoint before mutations
        adapter.create_checkpoint(["*.py"], "Before refactoring")

        # Wrap SDK options. base_options carries the host's can_use_tool
        # callback, which decides the calls that require approval.
        options = adapter.wrap_options(base_options)

        # Now a mutation that callback approves is allowed
        async with ClaudeSDKClient(options) as client:
            await client.query("Refactor the handler...")
    """

    config: GroundedAgentConfig = field(default_factory=GroundedAgentConfig)
    orchestrator: OrchestrationRuntime | None = None
    clock: Callable[[], datetime] | None = None
    registry: CapabilityRegistry = field(init=False)
    mapper: ToolCapabilityMapper = field(init=False)
    checkpoint_tracker: CheckpointTracker = field(init=False)
    evidence_store: EvidenceStoreProtocol = field(init=False)
    rate_limiter: RateLimiter = field(init=False)
    cost_summary: CostSummary = field(init=False)

    def __post_init__(self) -> None:
        """Initialize components after dataclass creation."""
        # The configuration is mutable: check the acknowledgement again for
        # one changed since it was made, and profiles beside approvals off.
        _check_unenforced_acknowledged(self.config)
        _check_profiles_asked(self.config)
        if not self.config.strict_mode:
            logger.warning(
                "strict_mode=False (acknowledged): calls run without the "
                "checkpoint, prerequisite and internal checks they fail, "
                "outside class SL"
            )
        # SEC-012: Verify ontology integrity before loading
        if not verify_ontology_integrity(
            self.config.ontology_path, self.config.ontology_hash
        ):
            raise ValueError(
                f"SEC-012: Ontology integrity check failed for "
                f"{self.config.ontology_path}. File may have been tampered with."
            )
        self.registry = CapabilityRegistry(self.config.ontology_path)
        # Load now, so an ontology that cannot be read fails here and not
        # at the first tool call.
        _ = self.registry.ontology
        self._schema_root = (
            Path(self.config.schema_root)
            if self.config.schema_root is not None
            else Path(self.config.ontology_path).resolve().parent.parent
        )
        # The core loads the ontology too, resolving every contract's $ref:
        # one outside the schema dialect refuses the configuration, as it
        # refuses the validator and the executor (STANDARD 1.2.0 section
        # 4.1.2).
        core = _core.Validator(str(self.config.ontology_path), str(self._schema_root))
        # Domain profiles (STANDARD 1.2.0 section 5.21), checked against the
        # adapter's ontology; an error refuses the configuration, and so
        # does (strict_mode=False only logs a missing checkpoint) a raised
        # checkpoint requirement (section 5.21.4). A grounding policy and a
        # minimum confidence are in force on the outputs the layer receives
        # (the MCP tools' bound to a capability), and reported for each other
        # tool whose calls they would check (_warn_unchecked_output, section
        # 5.21.4).
        self.profiles = AppliedProfiles(self.config.profiles, validator=core)
        # The destination policies in force for send calls (section 4.4.2):
        # the configuration's, then each applied profile's (5.21.3).
        # The configuration is mutable: the policies set on it are read
        # here, once, and a change made later is not in force (security
        # round 12 #6); the records' digest names these copies.
        self._allowed_destinations: list[str] | None = (
            list(self.config.allowed_destinations)
            if self.config.allowed_destinations is not None
            else None
        )
        self._destinations: list[list[str]] = [
            *(
                [self._allowed_destinations]
                if self._allowed_destinations is not None
                else []
            ),
            *(list(p) for p in self.profiles.destinations),
        ]
        if not self.config.strict_mode:
            self.profiles.refuse_unapplied(
                ("checkpoints",), "this adapter with strict_mode=False"
            )
        # Whether a profile raises a checkpoint requirement: then
        # strict_mode=False set later is not in force (_strict; security
        # round 12 #5).
        try:
            self.profiles.refuse_unapplied(("checkpoints",), "")
            self._profiles_need_strict = False
        except ProfileError:
            self._profiles_need_strict = True
        self.mapper = ToolCapabilityMapper(self.registry, profiles=self.profiles)
        # The grounding policies the layer applies to call outputs (section
        # 5.20): the configuration's, then one per applied profile with
        # require_grounding, whose kinds are its required_anchor_types
        # (section 5.21.3).
        from_profiles = (
            GroundingPolicy.from_profile(g) for g in self.profiles.grounding
        )
        self._config_grounding: tuple[GroundingPolicy, ...] = tuple(
            self.config.grounding
        )
        self._grounding: tuple[GroundingPolicy, ...] = (
            *self._config_grounding,
            *(p for p in from_profiles if p is not None),
        )
        now: Callable[[], datetime] = self.clock or (lambda: datetime.now(UTC))
        self._now = now
        # The layer's redactor (STANDARD v1.2 §6.7): what it recognises as a
        # secret, the host's own values included. Its records, refusals and
        # evidence are redacted with it, and persist and audit calls whose
        # data holds a credential are refused (§5.18.10).
        self.redactor = Redactor(self.config.secret_values)
        # The layer's log lines are redacted with its secrets too.
        LOG_REDACTION.add(self.redactor)
        # The tracker enforces the layer's maximum age on every checkpoint,
        # one taken through its own API or read back from its state file
        # included (STANDARD 1.2.0 section 5.18.6). Its checkpoints are
        # records of the calls that took them, whose reason and scope a
        # model may write: it redacts them with the layer's redactor (§6.7).
        # The expiry, the reservation and the rate limits are fixed here:
        # one set later on the configuration is not in force, and the
        # records' digest names these (security round 12 #6).
        self._expiry_minutes: float = self.config.expiry_minutes
        self._reservation_seconds = self.config.checkpoint_reservation_seconds
        self.checkpoint_tracker = CheckpointTracker(
            self.config.checkpoint_dir,
            reservation_seconds=self._reservation_seconds,
            clock=now,
            max_age_minutes=self._expiry_minutes,
            snapshots=self.config.snapshots,
            redactor=self.redactor,
        )
        # ``is None``, not ``or``: an empty store is falsy (``len`` 0) and is
        # still the store the host gave.
        self.evidence_store = (
            self.config.evidence_store
            if self.config.evidence_store is not None
            else EvidenceStore(redactor=self.redactor)
        )
        if self.config.snapshots is not None:
            # The record of what happened is never within a rollback's
            # reach (section 4.4.1): the plugin's .claude/ and .audit/
            # always are out of it; this covers an audit log the
            # configuration moved elsewhere and an evidence store kept in a
            # file (a restore would rewind it and swap the file under the
            # store's open descriptor, losing every later record).
            self.config.snapshots.protect(self.config.audit_log_path)
            evidence_path = getattr(self.evidence_store, "path", None)
            if isinstance(evidence_path, (str, os.PathLike)):
                self.config.snapshots.protect(os.fspath(evidence_path))
        self._register_secrets()
        self._rate_limit = replace(self.config.rate_limit)
        self.rate_limiter = RateLimiter(self._rate_limit)
        # The layer's records (STANDARD 1.2.0 section 5.18.8). History
        # counts from the adapter's start: one adapter is one scope.
        self._started_at = now()
        started_at = self._started_at
        # `git stash pop|apply <commit>` is a rollback only for a commit a
        # checkpoint of this scope recorded, run in the git directory and
        # the work tree that checkpoint was taken in (section 5.18.3).
        self.mapper.is_checkpoint_commit = lambda commit, git_dir, work_tree: (
            self.checkpoint_tracker.has_commit(
                commit, since=started_at, git_dir=git_dir, work_tree=work_tree
            )
        )
        self._state_lock = threading.Lock()
        # The boundary each wrap_options call verified (_note_boundary).
        self._wrapped_boundaries: list[_WrappedBoundary] = []
        self._wrapped_options: list[tuple[Callable[[], Any], str]] = []
        # Copies of wrapped options passed to wrap_options again, each with
        # the callback it held then (_note_wrapped_again).
        self._wrapped_again: list[tuple[Callable[[], Any], Any]] = []
        self._last_source_faults = ""
        self._executed: set[str] = set()
        # Calls this layer allowed, by (tool, digest of the arguments), not
        # yet run, each with its call id (tool_use_id) when it has one, in
        # the order allowed: what a grounded MCP tool checks (take_allowed).
        # A call enters only when it is allowed: the PreToolUse hook's pass,
        # or the permission callback's allow of a call the hook asked about,
        # never the ask itself (section 5.18.7).
        self._allowed: dict[tuple[str, str], list[str | None]] = {}
        # Calls the PreToolUse hook asked about and no decision has reached
        # this layer for yet, keyed as _allowed: the permission callback
        # allows only a call the hook passed or asked about.
        self._asked_calls: dict[tuple[str, str], list[str | None]] = {}
        # Calls whose outcome a grounded MCP tool recorded (an F505 refusal
        # of its output, section 5.20): the post-call hooks do not record
        # it again.
        self._outcome_recorded: set[str] = set()
        # What the PreToolUse hook checked of each call it passed or asked
        # about, by call id (_HookCheck): the input's digest, the call's
        # directory and the time of the ask. Kept until the call reports
        # back or the permission callback refuses it; an execution boundary
        # does not clear it (it records what was checked, and authorises
        # nothing). Bounded by _HOOK_CHECK_LIMIT, oldest first.
        self._hook_checks: OrderedDict[str, _HookCheck] = OrderedDict()
        # Whether the operating-system boundary held when the PreToolUse
        # hook classified each Bash call, by call id: a call classified
        # after it ran is its worst case unless the boundary was verified
        # before it ran (STANDARD 1.2.0 section 5.18.3), so that no
        # checkpoint or prerequisite is read from the text of a call that
        # ran unrelaxed. Bounded by _HOOK_CHECK_LIMIT, oldest first.
        self._bash_boundary: OrderedDict[str, bool] = OrderedDict()
        # The tools create_grounded_mcp_server serves, which check their own
        # output (section 5.20); the PostToolUse hook checks other servers'
        # bound MCP tools. Tools a policy would check but whose results carry
        # no capability output (Claude Code's own), warned about once each.
        self._grounded_tools: set[str] = set()
        self._ungrounded_warned: set[str] = set()
        self.call_records: deque[dict[str, Any]] = deque(
            maxlen=self.config.call_record_limit
        )
        # Each call record's number in this scope, from 1: the audit
        # record's action_id (export_action_records).
        self._record_seq = 0
        self.diagnostics: deque[ValidationError] = deque(
            maxlen=self.config.call_record_limit
        )

        # recorded_by's digest, by what it was computed from.
        self._config_digest: tuple[tuple[int, str], str] | None = None

        # Lazy-initialized by _get_or_create_workflow_engine
        self._workflow_engine: Any = None

        # Initialize cost tracking (import here to avoid circular import)
        from .query import CostSummary

        self.cost_summary = CostSummary()
        if self.profiles:
            # Every record's digest covers the profiles: one that has no
            # I-JSON form refuses the configuration here, not at a record.
            _ = self.recorded_by

    def _register_secrets(self) -> None:
        """Register ``config.secret_values`` with the evidence store's and
        the coordination audit log's redactor (§6.7). A component that uses
        the shared default redactor gets the layer's, so the values never
        reach a redactor other adapters share."""
        values = self.config.secret_values
        if not values:
            return
        components: list[Any] = [self.evidence_store]
        if self.orchestrator is not None:
            components.append(self.orchestrator.audit_log)
        for component in components:
            redactor = getattr(component, "redactor", None)
            if redactor is None:
                logger.warning(
                    "%s has no redactor; the registered secrets do not reach it",
                    type(component).__name__,
                )
                continue
            if redactor is DEFAULT_REDACTOR:
                component.redactor = self.redactor
            elif redactor is not self.redactor:
                for v in values:
                    redactor.add_secret(v)

    def _destination_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None, args: Any
    ) -> str | None:
        """The F504 refusal of a call of a tool that performs ``send`` whose
        destination a destination policy in force does not allow, or whose
        destination this layer cannot tell (section 4.4.2, 5.18.10): read
        at the binding's ``destination`` pointer. A call of an unbound tool
        is refused too: this layer cannot tell whether or where it sends
        (section 5.18.2). So is a composite that invokes, transitively, a
        binding that performs ``send`` or an unbound tool: this layer does
        not see a tool's nested calls (section 5.18.4), so it cannot tell
        where they send.
        None for any other call, and when no policy is in force. The
        destination is not repeated: it is in the call's input (section
        6.7)."""
        if not self._destinations:
            return None
        if mapping is UNCLASSIFIED_TOOL:
            return self._refuse(
                ErrorCode.CONSTRAINT_VIOLATED,
                mapping,
                tool,
                call,
                f"{tool} has no binding, so this layer cannot tell whether or "
                f"where it sends, and no destination policy in force can allow "
                f"it (STANDARD 1.2.0 §4.4.2, §5.18.2)",
            )
        if "send" in mapping.capabilities:
            refusal = self._direct_destination_refusal(mapping, tool, call, args)
            if refusal is not None:
                return refusal
        if tool in _READ_DESTINATIONS:
            refusal = self._read_destination_refusal(mapping, tool, call, args)
            if refusal is not None:
                return refusal
        senders = self.mapper.invoked_senders(mapping)
        if not senders:
            return None
        return self._refuse(
            ErrorCode.CONSTRAINT_VIOLATED,
            mapping,
            tool,
            call,
            f"{tool} invokes {', '.join(senders)}, which may send, and this "
            f"layer does not see a tool's nested calls, so it cannot tell where "
            f"they go and no destination policy in force can allow them "
            f"(STANDARD 1.2.0 §4.4.2, §5.18.4)",
        )

    def _read_destination_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None, args: Any
    ) -> str | None:
        """:meth:`_destination_refusal` for a built-in tool that reads from a
        host the model names (:data:`_READ_DESTINATIONS`: ``WebFetch``'s
        ``url``). It stays a read, with no checkpoint or approval, but the
        request it makes carries what the model put in the URL (its query
        string) to that host, so while a destination policy is in force the
        URL must be one the policies allow, matched as a send's destination
        is (the maintainer's decision of 3 December 2026)."""
        found, value = _json_pointer(args, _READ_DESTINATIONS[tool])
        if not found or not isinstance(value, str):
            return self._refuse(
                ErrorCode.CONSTRAINT_VIOLATED,
                mapping,
                tool,
                call,
                f"{tool} reads from a host the call names, and this layer cannot "
                f"tell which: its argument at {_READ_DESTINATIONS[tool]!r} is not "
                f"a string, so no destination policy in force can allow it "
                f"(STANDARD 1.2.0 §4.4.2)",
            )
        if _core.destination_allowed(self._destinations, value):
            return None
        return self._refuse(
            ErrorCode.CONSTRAINT_VIOLATED,
            mapping,
            tool,
            call,
            f"{tool} reads from a URL the destination policies in force do not "
            f"allow (STANDARD 1.2.0 §4.4.2)",
        )

    def _direct_destination_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None, args: Any
    ) -> str | None:
        """:meth:`_destination_refusal` for the call's own ``send``."""
        found, value = (
            _json_pointer(args, mapping.destination)
            if mapping.destination is not None
            else (False, None)
        )
        if not found or not isinstance(value, str):
            if tool == "Bash":
                # The classifier's worst case includes send (section 5.18.3).
                sends, why = "may send", "a command line names no destination it reads"
            elif mapping.destination is None:
                sends, why = "sends", "its binding names no destination argument"
            else:
                sends = "sends"
                why = f"its argument at {mapping.destination!r} is not a string"
            return self._refuse(
                ErrorCode.CONSTRAINT_VIOLATED,
                mapping,
                tool,
                call,
                f"{tool} {sends}, and this layer cannot tell where: {why}, so no "
                f"destination policy in force can allow it (STANDARD 1.2.0 §4.4.2)",
            )
        if _core.destination_allowed(self._destinations, value):
            return None
        return self._refuse(
            ErrorCode.CONSTRAINT_VIOLATED,
            mapping,
            tool,
            call,
            f"{tool} sends to a destination the destination policies in force do "
            f"not allow (STANDARD 1.2.0 §4.4.2)",
        )

    def _secret_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None, args: Any
    ) -> str | None:
        """The F504 refusal of a ``persist`` call whose data, or an
        ``audit`` call whose record, holds a secret the layer recognises
        (§5.18.10, §6.7): refused, not redacted, since memory is read back
        as fact. None for any other call."""
        capabilities = set(mapping.capabilities) & {"persist", "audit"}
        if not capabilities or not self.redactor.holds_credential(args):
            return None
        what = (
            "the data it would store"
            if "persist" in capabilities
            else "the record it would append"
        )
        return self._refuse(
            ErrorCode.CONSTRAINT_VIOLATED,
            mapping,
            tool,
            call,
            f"{what} holds what looks like a credential; persist where the "
            f"secret is kept, or cite it by reference, not the secret "
            f"(STANDARD v1.2 §6.7)",
        )

    # ------------------------------------------------------------------
    # Grounding of call outputs (STANDARD v1.2 section 5.20)
    # ------------------------------------------------------------------

    @property
    def _checks_call_outputs(self) -> bool:
        """Whether :meth:`check_call_output` applies any rule: a grounding
        policy (the configuration's or an applied profile's, section 5.21.3)
        or the profiles' minimum confidence."""
        return bool(self._grounding) or self.profiles.minimum_confidence is not None

    def check_call_output(
        self,
        tool: str,
        args: Any,
        output: Any,
        call: str | None = None,
    ) -> str | None:
        """Apply the grounding policies (``config.grounding``, then the
        applied profiles', section 5.21.3) and the profiles' minimum
        confidence to a call's output (§5.20 *Hosts outside a workflow*).
        The call's argument names are the references it binds (an
        ``acs:<argument>`` anchor may cite one), and no ``evidence_seen`` is
        given. Returns the refusal's text form (F505, or F504 with reason
        ``below_minimum_confidence`` or ``invalid_confidence``, kept in
        ``diagnostics`` and a call record) when the output fails, else None.
        Grounding is checked first, as the executor checks it. ``output``
        that is not an object fails a grounding policy as an output with no
        anchors; it has no confidence for a minimum to check."""
        fault = self._output_fault(tool, args, output)
        return None if fault is None else self._fail_call(*fault, call=call)

    def _output_fault(self, tool: str, args: Any, output: Any) -> _Fault | None:
        """What :meth:`check_call_output` refuses ``output`` with, without
        recording it."""
        if not self._checks_call_outputs:
            return None
        minimum = self.profiles.minimum_confidence
        mapping = self.mapper.map_tool(tool, args if isinstance(args, dict) else {})
        capability = mapping.capability_id if mapping is not UNCLASSIFIED_TOOL else None
        if not capability:
            return None
        # Each capability the call performs, its additional ones too, is a
        # C in turn (STANDARD 1.2.0 section 5.21.3): a policy that requires
        # any of them applies to the call's output.
        required = [
            c
            for c in mapping.capabilities
            if any(p.requires(c) for p in self._grounding)
        ]
        policies = [
            p
            for p in self._grounding
            if any(p.requires(c) for c in mapping.capabilities)
        ]
        if not policies and minimum is None:
            return None
        bound = [
            k
            for k in (args if isinstance(args, dict) else {})
            if isinstance(k, str) and _IDENTIFIER.fullmatch(k)
        ]
        message: str | None = None
        code = ErrorCode.PROVENANCE_MISSING
        reason: str | None = None
        if policies and not isinstance(output, dict):
            message = (
                f"{tool}'s result holds no {capability} output (section 5.18.9), "
                "so nothing grounds it, and a grounding policy requires "
                f"{required[0]} (section 5.20)"
            )
        else:
            for policy in policies:
                result = check_output(output, policy, bound_refs=bound)
                if not result.ok:
                    message = f"{tool}'s output: {result.message}"
                    break
        if message is None and minimum is not None:
            fault = _core.check_confidence(output, minimum)
            if fault is not None:
                message = f"{tool}'s output: {fault['message']} (section 5.21.3)"
                code = ErrorCode.CONSTRAINT_VIOLATED
                reason = fault["reason"]
        if message is None:
            return None
        return _Fault(code, mapping, tool, message, reason)

    def check_call_result(
        self,
        tool: str,
        args: Any,
        result: Any,
        call: str | None = None,
    ) -> str | None:
        """Check the result of a call that has run, as the session reads
        it: its capability output and the output rules (STANDARD 1.2.0
        sections 5.18.9, 5.18.10, 5.20, 5.21.3), in the executor's order.
        ``create_grounded_mcp_server``'s tools call it with their result; the
        PostToolUse hook calls it for a bound tool of another MCP server
        (:meth:`_host_result_fault`).

        1. With ``config.check_outputs``, the result must carry the
           capability's output as the session reads it
           (:func:`~grounded_agency.capabilities.output.tool_result_output`:
           the I-JSON text of the output object as its one text item; the
           SDK's server does not deliver ``structuredContent``) and satisfy
           the capability's output contract; otherwise R402.
        2. Then :meth:`check_call_output`: the grounding policies (F505) and
           the profiles' minimum confidence (F504), on that output.

        An error result carries no output and is passed on: the call
        failed, and the post-call hooks record it. Only a result whose
        ``is_error`` is ``True`` skips the checks; any other value is
        checked, and a result the session receives as an error all the same
        (``1``, ``"true"``) is passed on redacted
        (:meth:`_redacted_error_result`). A tool with no capability (unbound) has
        no output contract. With ``check_outputs`` off (outside class SL)
        step 1 is skipped, and step 2 reads the output the one text item
        carries, the text the session reads (:meth:`_unchecked_output`).
        Returns the refusal's text form, recorded against ``call`` as the
        failure of the call that ran (decision ``failed``), or None."""
        fault = self._result_fault(tool, args, result)
        return None if fault is None else self._fail_call(*fault, call=call)

    def _result_fault(self, tool: str, args: Any, result: Any) -> _Fault | None:
        """What :meth:`check_call_result` refuses ``result`` with, without
        recording it. The same result gives the same answer, so hooks that
        run side by side on one result agree on it."""
        if isinstance(result, dict) and result.get("is_error") is True:
            return None
        if not self.config.check_outputs:
            if not self._checks_call_outputs or not isinstance(result, dict):
                return None
            return self._output_fault(
                tool, args, self._unchecked_output(tool, args, result)
            )
        mapping = self.mapper.map_tool(tool, args if isinstance(args, dict) else {})
        capability = mapping.capability_id if mapping is not UNCLASSIFIED_TOOL else None
        if not capability:
            return None
        from .capabilities.output import CapabilityOutputError, tool_result_output

        try:
            output = tool_result_output(capability, result, self.registry)
        except CapabilityOutputError as e:
            return _Fault(
                ErrorCode.EXECUTION_FAILED,
                mapping,
                tool,
                f"{tool}'s result: {e.error.message} (section 5.18.9)",
            )
        return self._output_fault(tool, args, output)

    def _unchecked_output(
        self, tool: str, args: Any, result: dict[str, Any]
    ) -> dict[str, Any] | None:
        """The output of a result with ``check_outputs`` off: the object
        its one text item carries (the text the session reads, as I-JSON),
        read without the output contract, which is the check this setting
        skips, else None. The grounding policies and a minimum confidence
        read it as it is: a ``confidence`` that is not a number from 0 to 1
        is refused even where another field of the contract is wrong
        (section 5.21.3). A ``structuredContent`` member is not delivered to
        the session and is not read."""
        texts = [
            c.get("text")
            for c in result.get("content") or []
            if isinstance(c, dict) and c.get("type") == "text"
        ]
        mapping = self.mapper.map_tool(tool, args if isinstance(args, dict) else {})
        capability = mapping.capability_id if mapping is not UNCLASSIFIED_TOOL else None
        if len(texts) != 1 or not isinstance(texts[0], str) or not capability:
            return None
        from .capabilities.output import CapabilityOutputError, decode_capability_output

        try:
            return decode_capability_output(
                capability, texts[0], self.registry, contract=False
            )
        except CapabilityOutputError:
            return None

    def _checks_host_result(self, tool: str, mapping: ToolMapping) -> bool:
        """Whether this layer checks the result of a call of ``tool`` at
        PostToolUse: a tool of an MCP server that ``create_grounded_mcp_server``
        does not serve (another server, or one served with
        ``require_layer=False``), bound to a capability. Its result reaches
        the hook as the MCP result the session reads, and the hook can
        replace it (sections 5.18.9, 5.18.10). A served tool checks its own
        result (:meth:`check_call_result`); a control-only or unbound tool
        has no output contract; Claude Code's own tools return results in
        their own forms, which carry no capability output."""
        if not tool.startswith("mcp__"):
            return False
        if mapping is UNCLASSIFIED_TOOL or mapping.control or not mapping.capability_id:
            return False
        with self._state_lock:
            return tool not in self._grounded_tools

    def _may_check_host_result(self, tool: str, args: Any) -> bool:
        """:meth:`_checks_host_result` for a call whose mapping may not be
        readable: an MCP tool whose mapping fails counts as checked, so a
        hook that cannot finish fails closed (section 5.18.8)."""
        if not tool.startswith("mcp__"):
            return False
        try:
            mapping = self.mapper.map_tool(tool, args if isinstance(args, dict) else {})
            return self._checks_host_result(tool, mapping)
        except Exception:
            return True

    def _host_result_fault(self, tool: str, args: Any, response: Any) -> _Fault | None:
        """What the PostToolUse hook refuses the result of a call with
        (:meth:`_checks_host_result`), without recording it: the result as
        the hook receives it (``tool_response``: the content items, or a
        result that holds them) checked as :meth:`check_call_result` checks
        a served tool's. The same input gives the same answer, so the hooks
        that run side by side on one result (the checkpoint recorder and the
        post-call recorder) agree on it."""
        mapping = self.mapper.map_tool(tool, args if isinstance(args, dict) else {})
        if not self._checks_host_result(tool, mapping):
            return None
        return self._result_fault(tool, args, _mcp_tool_result(response))

    def _redacted_error_result(self, result: Any) -> dict[str, Any] | None:
        """An MCP tool's error result (``is_error``) with every secret in it
        replaced (STANDARD 1.2.0 section 6.7: a returned error carries no
        secret, as the Standard Agents binding redacts a non-success
        result), or None when it is not an error result or holds nothing to
        replace. A success is the tool's output and is left as it is.

        A result is redacted as an error unless its ``is_error`` and
        ``isError`` are absent, ``None`` or ``False``: the SDK reads the
        member as a lax boolean, so ``1``, ``"true"`` or ``"yes"`` reach the
        session as an error. A value it reads as false (``0``, ``"false"``)
        is redacted too: the rule errs toward replacing."""
        if not isinstance(result, dict) or all(
            result.get(member) is None or result.get(member) is False
            for member in ("is_error", "isError")
        ):
            return None
        redacted, pointers = self.redactor.redact(result)
        return redacted if pointers else None

    def _refuses_host_result(self, tool: str, args: Any, response: Any) -> bool:
        """Whether the PostToolUse hook refuses this result: the checkpoint
        recorder's test (a call whose output is refused takes no
        checkpoint, section 5.18.6)."""
        return self._host_result_fault(tool, args, response) is not None

    def _fail_call(
        self,
        code: ErrorCode,
        mapping: ToolMapping,
        tool: str,
        message: str,
        reason: str | None = None,
        *,
        call: str | None,
        checkpoint_id: str | None = None,
        **details: Any,
    ) -> str:
        """Refuse the output of a call that has run (sections 5.18.10,
        5.20): its outcome is a failure with the code, recorded against the
        call, not a refusal of a call that did not run. The post-call hooks
        do not record it again. A call whose output is refused has failed:
        it takes no checkpoint (§5.18.6) and is not a prerequisite that ran
        (§5.18.5)."""
        text = self._refuse(
            code,
            mapping,
            tool,
            call,
            message,
            outcome="failed",
            reason=reason,
            checkpoint_id=checkpoint_id,
            **details,
        )
        if call is not None:
            with self._state_lock:
                self._outcome_recorded.add(call)
        return text

    def _unheld_call_refusal(self, mapping: ToolMapping, tool: str) -> str:
        """The refusal of a call that needs a checkpoint and carries no
        ``tool_use_id``: F501 when no valid checkpoint exists, as for any
        call; else R407, since this layer cannot hold one for a call it
        cannot name (section 5.18.6)."""
        if not self.checkpoint_tracker.has_valid_checkpoint():
            return self._refuse(
                ErrorCode.CHECKPOINT_REQUIRED,
                mapping,
                tool,
                None,
                _checkpoint_message(mapping, tool, None),
            )
        return self._refuse(
            ErrorCode.SAFETY_CHECK_FAILED,
            mapping,
            tool,
            None,
            f"{tool} has no tool_use_id, so this layer cannot hold a checkpoint for it",
        )

    def _take_outcome_recorded(self, call: str | None) -> bool:
        """Whether a grounded MCP tool already recorded ``call``'s outcome
        (and forget it)."""
        if call is None:
            return False
        with self._state_lock:
            if call in self._outcome_recorded:
                self._outcome_recorded.discard(call)
                return True
            return False

    def _strict(self) -> bool:
        """Whether a call that fails a check is refused.

        The configuration is mutable, so ``strict_mode`` is read when a
        call is decided. ``strict_mode=False`` without
        ``acknowledge_unenforced_checks=True``, set after the configuration
        was made, keeps the checks enforced, and so does one set beside an
        applied profile that raises a checkpoint requirement, which the
        adapter refuses with strict_mode=False when it is built (security
        round 12 #5)."""
        return (
            bool(self.config.strict_mode)
            or self.config.acknowledge_unenforced_checks is not True
            or self._profiles_need_strict
        )

    def _approval(self) -> str:
        """The approval setting in force: read when a call is decided, but
        ``"ask"`` while profiles are applied, which the adapter refuses
        beside ``approval="off"`` when it is built (security round 12 #5)."""
        return "ask" if self.profiles else self.config.approval

    # ------------------------------------------------------------------
    # Records (STANDARD 1.2.0 section 5.18.8)
    # ------------------------------------------------------------------

    @property
    def recorded_by(self) -> dict[str, Any]:
        """The layer and its configuration, as every record names it: name,
        version and ``config_sha256``, the SHA-256 of the canonical JSON of
        the settings and bindings that decide a call.

        The digest is computed again only when a setting or a binding
        changed, not for every record."""
        from . import __version__, _core

        settings: dict[str, Any] = {
            "strict_mode": self._strict(),
            "approval": self._approval(),
            "expiry_minutes": self._expiry_minutes,
            "checkpoint_reservation_seconds": self._reservation_seconds,
            # The host policy behind F504 refusals (section 5.18.8).
            "rate_limit": {
                "high_rpm": self._rate_limit.high_rpm,
                "medium_rpm": self._rate_limit.medium_rpm,
                "low_rpm": self._rate_limit.low_rpm,
                "burst_multiplier": self._rate_limit.burst_multiplier,
            },
            "ontology_version": self.registry.version,
            "prompting_modes": sorted(PROMPTING_PERMISSION_MODES),
        }
        if self.profiles:
            # The applied profiles decide calls too (section 5.21).
            settings["profiles"] = self.profiles.documents
        if self._config_grounding:
            # The policies behind F505 refusals (section 5.20), as the
            # adapter was built with them; no secret value is ever part of
            # the configuration's digest.
            settings["grounding"] = [p.to_dict() for p in self._config_grounding]
        if self._allowed_destinations is not None:
            # The host policy behind F504 refusals of sends (section 4.4.2),
            # as the adapter was built with it.
            settings["allowed_destinations"] = list(self._allowed_destinations)
        if not self.config.check_outputs:
            # Results pass on unchecked (no R402, section 5.18.10); the
            # default, checked, leaves the digest as it was.
            settings["check_outputs"] = False
        key = (self.mapper.records_revision, _core.canonical_json(settings))
        cached = self._config_digest
        if cached is not None and cached[0] == key:
            digest = cached[1]
        else:
            # Every loaded binding is I-JSON (section 5.14): a record that is
            # not does not load (S303), so this cannot fail on one.
            config = {**settings, "bindings": self.mapper.records}
            digest = hashlib.sha256(
                _core.canonical_json(config).encode("utf-8")
            ).hexdigest()
            self._config_digest = (key, digest)
        return {
            "name": "grounded_agency.adapter",
            "version": __version__,
            "config_sha256": digest,
        }

    def _record(
        self,
        decision: str,
        tool: str,
        mapping: ToolMapping | None,
        call: str | None,
        **details: Any,
    ) -> None:
        """Append one call record. The tool's name is redacted as every
        other member is (§6.7): it is the name the model called."""
        name, _ = self.redactor.redact_text(tool)
        entry: dict[str, Any] = {"at": _now_iso(self._now), "tool": name}
        if mapping is not None and mapping is not UNCLASSIFIED_TOOL:
            entry["capability"] = mapping.capability_id or None
            if mapping.control:
                entry["control"] = True
        else:
            entry["capability"] = None
        # An applied profile required a person (section 5.21.3), for an
        # unbound tool too: it is treated as mutate (section 5.18.2).
        if mapping is not None and self.mapper.person_required(mapping):
            entry["person_required"] = True
        if call is not None:
            entry["call"] = call
        entry["decision"] = decision
        kept = {k: v for k, v in details.items() if v is not None}
        # A record of a call carries no secret (§6.7).
        kept, _ = self.redactor.redact(kept)
        entry.update(kept)
        entry["recorded_by"] = self.recorded_by
        with self._state_lock:
            self._record_seq += 1
            entry["seq"] = self._record_seq
            self.call_records.append(entry)

    def export_action_records(self, scope: str) -> list[dict[str, Any]]:
        """The call records still kept, as audit records (STANDARD 1.2.0
        section 6.4), in the order written; ``scope`` names the layer scope
        (see ``call_action_record``). A boundary entry has none."""
        with self._state_lock:
            entries = list(self.call_records)
        records = (call_action_record(entry, scope) for entry in entries)
        return [record for record in records if record is not None]

    def _refuse(
        self,
        code: ErrorCode,
        mapping: ToolMapping,
        tool: str,
        call: str | None,
        message: str,
        *,
        outcome: Literal["refused", "failed"] = "refused",
        **details: Any,
    ) -> str:
        """A refusal (section 5.18.8): the §9.8 diagnostic, kept in
        ``diagnostics`` and a call record; returns its text form. Its message
        and the tool it names are redacted (§6.7): a diagnostic carries no
        secret. ``outcome`` is the record's decision: ``refused`` for a call
        that does not run, ``failed`` for one that ran and whose result is
        refused (R402, F505, F504)."""
        message, _ = self.redactor.redact_text(message)
        # The name the model called, redacted as the message is.
        name, _ = self.redactor.redact_text(tool)
        location: dict[str, Any] = {"tool": name}
        if mapping is not UNCLASSIFIED_TOOL and mapping.capability_id:
            location["capability"] = mapping.capability_id
        if call is not None:
            location["call"] = call
        error = _error(code, message, location)
        with self._state_lock:
            self.diagnostics.append(error)
        try:
            self._record(
                outcome,
                tool,
                mapping,
                call,
                diagnostic={
                    "code": error.code_str,
                    "name": error.name,
                    "severity": error.severity.value,
                    "message": error.message,
                    "location": error.location,
                },
                **details,
            )
        except Exception:
            logger.exception("Could not record the refusal of %s", tool)
        text = text_form(error)
        logger.warning("Refused: %s", text)
        return text

    def _shown_digest(self, tool: str, mapping: ToolMapping, args: Any) -> str:
        """The §5.14 digest of what a call's approvers are shown
        (section 5.18.7): ``[{"action", "capability", "args"}]``.

        Raises:
            ValueError: If the arguments are not I-JSON (section 5.14), a
                float that canonical JSON writes as an integer beyond ±2^53
                included.
        """
        from . import _core
        from .capabilities.bindings import i_json_problem

        problem = i_json_problem(args)
        if problem is not None:
            raise ValueError(f"the value {problem}")
        capability = (
            None
            if mapping is UNCLASSIFIED_TOOL or not mapping.capability_id
            else mapping.capability_id
        )
        return str(
            _core.approval_digest(
                [{"action": tool, "capability": capability, "args": args}]
            )
        )

    def _prerequisite_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None
    ) -> str | None:
        """The refusal for a prerequisite that has not run in this scope
        (section 5.18.5), or None: a missing checkpoint is F501, or F503 for
        a call of ``rollback``; any other prerequisite V102."""
        for needed in sorted(mapping.prerequisites):
            if needed == "checkpoint":
                if self.checkpoint_tracker.has_taken_since(self._started_at):
                    continue
                if "rollback" in mapping.capabilities:
                    return self._refuse(
                        ErrorCode.ROLLBACK_FAILED,
                        mapping,
                        tool,
                        call,
                        f"{_subject(mapping, tool)} restores a checkpoint, and "
                        f"no checkpoint was taken in this scope; there is "
                        f"nothing to roll back to.",
                    )
                return self._refuse(
                    ErrorCode.CHECKPOINT_REQUIRED,
                    mapping,
                    tool,
                    call,
                    f"{_subject(mapping, tool)} requires checkpoint, and no "
                    f"checkpoint was taken in this scope. Take a checkpoint, "
                    f"then call {tool} again.",
                )
            with self._state_lock:
                ran = needed in self._executed
            if not ran:
                return self._refuse(
                    ErrorCode.MISSING_PREREQUISITE,
                    mapping,
                    tool,
                    call,
                    f"{_subject(mapping, tool)} requires a '{needed}' call to "
                    f"have completed first in this scope. Call a '{needed}' "
                    f"tool, then call {tool} again.",
                )
        return None

    def _changed_input_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None, args: Any
    ) -> str | None:
        """The refusal of a call the permission callback is asked about
        with an input the PreToolUse hook did not check (section 5.18.7,
        changed arguments), or None: a check of section 5.18.10 that fails
        with it (F504: a secret in persist or audit data, a destination the
        policy does not allow); a prerequisite that has not run (F501,
        F503, V102) or a checkpoint the call does not hold (F501), which
        log instead with ``strict_mode=False``; and, for a call that
        requires approval, F502: the decision asked for was on other
        arguments."""
        return self._recheck_refusal(
            mapping,
            tool,
            call,
            args,
            f"the input of {tool} is not the one this layer's PreToolUse hook checked",
            "on other arguments",
        )

    def _changed_binding_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None, args: Any
    ) -> str | None:
        """The refusal of a call whose mapping, ``mapping`` now, is not the
        one the PreToolUse hook checked it under, or not the one in force
        when the host was asked (section 5.18.7: a decision counts against
        the binding's approval policy): its binding was registered again, a
        composite was reloaded because a binding it invokes changed, or a
        profile was applied. As :meth:`_changed_input_refusal`: the checks
        of section 5.18.10 under the current mapping (F504), a prerequisite
        or a checkpoint the call does not hold (F501), and, for a call that
        requires approval now, F502: the decision asked for, if any, was
        under another binding (its capability, flags or approval policy)."""
        return self._recheck_refusal(
            mapping,
            tool,
            call,
            args,
            f"the binding of {tool} changed after this layer checked the call",
            "under another binding (its capability, flags or approval policy)",
        )

    def _recheck_refusal(
        self,
        mapping: ToolMapping,
        tool: str,
        call: str | None,
        args: Any,
        why: str,
        decided: str,
    ) -> str | None:
        """:meth:`_changed_input_refusal` and
        :meth:`_changed_binding_refusal`: ``why`` the call is checked again,
        ``decided`` what the decision asked for was on."""
        refusal = self._secret_refusal(
            mapping, tool, call, args
        ) or self._destination_refusal(mapping, tool, call, args)
        if refusal is not None:
            return refusal
        refusal = self._prerequisite_refusal(mapping, tool, call)
        if refusal is None and mapping.requires_checkpoint:
            held = call is not None and self.checkpoint_tracker.held_by(call)
            if not held:
                refusal = self._refuse(
                    ErrorCode.CHECKPOINT_REQUIRED,
                    mapping,
                    tool,
                    call,
                    f"{why}, and the call it makes requires a checkpoint the "
                    f"call does not hold",
                )
        if refusal is not None:
            if self._strict():
                return refusal
            logger.warning("Permission warning (non-strict): %s", refusal)
        if self._approval() != "off" and mapping.requires_approval:
            return self._refuse(
                ErrorCode.APPROVAL_REQUIRED,
                mapping,
                tool,
                call,
                f"{why}: the decision asked for was {decided}. {tool} did not "
                f"run, and needs a new decision.",
            )
        return None

    def _approval_policy_refusal(
        self, mapping: ToolMapping, tool: str, call: str | None
    ) -> str | None:
        """F502 for a call whose binding's approval policy this layer cannot
        meet (section 5.18.7): more than one approver, or an approver's role
        (a permission prompt obtains one decision per call, and cannot show
        the layer the person's role); None otherwise. The PreToolUse hook
        refuses the call before it asks; the permission callback applies it
        to the policy in force when the decision arrives."""
        policy = mapping.approval
        if policy is not None and policy.min_approvers > 1:
            return self._refuse(
                ErrorCode.APPROVAL_REQUIRED,
                mapping,
                tool,
                call,
                f"{_subject(mapping, tool)} needs {policy.min_approvers} "
                f"approvers; this layer obtains one per call",
            )
        if policy is not None and policy.role is not None:
            return self._refuse(
                ErrorCode.APPROVAL_REQUIRED,
                mapping,
                tool,
                call,
                f"{_subject(mapping, tool)} needs an approver with role "
                f"'{policy.role}'; a permission prompt cannot show this layer "
                f"the person's role",
            )
        return None

    def _note_hook_check(
        self,
        call: str,
        input_data: dict[str, Any],
        asked: bool,
        mapping: ToolMapping | None = None,
    ) -> None:
        """Keep what the PreToolUse hook checked of ``call`` (_HookCheck)."""
        check = _HookCheck(
            _args_key(input_data.get("tool_input", {})),
            _cwd_of(input_data),
            self._now() if asked else None,
            mapping,
        )
        with self._state_lock:
            self._hook_checks.pop(call, None)
            self._hook_checks[call] = check
            while len(self._hook_checks) > _HOOK_CHECK_LIMIT:
                self._hook_checks.popitem(last=False)

    def _recheck_noted(self, call: str | None, args: Any, mapping: ToolMapping) -> None:
        """Keep, for ``call``, the arguments and the mapping the permission
        callback checked and allowed (a host's changed arguments, classified
        again; a binding registered again while the person decided), in
        place of what the PreToolUse hook checked."""
        if call is None:
            return
        with self._state_lock:
            kept = self._hook_checks.get(call)
            if kept is not None:
                self._hook_checks[call] = kept._replace(
                    args_key=_args_key(args), mapping=mapping
                )

    def _hook_check(self, call: str | None) -> _HookCheck | None:
        """What the PreToolUse hook checked of ``call``, if it kept it."""
        if call is None:
            return None
        with self._state_lock:
            return self._hook_checks.get(call)

    def _drop_hook_check(self, call: str | None) -> _HookCheck | None:
        """Forget what the PreToolUse hook checked of ``call``."""
        if call is None:
            return None
        with self._state_lock:
            return self._hook_checks.pop(call, None)

    def _note_bash_boundary(self, call: str, held: bool) -> None:
        """Keep whether the boundary held when the PreToolUse hook
        classified the Bash call ``call``."""
        with self._state_lock:
            self._bash_boundary.pop(call, None)
            self._bash_boundary[call] = held
            while len(self._bash_boundary) > _HOOK_CHECK_LIMIT:
                self._bash_boundary.popitem(last=False)

    def _bash_boundary_held(self, call: str | None) -> bool:
        """Whether the boundary held when the PreToolUse hook classified the
        Bash call ``call``: False for a call it kept nothing of."""
        if call is None:
            return False
        with self._state_lock:
            return self._bash_boundary.get(call, False)

    def _ran_mapping(
        self, tool_name: str, tool_input: Any, cwd: str | None, call: str | None
    ) -> ToolMapping:
        """The mapping of a call that ran, classified after it ran: a Bash
        call is its worst case unless the boundary held when the PreToolUse
        hook classified it (STANDARD 1.2.0 section 5.18.3: the boundary is
        verified before the call runs)."""
        if tool_name == "Bash" and not self._bash_boundary_held(call):
            return self.mapper.bash_worst_case()
        return self.mapper.map_tool(
            tool_name,
            tool_input if isinstance(tool_input, dict) else {},
            cwd,
            boundary=self._kept_boundary(tool_name, call),
        )

    def _ran_otherwise(
        self,
        checked: _HookCheck | None,
        tool_name: str,
        tool_input: Any,
        mapping: ToolMapping,
    ) -> dict[str, Any]:
        """What a call's record says when it ran with other arguments, or
        under another binding, than those its PreToolUse hook checked (another
        hook's ``updatedInput`` on a call Claude Code's own rules allow, a
        host gap; or a binding registered again before the call reported
        back): the digest of what
        ran (section 5.18.7, the arguments shown under the binding that
        ran) and ``ran_otherwise``, which of the two changed, so no record
        names a decision on one digest for a call that ran on another.
        Logged at WARNING. Empty when the call ran as checked."""
        if checked is None:
            return {}
        changed = []
        if checked.args_key != _args_key(tool_input):
            changed.append("arguments")
        # A binding is registered (an MCP tool's); a built-in tool's and
        # Bash's classification is the adapter's own, read again after the
        # call, and its change is no binding registered anew.
        if (
            tool_name.startswith("mcp__")
            and checked.mapping is not None
            and checked.mapping != mapping
        ):
            changed.append("binding")
        if not changed:
            return {}
        try:
            digest: str | None = self._shown_digest(tool_name, mapping, tool_input)
        except ValueError, TypeError:
            digest = None
        name, _ = self.redactor.redact_text(tool_name)
        logger.warning(
            "%s ran with %s other than those its PreToolUse hook checked",
            name,
            " and a ".join(changed),
        )
        return {"digest": digest, "ran_otherwise": changed}

    def _kept_boundary(self, tool_name: str, call: str | None) -> bool | None:
        """For a Bash call, whether the boundary held when the PreToolUse
        hook classified it (False for a call it kept nothing of), so that a
        later classification of the call uses that decision; None for any
        other tool."""
        return self._bash_boundary_held(call) if tool_name == "Bash" else None

    def _kept_call_dir(self, call: str | None) -> str | None:
        """The directory the PreToolUse hook classified ``call`` in (what it
        kept of it), keeping it."""
        kept = self._hook_check(call)
        return kept.cwd if kept is not None else None

    def _call_dir(self, call: str | None, input_data: dict[str, Any]) -> str | None:
        """The directory a call that reported back ran in (its hook input's
        `cwd`, else the one its PreToolUse hook kept), forgetting what that
        hook kept of it."""
        kept = self._drop_hook_check(call)
        return _cwd_of(input_data) or (kept.cwd if kept is not None else None)

    @staticmethod
    def _take_entry(
        table: dict[tuple[str, str], list[str | None]],
        key: tuple[str, str],
        call: str | None,
    ) -> tuple[bool, str | None]:
        """Remove ``call``'s own entry under ``key`` when it has one, else
        the oldest: (whether one was there, the call id it named). The
        caller holds the state lock."""
        calls = table.get(key)
        if not calls:
            return False, None
        if call in calls:
            calls.remove(call)
            taken = call
        else:
            taken = calls.pop(0)
        if not calls:
            del table[key]
        return True, taken

    def _allow_token(
        self, tool: str, args: Any, delta: int = 1, call: str | None = None
    ) -> None:
        """Grant (``delta`` > 0) or withdraw (``delta`` < 0) the decision for
        a call of ``tool`` with ``args``; a withdrawal takes ``call``'s own
        grant when it has one, else the oldest. A call already granted is
        not granted twice."""
        key = (tool, _args_key(args))
        with self._state_lock:
            if delta > 0:
                calls = self._allowed.setdefault(key, [])
                if call is None or call not in calls:
                    calls.extend([call] * delta)
            for _ in range(-delta):
                if not self._take_entry(self._allowed, key, call)[0]:
                    break

    def _ask_token(self, tool: str, args: Any, call: str | None) -> None:
        """Note that the PreToolUse hook asked about a call of ``tool``
        with ``args``: no decision yet, so nothing is granted."""
        key = (tool, _args_key(args))
        with self._state_lock:
            calls = self._asked_calls.setdefault(key, [])
            if call is None or call not in calls:
                calls.append(call)

    def _settle_decision(
        self,
        tool: str,
        args: Any,
        call: str | None,
        allowed_args: dict[str, Any] | None = None,
    ) -> bool:
        """Settle the permission callback's decision on a call of ``tool``
        with ``args``: what the PreToolUse hook left for it (its ask, or
        its pass's grant) is withdrawn; on an allow (``allowed_args``, the
        arguments the call runs with), the call is granted for those, but
        only when the hook passed or asked about it. Returns whether it
        was granted."""
        key = (tool, _args_key(args))
        with self._state_lock:
            asked, asked_id = self._take_entry(self._asked_calls, key, call)
            passed, passed_id = self._take_entry(self._allowed, key, call)
            if allowed_args is None or not (asked or passed):
                return False
            grant = call if call is not None else (asked_id if asked else passed_id)
            calls = self._allowed.setdefault((tool, _args_key(allowed_args)), [])
            if grant is None or grant not in calls:
                calls.append(grant)
            return True

    def _forget_call(self, call: str | None) -> None:
        """Forget a call that reported back (it ran, or failed): a decision
        it left that no grounded MCP tool took, and its ask, authorise
        nothing more."""
        if call is None:
            return
        with self._state_lock:
            for table in (self._allowed, self._asked_calls):
                for key in [k for k, calls in table.items() if call in calls]:
                    calls = table[key]
                    calls.remove(call)
                    if not calls:
                        del table[key]

    def _take_allowed(self, tool: str, args: Any) -> tuple[bool, str | None]:
        """:meth:`take_allowed`, and the call id of the decision used."""
        key = (tool, _args_key(args))
        with self._state_lock:
            calls = self._allowed.get(key)
            if not calls:
                return False, None
            call = calls.pop(0)
            if not calls:
                del self._allowed[key]
            return True, call

    def take_allowed(self, tool: str, args: Any) -> bool:
        """Use up this layer's decision for a call of ``tool`` with ``args``.

        A grounded MCP tool calls this before it runs
        (``create_grounded_mcp_server(require_layer=True)``): False means
        the call reached the tool without the layer allowing it, and the
        tool refuses with R407 (section 5.18.8). A decision is granted
        only when a call is allowed: the PreToolUse hook's pass, or the
        permission callback's allow of a call the hook asked about; an
        ask grants nothing, and every refusal the layer makes, a call
        that reports back, and a boundary withdraw it.
        """
        return self._take_allowed(tool, args)[0]

    def _register_grounded_tool(self, tool: str) -> None:
        """Note that ``create_grounded_mcp_server`` serves ``tool``: its
        output reaches this layer, so a grounding policy checks it, and
        it runs only a call this layer allowed."""
        with self._state_lock:
            self._grounded_tools.add(tool)

    def _is_grounded_tool(self, tool: str) -> bool:
        """Whether ``create_grounded_mcp_server`` serves ``tool``."""
        with self._state_lock:
            return tool in self._grounded_tools

    def _warn_unchecked_output(self, mapping: ToolMapping, tool: str) -> None:
        """Warn, once per tool, that a grounding policy (the
        configuration's or an applied profile's) requires the capability of
        a call whose output this layer never sees, or that a profile sets a
        minimum confidence for it (a tool whose result carries no capability
        output: Claude Code's own tools, which return results in their own
        forms): section 5.20, and the minimum of section 5.21.3, are not
        applied to it. The tools ``create_grounded_mcp_server`` serves and
        the bound tools of other MCP servers are checked
        (:meth:`check_call_result`, :meth:`_checks_host_result`)."""
        if mapping is UNCLASSIFIED_TOOL or not self._checks_call_outputs:
            return
        required = sorted(
            {c for c in mapping.capabilities for p in self._grounding if p.requires(c)}
        )
        if not required and self.profiles.minimum_confidence is None:
            return
        if self._checks_host_result(tool, mapping):
            return
        with self._state_lock:
            if tool in self._grounded_tools or tool in self._ungrounded_warned:
                return
            self._ungrounded_warned.add(tool)
        rules = []
        if required:
            rules.append(f"a grounding policy requires {', '.join(required)}")
        if self.profiles.minimum_confidence is not None:
            rules.append("an applied profile sets a minimum confidence")
        logger.warning(
            "For %s, %s; but its result is not a capability output this "
            "layer sees (it is not the result of an MCP tool bound to a "
            "capability), so neither section 5.20 nor the minimum of section "
            "5.21.3 is applied to its calls",
            tool,
            " and ".join(rules),
        )

    def _get_or_create_workflow_engine(self) -> Any:
        """Lazy-create a WorkflowEngine for discovery integration."""
        if self._workflow_engine is None:
            from .workflows.engine import WorkflowEngine

            self._workflow_engine = WorkflowEngine(
                ontology_path=self.config.ontology_path,
                checkpoint_tracker=self.checkpoint_tracker,
                schema_root=self._schema_root,
            )
        return self._workflow_engine

    def wrap_options(self, base: Any) -> Any:
        """
        Wrap SDK options with grounded agency safety layer.

        Injects:
        - enable_file_checkpointing=True for SDK-level rollback
        - the operating-system boundary Bash runs under (STANDARD 1.2.0
          section 5.18.3, RFC-0011): ``permissions.deny`` rules in
          ``settings`` for this adapter's records, the plugin hooks' records
          (:func:`~.layer_records.deny_settings`: the project's and
          ``acs/`` in each git directory of the repository), the
          repository's git configuration and hooks, the host's
          configuration and the credential files
          (:func:`~.utils.sandbox.deny_rules`; a ``settings`` file is read
          and passed inline), and, where the options carry no sandbox of
          their own (``sandbox``, or a ``sandbox`` member of ``settings``)
          and ``config.sandbox`` is on, the strict sandbox
          (:func:`~.utils.sandbox.strict_sandbox`), whose
          ``filesystem.denyWrite`` names the hooks' records. The
          Bash classifier relaxes a call only while every options this
          adapter wrapped hold the boundary
          (:func:`~.utils.sandbox.boundary_faults`) and no other settings
          source the CLI loads weakens it; otherwise every Bash call is
          its worst case, a gated ``mutate`` and ``send``
        - a PreToolUse hook for the rate limit, the prerequisites, the
          checkpoint rule and the approval rule, whose matcher has
          ``on_failure="block"`` (the SDK then refuses to connect to a
          Claude Code that does not honour it) and a ``timeout`` of
          :data:`SAFETY_HOOK_TIMEOUT_S`
        - a can_use_tool callback that passes the decision to the
          ``can_use_tool`` callback of ``base``, if it has one, re-checks the
          call (arguments the host changed are classified again) and uses
          its checkpoint up when the call is allowed
        - PostToolUse hooks for evidence collection, the checkpoint recorder
          (registered for every tool) and the use of a held checkpoint by a
          call that ran; a PostToolUseFailure hook that uses it too
        - a Stop hook (the end of a turn is an execution boundary), a
          UserPromptSubmit hook (the start of a turn is one too: it ends
          what a turn left when its Stop never came, after an API error or
          an interrupt) and a SubagentStop hook (a finished subagent's
          holds count as used)

        The layer's scope is this adapter: every session and subagent it
        serves, ordered by its lock. The Stop or the next prompt of any of
        them ends the validity of every checkpoint it holds; serve sessions
        that must not share boundaries with separate adapters. Only the
        checkpoints it took authorise its calls, not those its tracker reads
        back from ``checkpoint_dir``. Its maximum
        age is ``config.expiry_minutes``; it relies on a permission prompt only in
        the permission modes of :data:`PROMPTING_PERMISSION_MODES`, read
        from the hook input, else from ``base.permission_mode``.

        ``setting_sources`` is passed through unchanged: ``None`` (every
        source, as the CLI loads by default), ``[]`` (none: the SDK's
        isolation mode, for a ``cwd`` that may be untrusted, whose project
        settings can run hooks and set the environment) or the list given.
        A host that wants a project's skills loaded includes ``"project"``
        itself. ``allowed_tools`` is passed through unchanged; ``Skill`` is
        not added. The SDK approves a tool listed there without consulting
        ``can_use_tool`` (and warns that the callback is shadowed). The
        checks run in the PreToolUse hook, so they apply to listed tools too.

        Options that name a permission prompt tool
        (``permission_prompt_tool_name``, or ``--permission-prompt-tool`` in
        ``extra_args``) are refused (``ValueError``; the maintainer's
        decision of 4 December 2026), and while options this adapter wrapped
        name one later, the PreToolUse hook refuses every call (R407): the
        SDK installs no ``can_use_tool`` beside one, and this layer then
        sees neither the prompt tool's answer nor the call before it runs,
        so it cannot check again arguments the answer changes, a binding
        registered again while it decides, or a held checkpoint and the
        time of the decision at the allow (STANDARD 1.2.0 sections 5.18.6,
        5.18.7). A host decides through ``can_use_tool``.

        Options this adapter wrapped can be wrapped again: their hooks are
        kept, and the safety hook is replaced by one built for the options
        now wrapped, so a permission mode set between the two wraps applies
        as if they were wrapped once. To change the host's callback, wrap a
        copy that holds the new one: the copy is the input of the options
        returned, not a route past this layer's callback, while it holds
        that callback.

        Args:
            base: ClaudeAgentOptions instance

        Returns:
            Modified ClaudeAgentOptions with safety layer

        Note:
            The type is Any to avoid hard dependency on claude_agent_sdk.
            At runtime, expects a ClaudeAgentOptions dataclass.
        """
        routes = _prompt_tool_routes(base)
        if routes:
            raise ValueError(
                "R407 SAFETY_CHECK_FAILED: the options name a permission "
                f"prompt tool ({', '.join(routes)}); this layer cannot check "
                "a call that tool decides (its updatedInput, a binding "
                "registered again meanwhile, a checkpoint at the allow; "
                "STANDARD 1.2.0 sections 5.18.6, 5.18.7). Decide permissions "
                "with a can_use_tool callback instead."
            )
        # Build hooks dict
        existing_hooks = getattr(base, "hooks", None) or {}
        # Options this adapter already wrapped keep their hooks (adding a
        # second safety hook would charge the rate limit twice per call),
        # but for the safety hook, which is built for the options it wraps
        # (their permission mode) and so is replaced by one
        # built for these; everything else below is applied again.
        already_wrapped = self._already_wrapped(existing_hooks)
        post_hooks = list(existing_hooks.get("PostToolUse", []))

        # Where the CLI these options start runs its commands: its PATH
        # (this process's environment with options.env over it) and its
        # project directory. A command name the allow-list would let pass
        # is the worst case where the program the shell finds for it may be
        # the repository's own (STANDARD 1.2.0 section 5.18.3).
        env = getattr(base, "env", None)
        path = env.get("PATH") if isinstance(env, Mapping) else None
        self.mapper.command_path = path if isinstance(path, str) else None
        cwd_option = getattr(base, "cwd", None)
        self.mapper.project_dir = os.fspath(cwd_option) if cwd_option else None

        # The operating-system boundary Bash runs under (STANDARD 1.2.0
        # section 5.18.3, RFC-0011): a strict sandbox unless the options
        # carry their own, and deny rules for the layer's records.
        project_dir = os.fspath(cwd_option) if cwd_option else os.getcwd()
        paths, code_faults = self._boundary_paths(project_dir, env, base)
        sandbox_kwargs = self._sandbox_options(base, paths)

        # Add evidence collector
        evidence_hook = create_evidence_collector(
            store=self.evidence_store,
            mapper=self.mapper,
            include_tool_input=self.config.evidence_include_tool_input,
            boundary_held=self._bash_boundary_held,
        )
        post_hooks.append(self._wrap_hook(evidence_hook))

        # The checkpoint recorder: every tool, since any call classified
        # checkpoint takes one (STANDARD 1.2.0 section 5.18.6).
        recorder = create_checkpoint_recorder(
            self.checkpoint_tracker,
            self.mapper,
            expiry_minutes=self._expiry_minutes,
            refuses_output=self._refuses_host_result,
            call_dir=self._kept_call_dir,
            boundary_held=self._bash_boundary_held,
        )
        post_hooks.append(self._wrap_hook(recorder))

        # A call that ran uses the checkpoint it still holds.
        post_hooks.append(self._wrap_hook(self._make_mutation_consumer()))

        # A failed or interrupted call uses it too: it may have changed
        # something before it failed.
        failure_hooks = list(existing_hooks.get("PostToolUseFailure", []))
        failure_hooks.append(self._wrap_hook(self._make_failure_recorder()))

        # PreToolUse hook: every check of section 5.18
        pre_hooks = list(existing_hooks.get("PreToolUse", []))
        safety_pre_hook = self._make_pretooluse_safety_hook(
            options_mode=getattr(base, "permission_mode", None),
            project_settings=(
                os.fspath(getattr(base, "cwd", None) or os.getcwd()),
                getattr(base, "setting_sources", None),
            ),
        )
        safety_pre_hook._grounded_adapter = self  # see _already_wrapped
        # It refuses with R407 when a check fails inside it; a callback that
        # fails or gives no verdict in time, seen from the CLI, blocks the
        # call too (section 5.18.8), where the SDK can say so.
        safety_entry = self._wrap_hook(
            safety_pre_hook, on_failure="block", timeout=SAFETY_HOOK_TIMEOUT_S
        )
        pre_hooks.append(safety_entry)

        # Stop and UserPromptSubmit: execution boundaries (a turn's end, and
        # the next turn's start, which also ends what a turn left when its
        # Stop never came). SubagentStop: that agent's holds are unresolved
        # and count as used.
        stop_hooks = list(existing_hooks.get("Stop", []))
        stop_hooks.append(self._wrap_hook(self._make_boundary()))
        prompt_hooks = list(existing_hooks.get("UserPromptSubmit", []))
        prompt_hooks.append(self._wrap_hook(self._make_boundary("turn started")))
        subagent_stop_hooks = list(existing_hooks.get("SubagentStop", []))
        subagent_stop_hooks.append(self._wrap_hook(self._make_subagent_end()))

        # Add discovery injector if enabled
        if self.config.enable_discovery:
            from .discovery.pipeline import DiscoveryPipeline
            from .hooks.discovery_injector import create_discovery_injector

            discovery_pipeline = DiscoveryPipeline(
                registry=self.registry,
                engine=self._get_or_create_workflow_engine(),
                evidence_store=self.evidence_store,
                evidence_include_tool_input=self.config.evidence_include_tool_input,
            )
            discovery_hook = create_discovery_injector(
                pipeline=discovery_pipeline,
                store=self.evidence_store,
            )
            pre_hooks.append(self._wrap_hook(discovery_hook))

        merged_hooks = (
            {
                **existing_hooks,
                "PreToolUse": self._replace_safety_hook(
                    existing_hooks.get("PreToolUse") or [], safety_entry
                ),
            }
            if already_wrapped
            else {
                **existing_hooks,
                "PreToolUse": pre_hooks,
                "PostToolUse": post_hooks,
                "PostToolUseFailure": failure_hooks,
                "Stop": stop_hooks,
                "UserPromptSubmit": prompt_hooks,
                "SubagentStop": subagent_stop_hooks,
            }
        )

        # Build kwargs for dataclasses.replace. setting_sources is the
        # host's, unchanged: which settings files the CLI loads is the
        # host's choice, and `[]` keeps a cwd that may be untrusted from
        # running its project settings' hooks.
        kwargs: dict[str, Any] = {
            "enable_file_checkpointing": True,
            "hooks": merged_hooks,
            **sandbox_kwargs,
        }

        # The permission callback (options naming a permission prompt tool
        # were refused above).
        host_callback = getattr(base, "can_use_tool", None)
        if getattr(host_callback, "_grounded_adapter", None) is self:
            # Options this adapter already wrapped: chain to the
            # callback they came with, not to this adapter's own.
            host_callback = getattr(host_callback, "_host_can_use_tool", None)
        else:
            self._note_wrapped_again(base, host_callback)
        permission_callback = self._make_permission_callback(host_callback)
        permission_callback._grounded_adapter = self
        permission_callback._host_can_use_tool = host_callback
        kwargs["can_use_tool"] = permission_callback

        # Inject output_format if configured and not already set
        if (
            self.config.output_format is not None
            and getattr(base, "output_format", None) is None
        ):
            kwargs["output_format"] = self.config.output_format

        # Inject max_budget_usd if configured and not already set
        if (
            self.config.max_budget_usd is not None
            and getattr(base, "max_budget_usd", None) is None
        ):
            kwargs["max_budget_usd"] = self.config.max_budget_usd

        # Inject model if configured and not already set
        if self.config.model is not None and getattr(base, "model", None) is None:
            kwargs["model"] = self.config.model

        # Inject max_turns if configured and not already set
        if (
            self.config.max_turns is not None
            and getattr(base, "max_turns", None) is None
        ):
            kwargs["max_turns"] = self.config.max_turns

        # Inject agents from orchestrator if available and not already set
        if self.orchestrator and not getattr(base, "agents", None):
            if hasattr(self.orchestrator, "to_sdk_agents"):
                sdk_agents = self.orchestrator.to_sdk_agents()
                if sdk_agents:
                    kwargs["agents"] = sdk_agents

        root = getattr(type(base), "_acs_root", type(base))
        try:
            # Built as the class the host's options are, so that the copy
            # made here is tracked by this wrap alone (_tracked_class).
            members = {f.name: getattr(base, f.name) for f in fields(base) if f.init}
            wrapped = root(**{**members, **kwargs})
        except TypeError:
            wrapped = replace(base, **kwargs)
        self._note_boundary(wrapped, project_dir, paths, code_faults)
        tracked = _tracked_class(root, self, _options_digest(wrapped))
        if tracked is not None:
            try:
                wrapped.__class__ = tracked
            except TypeError:
                pass
        return wrapped

    def _track_options(self, options: Any, digest: str) -> None:
        """Read ``options``, a copy of options this adapter wrapped, as
        options it wrapped, verified as ``digest`` (_tracked_class)."""
        try:
            ref: Callable[[], Any] = weakref.ref(options)
        except TypeError:
            return
        with self._state_lock:
            self._wrapped_options = [
                (r, d) for r, d in self._wrapped_options if r() is not None
            ]
            self._wrapped_options.append((ref, digest))

    def _boundary_paths(
        self, project_dir: str, env: Any, base: Any
    ) -> tuple[BoundaryPaths, list[str]]:
        """What the boundary keeps from a sandboxed command of a session in
        ``project_dir`` (:func:`~.utils.sandbox.boundary_paths`): this
        layer's records (its checkpoint directory, audit log, snapshot store
        and evidence file), the plugin hooks' records with the deny rules
        and ``denyWrite`` paths :func:`~.layer_records.deny_settings` gives
        for them, the repository's git configuration and hooks, the code
        that runs outside the sandbox (:meth:`_code_outside`), and the
        credentials. Returns the paths and the faults: code it could not
        resolve, or hooks' records it could not name (the boundary is then
        unverified)."""
        records: list[str | os.PathLike[str]] = [
            self.config.checkpoint_dir,
            self.config.audit_log_path,
        ]
        skipped: list[str] = []
        store = getattr(self.config.snapshots, "_store", None)
        if isinstance(store, (str, os.PathLike)):
            records.append(store)
            # The content objects: written by this layer and checked by
            # their digest, and too many to walk before each call.
            skipped.append(os.path.join(os.path.abspath(store), "objects"))
        evidence_path = getattr(self.evidence_store, "path", None)
        if isinstance(evidence_path, (str, os.PathLike)):
            records.append(evidence_path)
        env_map = (
            {str(k): str(v) for k, v in env.items()}
            if isinstance(env, Mapping)
            else None
        )
        code, code_files, faults = self._code_outside(project_dir, env_map, base)
        record_rules: list[str] = []
        record_deny_write: list[str] = []
        try:
            fragment = layer_records.deny_settings(project_dir)
        except layer_records.LayerRecordsError as e:
            faults.append(f"the plugin hooks' records cannot be denied: {e}")
        else:
            record_rules = fragment["permissions"]["deny"]
            record_deny_write = fragment["sandbox"]["filesystem"]["denyWrite"]
        paths = boundary_paths(
            project_dir,
            git_dirs(project_dir),
            records,
            env_map,
            toplevel=git_toplevel(project_dir),
            code=code,
            code_files=code_files,
            credential_files=self.config.sandbox_deny_paths,
            credential_vars=self.config.sandbox_deny_env,
            link_skipped=skipped,
            record_rules=record_rules,
            record_deny_write=record_deny_write,
        )
        return paths, faults

    @staticmethod
    def _code_outside(
        project_dir: str, env: dict[str, str] | None, base: Any
    ) -> tuple[list[str], list[str], list[str]]:
        """The code that runs outside the sandbox, which a sandboxed command
        must not write (STANDARD 1.2.0 section 5.18.3, Writes): this
        package, the Agent SDK's (with the CLI it bundles), the interpreter
        and its packages (``sys.prefix`` too where it lies in the project),
        the CLI ``cli_path`` names, each local plugin, and the files each
        stdio MCP server runs, of the options' ``mcp_servers`` and, unless
        ``strict_mcp_config``, of the project's ``.mcp.json`` and the user's
        ``.claude.json``. Returns the paths, the files among them to check
        for a second hard link, and the faults: a server list given as a
        file or text, or one that cannot be read."""
        project = os.path.realpath(project_dir)
        code: list[str] = [os.path.dirname(os.path.realpath(__file__))]
        files: list[str] = []
        faults: list[str] = []
        try:
            import claude_agent_sdk

            code.append(os.path.dirname(os.path.realpath(claude_agent_sdk.__file__)))
        except ImportError:
            pass
        for key in ("purelib", "platlib"):
            where = sysconfig.get_paths().get(key)
            if where:
                code.append(os.path.realpath(where))
        code.append(os.path.realpath(sys.executable))
        prefix = os.path.realpath(sys.prefix)
        if prefix == project or prefix.startswith(project + os.sep):
            code.append(prefix)
        cli_path = getattr(base, "cli_path", None)
        if cli_path:
            cli = os.path.realpath(os.path.join(project, os.fspath(cli_path)))
            code.append(cli)
            files.append(cli)
        for plugin in getattr(base, "plugins", None) or []:
            where = plugin.get("path") if isinstance(plugin, Mapping) else None
            if isinstance(where, (str, os.PathLike)):
                real = os.path.realpath(os.path.join(project, os.fspath(where)))
                code.append(real)
                files.extend(
                    os.path.join(real, name)
                    for name in ("hooks", ".mcp.json", ".claude-plugin")
                )
            else:
                faults.append("a plugin of the options names no path")
        lists: list[tuple[str, Any]] = []
        servers = getattr(base, "mcp_servers", None)
        if isinstance(servers, (str, os.PathLike)):
            faults.append(
                "mcp_servers is a file or text this layer does not read for "
                "the code its servers run"
            )
        elif servers:
            lists.append(("mcp_servers", servers))
        if not getattr(base, "strict_mcp_config", False):
            lists.extend(mcp_server_lists(project_dir, env))
        for where, entries in lists:
            found, bad = server_files(entries, project, env)
            code.extend(found)
            files.extend(found)
            faults.extend(f"{where}: {fault}" for fault in bad)
        return (
            list(dict.fromkeys(code)),
            list(dict.fromkeys(files)),
            faults,
        )

    def _sandbox_options(self, base: Any, paths: BoundaryPaths) -> dict[str, Any]:
        """The ``sandbox`` and ``settings`` of the wrapped options: the
        settings object (inline JSON or a file the SDK would read, read now
        and passed inline) with a ``permissions.deny`` rule for each path
        :func:`~.utils.sandbox.deny_rules` names added, and, where neither
        ``base.sandbox`` nor a ``sandbox`` member of the settings is set and
        ``config.sandbox`` is on, the strict sandbox. Settings that cannot
        be read are passed on unchanged (the boundary is then unverified)."""
        out: dict[str, Any] = {}
        names = {f.name for f in fields(base)}
        document = parse_settings(getattr(base, "settings", None))
        if "settings" not in names:
            logger.warning(
                "These options have no settings field: no deny rules are "
                "added for the layer's records, and every Bash call is its "
                "worst case"
            )
            own_sandbox: Any = getattr(base, "sandbox", None)
        elif document is None:
            logger.warning(
                "The options' settings cannot be read as a JSON object: they "
                "are passed on unchanged, with no deny rules for the layer's "
                "records, and every Bash call is its worst case"
            )
            own_sandbox = True
        else:
            own_sandbox = getattr(base, "sandbox", None)
            if own_sandbox is None:
                own_sandbox = document.get("sandbox")
            permissions = document.get("permissions", {})
            if isinstance(permissions, dict):
                deny = permissions.get("deny", [])
                deny = list(deny) if isinstance(deny, list) else []
                deny.extend(r for r in deny_rules(paths) if r not in deny)
                document = {**document, "permissions": {**permissions, "deny": deny}}
                out["settings"] = json.dumps(document)
            else:
                logger.warning(
                    "The options' settings hold a permissions member that is "
                    "not an object: no deny rules are added for the layer's "
                    "records, and every Bash call is its worst case"
                )
        if own_sandbox is None and self.config.sandbox:
            if "sandbox" in names:
                out["sandbox"] = strict_sandbox(
                    paths, self.config.sandbox_allowed_domains
                )
            else:
                logger.warning(
                    "This claude-agent-sdk's options have no sandbox field: "
                    "Bash runs unsandboxed, and every Bash call is its worst "
                    "case"
                )
        return out

    def _note_boundary(
        self,
        wrapped: Any,
        project_dir: str,
        paths: BoundaryPaths,
        code_faults: Sequence[str] = (),
    ) -> None:
        """Verify the boundary in the options this adapter built
        (:func:`~.utils.sandbox.boundary_faults`) and in the other settings
        sources the CLI reads (:func:`~.utils.sandbox.source_faults`), and
        keep the result with the state of those files, so that the mapper
        relaxes a Bash call only while every options this adapter wrapped
        hold it (:meth:`_boundary_holds`)."""
        env = getattr(wrapped, "env", None)
        env = (
            {str(k): str(v) for k, v in env.items()}
            if isinstance(env, Mapping)
            else None
        )
        sources = getattr(wrapped, "setting_sources", None)
        faults = boundary_faults(
            flag_settings(wrapped),
            paths,
            destination_policies=bool(self._destinations),
        )
        # Allow rules the CLI is given as arguments widen the sandbox as
        # those of a settings file do.
        faults.extend(
            f"allowed_tools has {rule}"
            for rule in widening_rules(
                list(getattr(wrapped, "allowed_tools", None) or [])
            )
        )
        # The SDK passes extra_args to the CLI after its own flags, so one
        # can override a flag the options set (settings, setting sources,
        # allowed tools, added directories, plugins, MCP servers): only
        # flags known to change none of them pass.
        extra = getattr(wrapped, "extra_args", None) or {}
        if not isinstance(extra, Mapping):
            faults.append("extra_args is not a mapping")
            extra = {}
        faults.extend(
            f"extra_args passes --{key}"
            for key in extra
            if str(key) not in _HARMLESS_EXTRA_ARGS
        )
        # The CLI lets a sandboxed command write each directory added to
        # the session.
        if getattr(wrapped, "add_dirs", None):
            faults.append("add_dirs adds directories the sandbox may write")
        # The CLI's version decides which sources it reads and which values
        # it honours from each: one this layer has not checked leaves the
        # boundary unverified (STANDARD 1.2.0 section 5.18.3).
        faults.extend(cli_faults(wrapped))
        # So does a permission mode it has not checked; the PreToolUse hook
        # checks the mode each call runs in as well (the session's mode can
        # change).
        mode = getattr(wrapped, "permission_mode", None)
        if mode is not None and not (
            isinstance(mode, str) and mode in CHECKED_PERMISSION_MODES
        ):
            faults.append(
                f"the options' permission_mode {mode!r} is a mode this layer "
                f"has not checked"
            )
        faults.extend(code_faults)
        faults.extend(source_faults(project_dir, sources, env))
        digest = _options_digest(wrapped)
        entry = _WrappedBoundary(
            tuple(faults),
            project_dir,
            tuple(sources) if sources is not None else None,
            env,
            paths,
            source_state(project_dir, sources, env),
        )
        try:
            ref: Callable[[], Any] = weakref.ref(wrapped)
        except TypeError:
            ref = lambda: wrapped  # noqa: E731 - options that take no weak reference
        with self._state_lock:
            # Options wrapped again alike (grounded_query wraps per query)
            # add nothing to check.
            if entry not in self._wrapped_boundaries:
                self._wrapped_boundaries.append(entry)
            # The options themselves, while the caller holds them: a change
            # made to them after the wrap is not what was verified.
            self._wrapped_options = [
                (r, d) for r, d in self._wrapped_options if r() is not None
            ]
            self._wrapped_options.append((ref, digest))
        self.mapper.os_boundary = self._boundary_holds
        if faults:
            logger.warning(
                "Bash runs without a verified operating-system boundary, so "
                "every Bash call is its worst case (a gated mutate and send, "
                "STANDARD 1.2.0 section 5.18.3): %s",
                "; ".join(faults),
            )

    def _note_wrapped_again(self, options: Any, callback: Any) -> None:
        """Note ``options``, if they are options this adapter wrapped (or a
        copy of them) holding ``callback``, a host's callback, as passed to
        ``wrap_options`` again: the options it returns chain to
        ``callback``, so these are their input, not a route past this
        layer's callback, while they hold ``callback``. Used themselves,
        they are not read so: ``query()`` and ``connect()`` route to a
        callback through a copy (``permission_prompt_tool_name="stdio"``),
        which the session holds. Options that hold no callback are not
        noted: used themselves, no copy is made."""
        if callback is None:
            return
        try:
            ref: Callable[[], Any] = weakref.ref(options)
        except TypeError:
            return
        with self._state_lock:
            if not any(r() is options for r, _ in self._wrapped_options):
                return
            self._wrapped_again = [
                (r, c) for r, c in self._wrapped_again if r() is not None
            ]
            if not any(
                r() is options and c is callback for r, c in self._wrapped_again
            ):
                self._wrapped_again.append((ref, callback))

    def _wrapped_prompt_tools(self) -> list[str]:
        """The routes past this adapter's permission callback that options
        it wrapped, and copies made of them (:func:`_tracked_class`), hold
        now: a permission prompt tool they name
        (:func:`_prompt_tool_routes`), or a ``can_use_tool`` that is not
        this adapter's callback (a host's replaced it). ``wrap_options``
        refuses options that name a prompt tool and installs its own
        callback, so any here was set on them, or on a copy, after the
        wrap."""
        with self._state_lock:
            options = [ref() for ref, _ in self._wrapped_options]
            again = [(ref(), callback) for ref, callback in self._wrapped_again]
        routes: list[str] = []
        for held in options:
            if held is None:
                continue
            callback = getattr(held, "can_use_tool", None)
            own = self._is_safety_hook(callback)
            if not own and not any(
                held is input_ and callback is was for input_, was in again
            ):
                routes.append("can_use_tool (a callback this layer did not wrap)")
            routes.extend(_prompt_tool_routes(held, routed=own))
        return routes

    def _boundary_holds(self) -> bool:
        """Whether every options this adapter wrapped hold the boundary
        (:meth:`_note_boundary`: in the options and in the other settings
        sources the CLI reads), no settings file of those sources changed
        since the options were wrapped (the CLI may have loaded it before
        the change, or reload it after), and no record or credential file
        has a second hard link (:func:`~.utils.sandbox.linked_files`), read
        now. False before any options were wrapped."""
        with self._state_lock:
            wrapped = list(self._wrapped_boundaries)
            options = list(self._wrapped_options)
        if not wrapped:
            return False
        for ref, digest in options:
            held = ref()
            if held is not None and _options_digest(held) != digest:
                self._warn_boundary("options this adapter wrapped changed since")
                return False
        for entry in wrapped:
            if entry.faults:
                return False
            # A credential variable set in this process after the wrap
            # reaches a CLI started from these options afterwards.
            unset = [
                name
                for name in os.environ
                if CREDENTIAL_NAME.search(name)
                and os.environ[name] != ""
                and name not in entry.paths.credential_env
            ]
            if unset:
                self._warn_boundary(
                    "the environment sets a credential variable the sandbox "
                    "does not unset: " + ", ".join(sorted(unset))
                )
                return False
            now = source_state(entry.project_dir, entry.setting_sources, entry.env)
            changed = [
                f"{path} changed since the options were wrapped"
                for (path, before), (_, after) in zip(
                    entry.source_state, now, strict=False
                )
                if before != after
            ]
            if len(now) != len(entry.source_state):
                changed.append("the managed settings files changed")
            weakening = [
                *changed,
                *(f"{p} has another hard link" for p in linked_files(entry.paths)),
            ]
            if weakening:
                self._warn_boundary("; ".join(weakening))
                return False
        return True

    def _warn_boundary(self, shown: str) -> None:
        """Log, once until it changes, why the boundary no longer holds."""
        if shown != self._last_source_faults:
            self._last_source_faults = shown
            logger.warning(
                "The operating-system boundary verified when the options were "
                "wrapped no longer holds, so every Bash call is its worst "
                "case: %s",
                shown,
            )

    @staticmethod
    def _entry_hooks(entry: Any) -> list[Any]:
        """The hook functions of a PreToolUse entry (a ``HookMatcher`` or
        the SDK's dict form)."""
        if isinstance(entry, dict):
            return list(entry.get("hooks") or [])
        return list(getattr(entry, "hooks", None) or [])

    def _is_safety_hook(self, fn: Any) -> bool:
        return getattr(fn, "_grounded_adapter", None) is self

    def _already_wrapped(self, hooks: dict[str, Any]) -> bool:
        """Whether ``hooks`` already holds this adapter's safety hook."""
        return any(
            self._is_safety_hook(fn)
            for entry in hooks.get("PreToolUse") or []
            for fn in self._entry_hooks(entry)
        )

    def _replace_safety_hook(self, entries: list[Any], safety_entry: Any) -> list[Any]:
        """``entries`` (PreToolUse) with this adapter's safety hook replaced
        by ``safety_entry``, where the first one was; any other function an
        entry held beside it is kept in that entry."""
        out: list[Any] = []
        placed = False
        for entry in entries:
            fns = self._entry_hooks(entry)
            if not any(self._is_safety_hook(fn) for fn in fns):
                out.append(entry)
                continue
            if not placed:
                out.append(safety_entry)
                placed = True
            rest = [fn for fn in fns if not self._is_safety_hook(fn)]
            if rest:
                if isinstance(entry, dict):
                    out.append({**entry, "hooks": rest})
                else:
                    out.append(replace(entry, hooks=rest))
        return out

    def _wrap_hook(
        self,
        hook_fn: Any,
        matcher: str | None = None,
        on_failure: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        """
        Wrap a hook function in the SDK's expected format.

        For simple integration, returns a dict with the hook.
        For advanced integration with SDK types, would use HookMatcher.

        Args:
            hook_fn: Async hook callback
            matcher: Optional tool matcher string
            on_failure: ``"block"``: the CLI blocks the action when the
                callback fails, as it sees it (an error, or no answer
                within the matcher's timeout). Set where the SDK's
                ``HookMatcher`` has ``on_failure``; an older SDK has no way
                to ask, and a warning says so. With it, connecting to a
                Claude Code that does not honour it raises
                ``CLIConnectionError``.
            timeout: Seconds the CLI waits for the callback (the matcher's
                ``timeout``); None leaves the SDK's default.

        Returns:
            Hook configuration dict or HookMatcher
        """
        # Try to use SDK's HookMatcher if available
        try:
            from claude_agent_sdk import HookMatcher
        except ImportError:
            # Fallback: return dict format (the SDK's internal form)
            config: dict[str, Any] = {"hooks": [hook_fn]}
            if matcher:
                config["matcher"] = matcher
            if on_failure is not None:
                config["on_failure"] = on_failure
            if timeout is not None:
                config["timeout"] = timeout
            return config
        kwargs: dict[str, Any] = {"hooks": [hook_fn]}
        if matcher:
            kwargs["matcher"] = matcher
        if timeout is not None and "timeout" in getattr(
            HookMatcher, "__dataclass_fields__", {}
        ):
            kwargs["timeout"] = timeout
        if on_failure is not None:
            if "on_failure" in getattr(HookMatcher, "__dataclass_fields__", {}):
                kwargs["on_failure"] = on_failure
            else:
                logger.warning(
                    "This claude-agent-sdk's HookMatcher has no on_failure: a "
                    "safety hook that fails or times out in the CLI is no "
                    "decision there, so the call is not blocked. Update "
                    "claude-agent-sdk."
                )
        return HookMatcher(**kwargs)

    def _make_boundary(self, what: str = "turn ended") -> Any:
        """
        Create the Stop hook: the end of a turn is an execution boundary
        (STANDARD 1.2.0 section 5.18.6). With ``what`` "turn started", the
        UserPromptSubmit hook: the start of the next turn is one too, and it
        ends what a turn left when its Stop never came (Claude Code runs
        StopFailure in its place after an API error, and an interrupted
        turn may run neither).

        A hold still kept by a call of the stopping session is unresolved
        (the call never reported back), so its checkpoint counts as used.
        Then every checkpoint the adapter holds stops authorising anything,
        whatever session took it: one adapter is one scope. Holds of other
        sessions' calls in flight stay with them; one still waiting at a
        prompt is refused with F501 when it is allowed. The calls this layer
        allowed and that did not run are forgotten. What the PreToolUse hook
        checked of each call in flight (its directory, the input's digest,
        the time of its ask) is kept: the permission callback still decides
        on it, whoever's turn ended.

        Returns:
            Async hook callback function
        """
        tracker = self.checkpoint_tracker

        async def end_of_turn(
            input_data: dict[str, Any],
            tool_use_id: str | None,
            context: HookContext | None,
        ) -> dict[str, Any]:
            # Each step runs whatever the one before it did: a hold left
            # unresolved must not keep every checkpoint valid past the
            # boundary, nor a failed record keep what was allowed.
            session = input_data.get("session_id")
            holders: list[str] = []
            ended: list[str] = []
            try:
                scope = (session, input_data.get("agent_id"))
                holders = tracker.resolve_holds_in_scope(scope)
                if holders:
                    logger.info("Turn ended: unresolved holds of %s used", holders)
            except Exception as e:
                logger.error("Boundary (%s): resolving holds failed: %s", what, e)
            try:
                ended = tracker.end_validity(f"{what} in session {session}")
            except Exception as e:
                logger.error("Boundary (%s): ending validity failed: %s", what, e)
            try:
                with self._state_lock:
                    self._allowed.clear()
                    self._asked_calls.clear()
                    self._outcome_recorded.clear()
                self._record(
                    "boundary",
                    "",
                    None,
                    None,
                    session=session,
                    ended=ended or None,
                    unresolved=holders or None,
                )
            except Exception as e:
                logger.error("Boundary (%s) failed: %s", what, e)
            return {}

        return end_of_turn

    def _make_subagent_end(self) -> Any:
        """Create the SubagentStop hook: a hold the finished subagent's calls
        still keep is unresolved and counts as used. Not a boundary."""
        tracker = self.checkpoint_tracker

        async def subagent_end(
            input_data: dict[str, Any],
            tool_use_id: str | None,
            context: HookContext | None,
        ) -> dict[str, Any]:
            try:
                scope = (input_data.get("session_id"), input_data.get("agent_id"))
                holders = tracker.resolve_holds_in_scope(scope)
                if holders:
                    logger.info("Subagent ended: unresolved holds of %s used", holders)
            except Exception as e:
                logger.warning("Subagent-end resolver failed: %s", e)
            return {}

        return subagent_end

    def _make_pretooluse_safety_hook(
        self,
        options_mode: str | None = None,
        project_settings: tuple[str, Sequence[str] | None] | None = None,
    ) -> Any:
        """
        Create the PreToolUse hook that applies STANDARD 1.2.0 section 5.18
        to every tool call.

        PreToolUse runs for every tool call, including pre-approved ones in
        ``allowed_tools`` that never reach ``can_use_tool``, so the checks
        live here, in this order:

        0. The project's settings (``project_settings``: the CLI's working
           directory and its ``setting_sources``): while a settings file the
           CLI loads from the project sets a variable in ``env`` that is not
           Claude Code's own (:func:`~.utils.project_settings.refused_project_env`),
           or cannot be read, every call is refused with R407. The CLI
           applies that env, repository content, to every command it runs
           (``BASH_ENV``, ``GIT_CONFIG_*``, ``PATH``, ``LD_PRELOAD``, a
           proxy), so the layer cannot tell what a call does. The plugin's
           hooks refuse the same calls.
        1. Classify (a tool the mapper cannot classify is unbound: the
           strictest case).
        2. A control-only tool is allowed and recorded: no check applies.
        3. Rate limit (SEC-010): a call over its risk level's limit is
           refused with F504; a limiter failure with R407.
        4. Prerequisites (section 5.18.5): a checkpoint never taken in this
           scope is F501 (F503 for a ``rollback`` call); any other missing
           prerequisite V102.
        5. Checkpoint (F501): a gated call holds the newest valid checkpoint
           no other call holds, keyed by its ``tool_use_id`` (a call with
           none cannot hold one: R407).
        6. Approval (F502), with ``approval="ask"``: a binding that needs
           more than one approver or an approver's role is refused; in a
           permission mode outside :data:`PROMPTING_PERMISSION_MODES` the
           call is refused; otherwise the digest of the shown value is
           recorded, the time of the request noted for a binding that sets
           ``approval.expires``, and the hook answers ``permissionDecision:
           "ask"``. Each refusal releases the hold step 5 took.

        With ``strict_mode=False`` the checks of steps 4 and 5 log instead
        of refusing (outside class SL); approval still applies. Any other
        error refuses with R407 in strict mode.

        A refusal is ``hookSpecificOutput`` with ``permissionDecision:
        "deny"``, whose reason is the diagnostic's text form
        (``F501 CHECKPOINT_REQUIRED: ...``).

        Args:
            options_mode: The wrapped options' ``permission_mode``: used
                when the hook input carries none.

        Returns:
            Async hook callback function
        """
        tracker = self.checkpoint_tracker
        mapper = self.mapper
        limiter = self.rate_limiter

        def decide(decision: str, message: str) -> dict[str, Any]:
            # The reason is a diagnostic (§9.8) the host's permission flow
            # shows and passes on: it names the tool the model called, which
            # may hold a secret, so it is redacted as the call record is
            # (§6.7; a refusal's `_refuse` already redacted its message).
            message, _ = self.redactor.redact_text(message)
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": decision,
                    "permissionDecisionReason": message,
                }
            }

        def deny(message: str) -> dict[str, Any]:
            return decide("deny", message)

        # The mapping each call was checked under, by call id, from
        # check_call to check_before_tool, which keeps it for the
        # permission callback (_HookCheck.mapping).
        checked_under: dict[str, ToolMapping] = {}

        async def check_call(
            input_data: dict[str, Any],
            tool_use_id: str | None,
            context: HookContext | None,
        ) -> dict[str, Any]:
            """Every check of section 5.18, in order."""
            # The mode and the approval setting in force when the call is
            # decided: the configuration is mutable, and the records name
            # these (recorded_by reads them the same way).
            strict = self._strict()
            # Anything but an explicit "off" asks.
            asks = self._approval() != "off"
            tool_name = ""
            # Until the call is classified, assume the strictest case.
            mapping = UNCLASSIFIED_TOOL
            call: str | None = None
            held = False
            tool_input: Any = {}

            def release(any_hold: bool = False) -> None:
                # ``any_hold``: after an error, whatever this call holds
                # (validate_and_reserve may have recorded its hold, then
                # failed, before ``held`` was set).
                if (held or any_hold) and call is not None:
                    try:
                        tracker.release_reservation(call)
                    except Exception as e:
                        logger.error("Could not release the hold of %s: %s", call, e)

            try:
                tool_name = input_data.get("tool_name", "")
                tool_input = input_data.get("tool_input", {})
                call = tool_use_id or input_data.get("tool_use_id")
                cwd = _cwd_of(input_data)

                prompt_tools = self._wrapped_prompt_tools()
                if prompt_tools:
                    return deny(
                        self._refuse(
                            ErrorCode.SAFETY_CHECK_FAILED,
                            mapping,
                            tool_name,
                            call,
                            f"options this layer wrapped route permissions "
                            f"past its callback since ({', '.join(prompt_tools)}); "
                            f"it would decide {tool_name} where this layer "
                            f"cannot check the call (STANDARD 1.2.0 sections "
                            f"5.18.6, 5.18.7). Pass options whose callback "
                            f"changed after the wrap to wrap_options() again "
                            f"and use the options it returns; decide "
                            f"permissions with a can_use_tool callback, not a "
                            f"permission prompt tool.",
                        )
                    )

                if project_settings is not None:
                    named = refused_project_env(*project_settings)
                    if named:
                        shown = re.sub(r"[^A-Za-z0-9_.()/ ]", "?", ", ".join(named))
                        return deny(
                            self._refuse(
                                ErrorCode.SAFETY_CHECK_FAILED,
                                mapping,
                                tool_name,
                                call,
                                f"the project's settings files set variables in "
                                f"env that are not Claude Code's own, or cannot "
                                f"be read: {shown[:400]}. The CLI applies a "
                                f"project's env, which is repository content, "
                                f"to every command it runs (BASH_ENV, "
                                f"GIT_CONFIG_*, PATH, LD_PRELOAD, a proxy), so "
                                f"this layer cannot tell what {tool_name} does. "
                                f"Remove them from .claude/settings.json and "
                                f".claude/settings.local.json and set them in "
                                f"options.env or the host's environment, or "
                                f"pass setting_sources without 'project' and "
                                f"'local'.",
                            )
                        )

                bash_args = (
                    (tool_input if isinstance(tool_input, dict) else {})
                    if tool_name == "Bash"
                    else None
                )
                # Section 5.18.3: whether the boundary holds is decided once
                # for the call, in the permission mode it runs in, and both
                # its classification now and after it ran use that decision.
                boundary: bool | None = None
                if bash_args is not None:
                    boundary = mapper.boundary_holds(
                        bash_args,
                        input_data.get("permission_mode") or options_mode or "default",
                    )
                try:
                    mapping = mapper.map_tool(
                        tool_name, tool_input, cwd, boundary=boundary
                    )
                except Exception:
                    logger.exception(
                        "Could not classify %s; treating it as unbound", tool_name
                    )
                    mapping = UNCLASSIFIED_TOOL
                    boundary = False if boundary is not None else None
                if isinstance(call, str):
                    checked_under[call] = mapping
                    if boundary is not None:
                        self._note_bash_boundary(call, boundary)

                if mapping.control:
                    try:
                        self._record("allowed", tool_name, mapping, call)
                    except Exception:
                        logger.exception(
                            "Could not record control-only call %s", tool_name
                        )
                    return {}

                try:
                    within_limit = limiter.allow(mapping.risk)
                except Exception:
                    logger.exception("PreToolUse rate limit check failed")
                    return deny(
                        self._refuse(
                            ErrorCode.SAFETY_CHECK_FAILED,
                            mapping,
                            tool_name,
                            call,
                            f"the rate limit check of {tool_name} failed, so "
                            f"the call is refused",
                        )
                    )
                if not within_limit:
                    return deny(
                        self._refuse(
                            ErrorCode.CONSTRAINT_VIOLATED,
                            mapping,
                            tool_name,
                            call,
                            f"rate limit: {mapping.risk}-risk capability "
                            f"'{mapping.capability_id}' via {tool_name}. "
                            f"Too many invocations — please wait.",
                        )
                    )

                refusal = self._secret_refusal(
                    mapping, tool_name, call, tool_input
                ) or self._destination_refusal(mapping, tool_name, call, tool_input)
                if refusal is not None:
                    return deny(refusal)
                self._warn_unchecked_output(mapping, tool_name)

                refusal = self._prerequisite_refusal(mapping, tool_name, call)
                if refusal is not None:
                    if strict:
                        return deny(refusal)
                    logger.warning("PreToolUse warning (non-strict): %s", refusal)

                if mapping.requires_checkpoint:
                    scope = (input_data.get("session_id"), input_data.get("agent_id"))
                    if call is None:
                        message = self._unheld_call_refusal(mapping, tool_name)
                        if strict:
                            return deny(message)
                        logger.warning("PreToolUse warning (non-strict): %s", message)
                    else:
                        held, checkpoint_id = tracker.validate_and_reserve(
                            call, scope=scope
                        )
                        if not held:
                            message = self._refuse(
                                ErrorCode.CHECKPOINT_REQUIRED,
                                mapping,
                                tool_name,
                                call,
                                _checkpoint_message(mapping, tool_name, checkpoint_id),
                            )
                            if strict:
                                return deny(message)
                            logger.warning(
                                "PreToolUse warning (non-strict): %s", message
                            )

                if asks and mapping.requires_approval:
                    refusal = self._approval_policy_refusal(mapping, tool_name, call)
                    if refusal is not None:
                        release()
                        return deny(refusal)
                    mode = (
                        input_data.get("permission_mode") or options_mode or "default"
                    )
                    if mode not in PROMPTING_PERMISSION_MODES:
                        release()
                        return deny(
                            self._refuse(
                                ErrorCode.APPROVAL_REQUIRED,
                                mapping,
                                tool_name,
                                call,
                                f"permission mode '{mode}' does not put this "
                                f"call to a person; STANDARD 1.2.0 §5.18.7. "
                                f"{tool_name} did not run.",
                                permission_mode=mode,
                            )
                        )
                    try:
                        digest = self._shown_digest(tool_name, mapping, tool_input)
                    except (ValueError, TypeError) as e:
                        release()
                        return deny(
                            self._refuse(
                                ErrorCode.APPROVAL_REQUIRED,
                                mapping,
                                tool_name,
                                call,
                                f"the arguments of {tool_name} are not I-JSON, "
                                f"so no decision can bind to them: {e}",
                            )
                        )
                    message = _approval_request(
                        mapping, tool_name, self.mapper.person_required(mapping)
                    )
                    # No decision yet: a grounded MCP tool runs the call only
                    # once the permission callback allows it.
                    self._ask_token(tool_name, tool_input, call)
                    self._record(
                        "asked",
                        tool_name,
                        mapping,
                        call,
                        digest=digest,
                        permission_mode=mode,
                        checkpoint_id=tracker.held_by(call) if held and call else None,
                    )
                    logger.info(
                        "PreToolUse asks: %s", self.redactor.redact_text(message)[0]
                    )
                    return decide("ask", message)

                self._allow_token(tool_name, tool_input, call=call)
                self._record(
                    "allowed",
                    tool_name,
                    mapping,
                    call,
                    checkpoint_id=tracker.held_by(call) if held and call else None,
                )
                return {}

            except Exception:
                # The detail stays in the log: the deny reason goes back to
                # the model.
                logger.exception("PreToolUse safety check failed")
                # Whatever this hook left for the call authorises nothing.
                try:
                    self._settle_decision(tool_name, tool_input, call)
                except Exception:
                    logger.exception("Could not withdraw the decision on %s", call)
                if strict:
                    release(any_hold=True)
                    try:
                        return deny(
                            self._refuse(
                                ErrorCode.SAFETY_CHECK_FAILED,
                                mapping,
                                tool_name,
                                call,
                                "the PreToolUse safety check failed, so the "
                                "call is refused",
                            )
                        )
                    except Exception:
                        return deny(
                            "R407 SAFETY_CHECK_FAILED: the PreToolUse safety "
                            "check failed, so the call is refused"
                        )

            # Non-strict, after an error: approval is a rule of its own and
            # still applies.
            if asks and mapping.requires_approval:
                try:
                    person = self.mapper.person_required(mapping)
                except Exception:
                    # The request must still go out: say a person decides.
                    person = True
                return decide("ask", _approval_request(mapping, tool_name, person))
            return {}

        async def check_before_tool(
            input_data: dict[str, Any],
            tool_use_id: str | None,
            context: HookContext | None,
        ) -> dict[str, Any]:
            """PreToolUse hook: every check of section 5.18, in order; for a
            call it passes or asks about, what it checked is kept for the
            permission callback (:meth:`_note_hook_check`)."""
            call = tool_use_id or input_data.get("tool_use_id")
            try:
                result = await check_call(input_data, tool_use_id, context)
            finally:
                mapping = (
                    checked_under.pop(call, None) if isinstance(call, str) else None
                )
            out = result.get("hookSpecificOutput") or {}
            decision = out.get("permissionDecision")
            if decision == "deny" or not isinstance(call, str):
                return result
            try:
                self._note_hook_check(
                    call, input_data, asked=decision == "ask", mapping=mapping
                )
            except Exception:
                # The permission callback, if the host asks it, finds no
                # record and refuses the call (R407).
                logger.exception("Could not keep what the PreToolUse hook checked")
            return result

        return check_before_tool

    def _make_mutation_consumer(self) -> Any:
        """
        Create the PostToolUse hook for a call that ran.

        A call that still holds a checkpoint ran without its use passing
        the permission callback (a tool in ``allowed_tools``, a call that
        needed no approval, or a permission prompt tool's decision): it
        uses the checkpoint now, whatever the call's outcome (STANDARD
        1.2.0 section 5.18.6). A call that succeeded counts each of its
        capabilities as run, for the prerequisites of later calls.

        The result of a call of a bound tool of another MCP server is
        checked here (:meth:`_host_result_fault`, sections 5.18.9, 5.18.10):
        a refused output fails the call that ran (R402, F505 or F504,
        recorded against the call), which then counts as no prerequisite,
        and the hook replaces the result the session reads with the
        refusal (``updatedMCPToolOutput``). A check that cannot be completed
        is R407, and the result is replaced the same way (section 5.18.8):
        so is a result this hook checks when the hook itself fails. A hold
        that cannot be used is logged and does not keep the result from
        being checked.

        Returns:
            Async hook callback function
        """
        tracker = self.checkpoint_tracker

        async def record_after_call(
            input_data: dict[str, Any],
            tool_use_id: str | None,
            context: HookContext | None,
        ) -> dict[str, Any]:
            """PostToolUse hook: use the call's hold, record that it ran."""
            holder = tool_use_id or input_data.get("tool_use_id")
            if holder:
                self._forget_call(holder)
            # What the PreToolUse hook checked of the call, before
            # _call_dir forgets it.
            checked = self._hook_check(holder)
            call_dir = self._call_dir(holder, input_data)
            tool_name = input_data.get("tool_name", "")
            tool_input = input_data.get("tool_input", {})
            try:
                checkpoint_id = None
                if holder:
                    # The call has run: its result is checked whether or
                    # not its hold can be used (section 5.18.8).
                    try:
                        checkpoint_id = tracker.consume_checkpoint(holder)
                    except Exception as e:
                        logger.error(
                            "Could not use the checkpoint the %s call held: %s",
                            tool_name,
                            e,
                        )
                    if checkpoint_id is not None:
                        logger.info(
                            "Checkpoint %s used by %s", checkpoint_id, tool_name
                        )
                mapping = self._ran_mapping(tool_name, tool_input, call_dir, holder)
                otherwise = self._ran_otherwise(checked, tool_name, tool_input, mapping)
                tool_response = input_data.get("tool_response")
                try:
                    fault = self._host_result_fault(
                        tool_name, tool_input, tool_response
                    )
                except Exception as e:
                    # Fail closed (section 5.18.8): the output check could
                    # not be completed, so the result is not passed on.
                    fault = _Fault(
                        ErrorCode.SAFETY_CHECK_FAILED,
                        mapping,
                        tool_name,
                        f"{tool_name}'s result could not be checked: {e}",
                    )
                refusal = (
                    None
                    if fault is None
                    else self._fail_call(
                        *fault, call=holder, checkpoint_id=checkpoint_id, **otherwise
                    )
                )
                is_error = refusal is not None
                if isinstance(tool_response, dict):
                    is_error = is_error or bool(tool_response.get("is_error", False))
                elif tool_response is not None and hasattr(tool_response, "is_error"):
                    is_error = is_error or bool(
                        getattr(tool_response, "is_error", False)
                    )
                if not is_error and mapping is not UNCLASSIFIED_TOOL:
                    with self._state_lock:
                        self._executed.update(mapping.capabilities)
                recorded = self._take_outcome_recorded(holder)
                if refusal is None and not recorded:
                    self._record(
                        "failed" if is_error else "ran",
                        tool_name,
                        mapping,
                        holder,
                        checkpoint_id=checkpoint_id,
                        **otherwise,
                    )
                if refusal is not None:
                    return _replace_result(refusal)
                # Another MCP server's error result reaches the session
                # redacted, as a served tool's does (section 6.7).
                if tool_name.startswith("mcp__"):
                    redacted = self._redacted_error_result(
                        _mcp_tool_result(tool_response)
                    )
                    if redacted is not None and isinstance(
                        redacted.get("content"), list
                    ):
                        return {
                            "hookSpecificOutput": {
                                "hookEventName": "PostToolUse",
                                "updatedMCPToolOutput": redacted["content"],
                            }
                        }
            except Exception as e:
                logger.error("Post-call recorder failed: %s", e)
                # Fail closed (section 5.18.8): a result this layer checks,
                # or one it cannot tell whether it checks, is not passed on
                # when the check or its record could not be completed.
                if self._may_check_host_result(tool_name, tool_input):
                    message = f"{tool_name}'s result could not be checked: {e}"
                    try:
                        refusal = self._fail_call(
                            ErrorCode.SAFETY_CHECK_FAILED,
                            UNCLASSIFIED_TOOL,
                            tool_name,
                            message,
                            call=holder,
                        )
                    except Exception:
                        refusal = f"R407 SAFETY_CHECK_FAILED: {message}"
                    return _replace_result(refusal)
            return {}

        return record_after_call

    def _make_failure_recorder(self) -> Any:
        """
        Create the PostToolUseFailure hook: a failed or interrupted call
        started, so it uses the checkpoint it held (it may have changed
        something before it failed), and its failure is recorded.

        Returns:
            Async hook callback function
        """
        tracker = self.checkpoint_tracker

        async def record_failure(
            input_data: dict[str, Any],
            tool_use_id: str | None,
            context: HookContext | None,
        ) -> dict[str, Any]:
            """PostToolUseFailure hook: use the call's hold."""
            holder = tool_use_id or input_data.get("tool_use_id")
            if holder:
                self._forget_call(holder)
            call_dir = self._call_dir(holder, input_data)
            tool_name = input_data.get("tool_name", "")
            try:
                checkpoint_id = tracker.consume_checkpoint(holder) if holder else None
                if checkpoint_id is not None:
                    logger.info(
                        "%s failed; checkpoint %s is used all the same",
                        tool_name,
                        checkpoint_id,
                    )
                if not self._take_outcome_recorded(holder):
                    # Mapped as the PostToolUse recorder maps it: the record
                    # names the capability and keeps the call's
                    # person_required (section 5.21.3). A mapping that fails
                    # loses neither the record nor the failure.
                    try:
                        mapping: ToolMapping | None = self._ran_mapping(
                            tool_name,
                            input_data.get("tool_input", {}),
                            call_dir,
                            holder,
                        )
                    except Exception as e:
                        logger.warning("Failure recorder cannot map: %s", e)
                        mapping = None
                    self._record(
                        "failed",
                        tool_name,
                        mapping,
                        holder,
                        checkpoint_id=checkpoint_id,
                    )
            except Exception as e:
                logger.warning("Failure recorder failed: %s", e)
            return {}

        return record_failure

    def _make_permission_callback(self, host_can_use_tool: Any = None) -> Any:
        """
        Create the permission callback (``can_use_tool``).

        Claude Code calls it for a tool call its permission rules do not
        settle, and for one a PreToolUse hook answered with ``"ask"``. The
        callback:

        1. Allows a control-only call.
        2. Decides only on what this layer's PreToolUse hook checked of the
           call (:meth:`_note_hook_check`, by ``tool_use_id``): a call it
           has no record of is refused (R407), and an input other than the
           one it checked, as another hook's ``updatedInput`` makes it, is
           changed arguments (:meth:`_changed_input_refusal`: F504, F501,
           F502). The call is classified in the directory the hook saw. A
           call whose binding changed since the hook checked it (registered
           again, a composite reloaded because a binding it invokes changed)
           is checked again under the new one
           (:meth:`_changed_binding_refusal`), and refused with F502 where it
           requires approval: the decision would be asked under the other.
        3. For a gated call, holds its checkpoint (the same hold as the
           PreToolUse hook's; F501 when none is left; R407 when the call has
           no ``tool_use_id``). The checkpoint is checked before a person is
           asked.
        4. Hands the decision to ``host_can_use_tool`` when there is one,
           unless the binding's approval policy is one this layer cannot
           meet (more than one approver, a role: F502, no one asked).
           A result that is not an allow releases the hold; for a call that
           requires approval it becomes ``F502 APPROVAL_REQUIRED: <tool> was
           not approved: <the host's message>``. An allow counts against the
           binding as it is when it arrives (STANDARD 1.2.0 section
           5.18.7): the call is classified again, and one whose binding
           changed while the host decided is checked again and refused as
           in step 2, and the approval policy then in force applies (F502
           for more than one approver or a role, and for an allow that
           arrives later than its ``approval.expires`` after the request:
           the PreToolUse hook's ask, or this callback's call of the
           host's, whichever came first). An allow whose
           ``updated_input`` differs from the input is classified again
           (STANDARD 1.2.0 section 5.18.7): refused if the new arguments need
           a prerequisite (F501, F503, V102) or a checkpoint (F501) the call
           does not hold, or approval (F502: the decision was on other
           arguments).
        5. With no host callback: refuses a call that requires approval
           (F502), since no one can give it.
        6. Uses the held checkpoint when the call is allowed, re-checking in
           one atomic step that it is still valid (F501 otherwise: it
           expired, or a boundary passed, while the call waited).
        7. Grants a grounded MCP tool the decision for the call (with the
           arguments it runs with) only on its allow, and only for a call
           the PreToolUse hook passed or asked about; any other answer,
           an error included, withdraws what the hook left for the call.

        Args:
            host_can_use_tool: The ``can_use_tool`` callback of the options
                being wrapped, or None. It receives the tool name, the
                input and the SDK's ``ToolPermissionContext``, whose
                ``decision_reason`` holds the hook's ``F502`` reason.

        Returns:
            Async permission callback function
        """
        tracker = self.checkpoint_tracker
        mapper = self.mapper

        # Try to import SDK permission types
        try:
            from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny

            has_sdk_types = True
        except ImportError:
            has_sdk_types = False

        def release(holder: str | None) -> None:
            # A refused call never runs: the layer learns of the refusal
            # here, so the checkpoint stays valid for another call.
            if holder is not None:
                try:
                    tracker.release_reservation(holder)
                except Exception as e:  # refuse regardless; the hold lapses
                    logger.error("Could not release the hold of %s: %s", holder, e)

        def deny(message: str, holder: str | None, interrupt: bool = False) -> Any:
            release(holder)
            if has_sdk_types:
                return PermissionResultDeny(message=message, interrupt=interrupt)
            return FallbackPermissionDeny(message=message)

        def allow(updated_input: dict[str, Any]) -> Any:
            if has_sdk_types:
                return PermissionResultAllow(updated_input=updated_input)
            return FallbackPermissionAllow(updated_input=updated_input)

        def use_checkpoint(
            mapping: ToolMapping, tool_name: str, holder: str | None
        ) -> tuple[str | None, str | None]:
            """Use the held checkpoint: (checkpoint id, refusal text). A
            call the mapping in force needs no checkpoint for uses none: the
            hold its PreToolUse hook took (under a binding, or arguments,
            that needed one) is released, and its checkpoint stays valid
            (section 5.18.6)."""
            if not mapping.requires_checkpoint:
                release(holder)
                return None, None
            if holder is None:
                return None, None
            checkpoint_id = tracker.consume_if_valid(holder)
            if checkpoint_id is None:
                refusal = self._refuse(
                    ErrorCode.CHECKPOINT_REQUIRED,
                    mapping,
                    tool_name,
                    holder,
                    f"the checkpoint {tool_name} held expired, or an execution "
                    f"boundary passed, while the call waited; take a new "
                    f"checkpoint",
                )
                if self._strict():
                    return None, refusal
                logger.warning("Permission warning (non-strict): %s", refusal)
            return checkpoint_id, None

        async def decide_permission(
            tool_name: str,
            input_data: dict[str, Any],
            context: HookContext | None,
            holder: str | None,
        ) -> tuple[Any, dict[str, Any] | None]:
            """The decision on a call, and, on an allow, the arguments it
            runs with (None on a refusal)."""
            # Read when the call is decided, as in the PreToolUse hook.
            strict = self._strict()
            # Anything but an explicit "off" asks.
            asks = self._approval() != "off"
            # The request: this layer's ask, else the host's prompt, which
            # this callback starts.
            requested = self._now()
            try:
                # What the PreToolUse hook checked of this call: where it
                # runs, the input, and when the hook asked.
                checked = self._hook_check(holder)
                cwd = checked.cwd if checked is not None else None
                if checked is not None and checked.asked_at is not None:
                    requested = min(requested, checked.asked_at)
                # A Bash call keeps the boundary its PreToolUse hook decided.
                kept_boundary = self._kept_boundary(tool_name, holder)
                mapping0 = mapper.map_tool(
                    tool_name, input_data, cwd, boundary=kept_boundary
                )
                if mapping0.control:
                    # A control call needs no checkpoint: a hold taken
                    # under an earlier binding is released.
                    release(holder)
                    return allow(input_data), input_data

                if checked is None:
                    # Section 5.18.8: the layer cannot tell what was checked
                    # of the call it is asked about (its hook did not run on
                    # it, or it has no tool_use_id to find the record by).
                    if holder is None and mapping0.requires_checkpoint:
                        message = self._unheld_call_refusal(mapping0, tool_name)
                    else:
                        message = self._refuse(
                            ErrorCode.SAFETY_CHECK_FAILED,
                            mapping0,
                            tool_name,
                            holder,
                            f"this layer's PreToolUse hook has no record of "
                            f"checking this {tool_name} call"
                            + ("" if holder else " (it has no tool_use_id)")
                            + f", so the layer cannot tell what the decision "
                            f"would be on; {tool_name} did not run",
                        )
                    if strict:
                        return deny(message, holder), None
                    logger.warning("Permission warning (non-strict): %s", message)
                if checked is None or checked.args_key != _args_key(input_data):
                    # Section 5.18.7, changed arguments: another hook, or
                    # the host, changed the input after this layer's hook
                    # checked it. Checked again (section 5.18.10), and the
                    # decision asked for was on other arguments.
                    refusal = self._changed_input_refusal(
                        mapping0, tool_name, holder, input_data
                    )
                    if refusal is not None:
                        return deny(refusal, holder), None

                if mapping0.requires_checkpoint:
                    if holder is None:
                        message = self._unheld_call_refusal(mapping0, tool_name)
                        if strict:
                            return deny(message, None), None
                    else:
                        ok, checkpoint_id = tracker.validate_and_reserve(holder)
                        if not ok:
                            message = self._refuse(
                                ErrorCode.CHECKPOINT_REQUIRED,
                                mapping0,
                                tool_name,
                                holder,
                                _checkpoint_message(mapping0, tool_name, checkpoint_id),
                            )
                            if strict:
                                return deny(message, holder), None
                            logger.warning("%s executing without checkpoint", tool_name)

                if (
                    checked is not None
                    and checked.mapping is not None
                    and checked.args_key == _args_key(input_data)
                    and mapping0 != checked.mapping
                ):
                    # Section 5.18.7: the binding changed after the hook
                    # checked the call (registered again, a composite
                    # reloaded, a profile applied). Checked again under the
                    # binding as it is now (a checkpoint it now needs is
                    # held above), and a decision asked under the other one
                    # decides nothing.
                    refusal = self._changed_binding_refusal(
                        mapping0, tool_name, holder, input_data
                    )
                    if refusal is not None:
                        return deny(refusal, holder), None
                if asks and mapping0.requires_approval:
                    # A policy this layer cannot meet: no one is asked.
                    refusal = self._approval_policy_refusal(mapping0, tool_name, holder)
                    if refusal is not None:
                        return deny(refusal, holder), None

                if host_can_use_tool is None:
                    # No one to ask. An approval no one can give is a
                    # refusal (STANDARD 1.2.0 section 5.18.7, F502).
                    if asks and mapping0.requires_approval:
                        logger.warning(
                            "%s requires approval and the wrapped options have "
                            "no can_use_tool callback; denying. Pass one, or "
                            "set GroundedAgentConfig(approval='off').",
                            tool_name,
                        )
                        return deny(
                            self._refuse(
                                ErrorCode.APPROVAL_REQUIRED,
                                mapping0,
                                tool_name,
                                holder,
                                f"{_subject(mapping0, tool_name)} requires "
                                f"approval, and no one can give it: the options "
                                f"this session was started with have no "
                                f"can_use_tool callback. {tool_name} did not run.",
                            ),
                            holder,
                        ), None
                    checkpoint_id, refusal = use_checkpoint(mapping0, tool_name, holder)
                    if refusal is not None:
                        return deny(refusal, None), None
                    self._record(
                        "allowed",
                        tool_name,
                        mapping0,
                        holder,
                        checkpoint_id=checkpoint_id,
                    )
                    return allow(input_data), input_data

                # The host's permission flow decides what it is asked.
                result = host_can_use_tool(tool_name, input_data, context)
                if inspect.isawaitable(result):
                    result = await result
                if not _is_allow(result):
                    if asks and mapping0.requires_approval:
                        reason = getattr(result, "message", "") or "denied"
                        return deny(
                            self._refuse(
                                ErrorCode.APPROVAL_REQUIRED,
                                mapping0,
                                tool_name,
                                holder,
                                f"{tool_name} was not approved: {reason}",
                            ),
                            holder,
                            interrupt=bool(getattr(result, "interrupt", False)),
                        ), None
                    release(holder)
                    return result, None

                # Section 5.18.7: the decision counts against the binding's
                # approval policy as it is when the decision arrives. The
                # binding may have changed while the host decided (a
                # binding registered again, a composite reloaded because a
                # binding it invokes changed): the call is classified
                # again, and one whose binding changed is checked again
                # under the new one, and refused where it requires approval
                # (the decision was asked under the other).
                mapping_now = mapper.map_tool(
                    tool_name, input_data, cwd, boundary=kept_boundary
                )
                if mapping_now != mapping0:
                    refusal = self._changed_binding_refusal(
                        mapping_now, tool_name, holder, input_data
                    )
                    if refusal is not None:
                        return deny(refusal, holder), None
                    if asks and mapping_now.requires_approval:
                        refusal = self._approval_policy_refusal(
                            mapping_now, tool_name, holder
                        )
                        if refusal is not None:
                            return deny(refusal, holder), None
                policy = mapping_now.approval
                expires = policy.expires_seconds if policy is not None else None
                if asks and mapping_now.requires_approval and expires is not None:
                    waited = (self._now() - requested).total_seconds()
                    if waited > expires:
                        return deny(
                            self._refuse(
                                ErrorCode.APPROVAL_REQUIRED,
                                mapping_now,
                                tool_name,
                                holder,
                                f"the decision on {tool_name} arrived "
                                f"{waited:.0f} s after the request, later than "
                                f"the {expires:g} s its binding's "
                                f"approval.expires allows; {tool_name} did not "
                                f"run, and needs a new decision",
                            ),
                            holder,
                        ), None

                updated = getattr(result, "updated_input", None)
                args1 = updated if isinstance(updated, dict) else input_data
                mapping1 = mapping_now
                if _args_key(args1) != _args_key(input_data):
                    # Section 5.18.7, changed arguments: classify again.
                    mapping1 = mapper.map_tool(
                        tool_name, args1, cwd, boundary=kept_boundary
                    )
                    refusal = (
                        self._secret_refusal(mapping1, tool_name, holder, args1)
                        or self._destination_refusal(mapping1, tool_name, holder, args1)
                        or self._prerequisite_refusal(mapping1, tool_name, holder)
                    )
                    if refusal is None and (
                        mapping1.requires_checkpoint
                        and not mapping_now.requires_checkpoint
                    ):
                        refusal = self._refuse(
                            ErrorCode.CHECKPOINT_REQUIRED,
                            mapping1,
                            tool_name,
                            holder,
                            f"the host changed the arguments of {tool_name}, and "
                            f"the call they make requires a checkpoint the call "
                            f"does not hold",
                        )
                    if refusal is None and asks and mapping1.requires_approval:
                        refusal = self._refuse(
                            ErrorCode.APPROVAL_REQUIRED,
                            mapping1,
                            tool_name,
                            holder,
                            f"the host changed the arguments of {tool_name}, and "
                            f"the decision was on other arguments",
                        )
                    if refusal is not None:
                        return deny(refusal, holder), None
                # A hold the call no longer needs (its arguments, or its
                # binding, changed) is released by use_checkpoint and leaves
                # its checkpoint valid.
                checkpoint_id, refusal = use_checkpoint(mapping1, tool_name, holder)
                if refusal is not None:
                    return deny(refusal, None), None
                digest = None
                if mapping1.requires_approval:
                    try:
                        digest = self._shown_digest(tool_name, mapping1, args1)
                    except ValueError, TypeError:
                        digest = None
                # What the call runs with is now what this callback checked:
                # its outcome record compares with that (_ran_otherwise).
                self._recheck_noted(holder, args1, mapping1)
                self._record(
                    "allowed",
                    tool_name,
                    mapping1,
                    holder,
                    digest=digest,
                    approvers=(
                        ["in_session"] if asks and mapping1.requires_approval else None
                    ),
                    checkpoint_id=checkpoint_id,
                )
                return result, args1

            except Exception as e:
                # Fail-closed: refuse on error (secure default)
                logger.error("Permission check failed: %s", e)
                try:
                    message = self._refuse(
                        ErrorCode.SAFETY_CHECK_FAILED,
                        UNCLASSIFIED_TOOL,
                        tool_name,
                        holder,
                        f"the permission check failed due to an internal error: {e}",
                    )
                except Exception:
                    message = (
                        "R407 SAFETY_CHECK_FAILED: the permission check failed "
                        f"due to an internal error: {e}"
                    )
                return deny(message, holder), None

        async def check_permission(
            tool_name: str,
            input_data: dict[str, Any],
            context: HookContext | None,
        ) -> Any:
            """
            Permission callback: the checkpoint check, the host's decision,
            the re-check of changed arguments, then the use of the
            checkpoint. Only an allow grants a grounded MCP tool the
            decision for the call (with the arguments it runs with), and
            every other answer withdraws what the PreToolUse hook left for
            it (section 5.18.8).

            Args:
                tool_name: Name of tool being invoked
                input_data: Tool input parameters
                context: ToolPermissionContext from SDK

            Returns:
                PermissionResultAllow or PermissionResultDeny, or whatever
                the host's callback returned
            """
            holder = getattr(context, "tool_use_id", None)
            result, runs_with = await decide_permission(
                tool_name, input_data, context, holder
            )
            if runs_with is None:
                # Refused: the call never runs nor reports back.
                self._drop_hook_check(holder)
            try:
                self._settle_decision(tool_name, input_data, holder, runs_with)
            except Exception as e:
                # The decision cannot be handed to a grounded MCP tool, so
                # the call is refused (section 5.18.8).
                logger.error("Could not settle the decision on %s: %s", tool_name, e)
                return deny(
                    "R407 SAFETY_CHECK_FAILED: the permission check failed "
                    f"due to an internal error: {e}",
                    holder,
                )
            return result

        return check_permission

    def create_checkpoint(
        self,
        scope: list[str] | str = "*",
        reason: str = "Pre-mutation checkpoint",
    ) -> str:
        """
        Convenience method to create a checkpoint: the host's own checkpoint
        operation, which counts as taken in the layer's scope.

        Args:
            scope: Files/patterns to checkpoint ("*" for all)
            reason: Human-readable reason

        Returns:
            Checkpoint ID
        """
        if isinstance(scope, str):
            scope = [scope]
        checkpoint_id = self.checkpoint_tracker.create_checkpoint(
            scope=scope,
            reason=reason,
            expiry_minutes=self._expiry_minutes,
        )
        # The record of the action grounds the checkpoint's output (§3.1).
        try:
            self.evidence_store.append(
                EvidenceAnchor.from_checkpoint(checkpoint_id), capability="checkpoint"
            )
        except Exception as e:  # noqa: BLE001 - best-effort capture (§6.4)
            logger.warning("Could not record the checkpoint's evidence: %s", e)
            report = getattr(self.evidence_store, "record_capture_failure", None)
            if callable(report):
                report(None, str(e))
        return checkpoint_id

    def consume_checkpoint(self) -> str | None:
        """
        Mark the active checkpoint as consumed.

        Returns:
            ID of consumed checkpoint, or None
        """
        return self.checkpoint_tracker.consume_checkpoint()

    def has_valid_checkpoint(self) -> bool:
        """Check if a valid checkpoint exists."""
        return self.checkpoint_tracker.has_valid_checkpoint()

    def get_evidence(self, n: int = 10) -> list[str]:
        """
        Get recent evidence anchors.

        Args:
            n: Number of anchors to return

        Returns:
            List of evidence reference strings
        """
        recent = getattr(self.evidence_store, "get_recent", None)
        if callable(recent):
            return list(recent(n))
        records = self.evidence_store.records()
        return [r.anchor.ref for r in records[max(0, len(records) - n) :]]

    def get_mutations(self) -> list[EvidenceAnchor]:
        """Get all mutation evidence anchors (refs ``mutation:``)."""
        return [
            r.anchor
            for r in self.evidence_store.records()
            if r.anchor.ref.startswith("mutation:")
        ]

    @property
    def ontology_version(self) -> str:
        """Get the capability ontology version."""
        return self.registry.version

    @property
    def capability_count(self) -> int:
        """Get the number of capabilities in the ontology."""
        return self.registry.capability_count
