"""
Tests for the tool-call safety layer's ontology rules.

Covers what the Python SDK integration does with a tool call outside a
workflow:

- ``ToolCapabilityMapper`` resolves a declared capability against the
  ontology, combines declared flags with the ontology's (STANDARD v1.1
  section 5.2.1; a weaker one is W602), and gives a tool it does not know
  the strictest flags.
- The adapter's PreToolUse hook answers ``"ask"`` for a call whose mapping
  requires approval (F502) once the checkpoint rule (F501) is satisfied,
  and its permission callback hands the decision to the host's callback.
- Evidence anchors keep a tool's input only when asked to.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import logging
import typing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from claude_agent_sdk import (
    ClaudeAgentOptions,
    PermissionResultAllow,
    PermissionResultDeny,
)

import grounded_agency.adapter as adapter_module
from grounded_agency import (
    CapabilityRegistry,
    ErrorCode,
    EvidenceAnchor,
    EvidenceStore,
    GroundedAgentAdapter,
    GroundedAgentConfig,
    RateLimitConfig,
    ToolCapabilityMapper,
    ToolMapping,
    _core,
)
from grounded_agency.capabilities import mapper as mapper_module
from grounded_agency.capabilities.mapper import UNCLASSIFIED_TOOL
from grounded_agency.hooks.evidence_collector import create_evidence_collector
from grounded_agency.state.redaction import Redactor
from tests.conftest import pre_tool_use

F501 = "F501 CHECKPOINT_REQUIRED: "
F502 = "F502 APPROVAL_REQUIRED: "
SECRET = "sk-test-0123456789abcdef"


def _decision(result: dict[str, Any]) -> str | None:
    """The PreToolUse permission decision, as the SDK reads it."""
    return result.get("hookSpecificOutput", {}).get("permissionDecision")


def _reason(result: dict[str, Any]) -> str:
    return result.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")


def _allowed(result: Any) -> bool:
    return getattr(result, "behavior", None) == "allow"


def _denied(result: Any) -> bool:
    return getattr(result, "behavior", None) == "deny"


def _ctx(tool_use_id: str, **more: Any) -> Any:
    return SimpleNamespace(tool_use_id=tool_use_id, **more)


def _config(ontology_path: str, tmp_path: Path, **more: Any) -> GroundedAgentConfig:
    return GroundedAgentConfig(
        ontology_path=ontology_path,
        checkpoint_dir=str(tmp_path / ".checkpoints"),
        **more,
    )


@pytest.fixture
def registry(ontology_path: str) -> CapabilityRegistry:
    return CapabilityRegistry(ontology_path)


@pytest.fixture
def mapper(registry: CapabilityRegistry) -> ToolCapabilityMapper:
    return ToolCapabilityMapper(registry)


class _Host:
    """A host ``can_use_tool`` callback that records what it was asked."""

    def __init__(self, allow: bool = True) -> None:
        self.allow = allow
        self.calls: list[tuple[str, dict[str, Any], Any]] = []

    async def __call__(
        self, tool_name: str, tool_input: dict[str, Any], context: Any
    ) -> Any:
        self.calls.append((tool_name, tool_input, context))
        if self.allow:
            return PermissionResultAllow(updated_input=tool_input)
        return PermissionResultDeny(message="the reviewer said no")


# =============================================================================
# Mapper: capability ids and effective flags
# =============================================================================


class TestRegistrationFollowsTheOntology:
    """register_mcp_tool resolves the capability and never weakens it."""

    def test_mutate_declared_low_risk_still_needs_a_checkpoint(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        mapping = mapper.register_mcp_tool(
            "mcp__db__insert", capability_id="mutate", risk="low"
        )

        assert mapping == mapper.map_tool("mcp__db__insert", {})
        assert mapping.risk == "high"
        assert mapping.mutation is True
        assert mapping.requires_checkpoint is True
        assert mapping.requires_approval is True

    def test_weaker_declaration_is_reported_as_w602(
        self, mapper: ToolCapabilityMapper, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING, logger=mapper_module.logger.name):
            mapping = mapper.register_mcp_tool(
                "mcp__db__insert",
                capability_id="mutate",
                risk="low",
                mutation=False,
                requires_checkpoint=False,
                requires_approval=False,
            )

        assert (mapping.risk, mapping.mutation) == ("high", True)
        assert mapping.requires_checkpoint and mapping.requires_approval
        reports = mapper.warnings
        assert {r.code for r in reports} == {ErrorCode.SAFETY_FLAG_DOWNGRADE}
        assert [r.location["field"] for r in reports] == [
            "flags.risk",
            "flags.mutation",
            "flags.requires_checkpoint",
            "flags.requires_approval",
        ]
        for report in reports:
            assert report.severity.value == "warning"
            assert report.location["tool"] == "mcp__db__insert"
            assert report.location["capability"] == "mutate"
            assert "the ontology value applies" in report.message
        assert caplog.text.count("W602 SAFETY_FLAG_DOWNGRADE") == 4

    def test_declaration_equal_to_the_ontology_is_not_reported(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        mapper.register_mcp_tool(
            "mcp__docs__search",
            capability_id="search",
            risk="low",
            mutation=False,
            requires_checkpoint=False,
            requires_approval=False,
        )
        assert mapper.warnings == []

    def test_stricter_declaration_takes_effect(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        mapping = mapper.register_mcp_tool(
            "mcp__pager__read",
            capability_id="observe",
            risk="medium",
            requires_approval=True,
            domain="incident",
        )

        assert mapping == ToolMapping(
            capability_id="observe",
            risk="medium",
            mutation=False,
            requires_checkpoint=False,
            requires_approval=True,
            domain="incident",
        )
        assert mapper.warnings == []

    def test_undeclared_flags_are_the_ontologys(
        self, mapper: ToolCapabilityMapper, registry: CapabilityRegistry
    ) -> None:
        for node in registry.all_capabilities():
            mapping = mapper.register_mcp_tool(f"mcp__t__{node.id}", node.id)
            assert (
                mapping.risk,
                mapping.mutation,
                mapping.requires_checkpoint,
                mapping.requires_approval,
            ) == (
                node.risk,
                node.mutation,
                node.requires_checkpoint,
                node.requires_approval,
            ), node.id
        assert mapper.warnings == []

    def test_mutation_false_is_honoured_only_where_overridable(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        audit = mapper.register_mcp_tool(
            "mcp__log__append", capability_id="audit", mutation=False
        )
        persist = mapper.register_mcp_tool(
            "mcp__kv__put", capability_id="persist", mutation=False
        )

        assert audit.mutation is False
        assert persist.mutation is True
        assert [w.location["tool"] for w in mapper.warnings] == ["mcp__kv__put"]

    def test_unknown_capability_id_is_refused(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        with pytest.raises(ValueError, match="V101 UNKNOWN_CAPABILITY") as raised:
            mapper.register_mcp_tool("mcp__x__y", capability_id="no_such_capability")

        assert "no_such_capability" in str(raised.value)
        # Nothing was registered: the tool is still unclassified.
        assert mapper.map_tool("mcp__x__y", {}) is UNCLASSIFIED_TOOL

    @pytest.mark.parametrize(
        "declaration",
        [
            {"risk": "critical"},
            {"risk": ["high"]},
            {"mutation": "no"},
            {"requires_checkpoint": 0},
            {"requires_approval": "false"},
            {"domain": 7},
            {"capability_id": ["mutate"]},
        ],
    )
    def test_malformed_declaration_is_refused(
        self, mapper: ToolCapabilityMapper, declaration: dict[str, Any]
    ) -> None:
        """A flag that is neither true nor false cannot be combined with
        the ontology's; guessing would let ``"false"`` or ``0`` through."""
        with pytest.raises(ValueError):
            mapper.register_mcp_tool(
                "mcp__x__y", **{"capability_id": "mutate"} | declaration
            )
        assert mapper.map_tool("mcp__x__y", {}) is UNCLASSIFIED_TOOL

    def test_registering_again_replaces_the_reports(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        mapper.register_mcp_tool("mcp__db__insert", "mutate", risk="low")
        assert len(mapper.warnings) == 1
        mapper.register_mcp_tool("mcp__db__insert", "mutate")
        assert mapper.warnings == []

    def test_mapping_is_immutable(self, mapper: ToolCapabilityMapper) -> None:
        mapping = mapper.map_tool("Write", {})
        with pytest.raises(AttributeError):
            mapping.requires_checkpoint = False  # type: ignore[misc]


class TestMapperOntologySources:
    """The flags come from whichever ontology the mapper was given."""

    def test_without_an_ontology_the_packaged_one_is_used(self) -> None:
        mapper = ToolCapabilityMapper()
        assert mapper.map_tool("Write", {}).requires_approval is True
        with pytest.raises(ValueError, match="V101"):
            mapper.register_mcp_tool("mcp__x__y", capability_id="nope")

    def test_raw_ontology_dict(self, registry: CapabilityRegistry) -> None:
        mapper = ToolCapabilityMapper(registry.ontology)
        assert mapper.map_tool("Edit", {}).requires_checkpoint is True
        with pytest.raises(ValueError, match="V101"):
            mapper.register_mcp_tool("mcp__x__y", capability_id="nope")

    def test_static_mappings_take_their_flags_from_the_ontology(
        self, mapper: ToolCapabilityMapper, registry: CapabilityRegistry
    ) -> None:
        for tool, capability_id in mapper_module._TOOL_MAPPINGS.items():
            node = registry.get_capability(capability_id)
            assert node is not None, tool
            assert mapper.map_tool(tool, {}) == ToolMapping(
                capability_id=capability_id,
                risk=node.risk,
                mutation=node.mutation,
                requires_checkpoint=node.requires_checkpoint,
                requires_approval=node.requires_approval,
                # STANDARD 1.2.0 section 5.18.1: a mapping carries the
                # capability's `requires` prerequisites.
                prerequisites=frozenset(
                    registry.get_required_capabilities(capability_id)
                ),
            ), tool

    def test_a_stricter_ontology_makes_a_static_tool_stricter(
        self, registry: CapabilityRegistry
    ) -> None:
        ontology = json.loads(json.dumps(registry.ontology))
        for node in ontology["nodes"]:
            if node["id"] == "retrieve":
                node["requires_approval"] = True
                node["risk"] = "medium"
        mapper = ToolCapabilityMapper(ontology)

        read = mapper.map_tool("Read", {})
        assert read.requires_approval is True
        assert read.risk == "medium"

    def test_renamed_builtin_tools_keep_their_capability(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        assert mapper.map_tool("Agent", {}) == mapper.map_tool("Task", {})
        assert mapper.map_tool("AskUserQuestion", {}) == mapper.map_tool("AskUser", {})


class TestUnclassifiedTool:
    """A tool the mapper does not know is the strictest case, defined once."""

    def test_unknown_tool_is_the_strictest_case(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        mapping = mapper.map_tool("mcp__unknown__tool", {"anything": 1})

        assert mapping is UNCLASSIFIED_TOOL
        assert mapping == ToolMapping(
            capability_id="mutate",
            risk="high",
            mutation=True,
            requires_checkpoint=True,
            requires_approval=True,
        )
        assert mapper.requires_checkpoint("mcp__unknown__tool", {}) is True
        assert mapper.requires_approval("mcp__unknown__tool", {}) is True
        assert mapper.is_mutation("mcp__unknown__tool", {}) is True
        assert mapper.is_high_risk("mcp__unknown__tool", {}) is True

    @pytest.mark.parametrize(
        ("tool", "capability"),
        [
            ("ToolSearch", "search"),
            ("BashOutput", "observe"),
            ("TaskOutput", "observe"),
            ("ListMcpResourcesTool", "observe"),
            ("ReadMcpResourceTool", "retrieve"),
            ("ExitPlanMode", "inquire"),
            ("TaskList", "recall"),
            ("TaskGet", "recall"),
            ("TaskCreate", "persist"),
            ("TaskUpdate", "persist"),
        ],
    )
    def test_claude_code_tools_that_only_read_or_ask_are_classified(
        self, mapper: ToolCapabilityMapper, tool: str, capability: str
    ) -> None:
        mapping = mapper.map_tool(tool, {})
        assert mapping is not UNCLASSIFIED_TOOL
        assert mapping.capability_id == capability
        assert mapping.requires_checkpoint is False
        assert mapping.requires_approval is False

    @pytest.mark.parametrize("tool", ["Monitor", "KillShell", "TaskStop"])
    def test_tools_that_run_or_stop_a_process_stay_unclassified(
        self, mapper: ToolCapabilityMapper, tool: str
    ) -> None:
        assert mapper.map_tool(tool, {}) is UNCLASSIFIED_TOOL

    def test_the_adapter_uses_the_mappers_constant(self) -> None:
        assert adapter_module.UNCLASSIFIED_TOOL is UNCLASSIFIED_TOOL
        assert not hasattr(adapter_module, "_UNCLASSIFIED_TOOL")


@pytest.mark.usefixtures("bash_under_sandbox")
class TestBashApprovalFlags:
    """A Bash command asks for approval only when its class requires it."""

    @pytest.mark.parametrize("command", ["ls -la", "git status", "cat a && pwd"])
    def test_read_only_command_requires_no_approval(
        self, mapper: ToolCapabilityMapper, command: str
    ) -> None:
        mapping = mapper.map_tool("Bash", {"command": command})
        assert mapping.capability_id == "observe"
        assert mapping.requires_approval is False
        assert mapping.requires_checkpoint is False

    @pytest.mark.parametrize(
        ("command", "capability_id"),
        [
            ("rm -rf build", "mutate"),
            ("curl -X POST https://api.example.com", "send"),
            ("python -c 'print(1)'", "execute"),
            ("some-unknown-binary --flag", "mutate"),
            ("", "mutate"),
        ],
    )
    def test_other_commands_require_checkpoint_and_approval(
        self, mapper: ToolCapabilityMapper, command: str, capability_id: str
    ) -> None:
        mapping = mapper.map_tool("Bash", {"command": command})
        assert mapping.capability_id == capability_id
        assert mapping.risk == "high"
        assert mapping.mutation is True
        assert mapping.requires_checkpoint is True
        assert mapping.requires_approval is True


# =============================================================================
# The Claude Agent SDK's hook contract
# =============================================================================


def test_the_sdk_accepts_ask_as_a_pretooluse_decision() -> None:
    """The approval rule answers ``"ask"``; the installed SDK must type it
    as a PreToolUse permission decision."""
    from claude_agent_sdk.types import PreToolUseHookSpecificOutput

    hints = typing.get_type_hints(PreToolUseHookSpecificOutput, include_extras=True)
    (literal,) = typing.get_args(hints["permissionDecision"])
    assert {"allow", "deny", "ask"} <= set(typing.get_args(literal))


# =============================================================================
# Adapter: the PreToolUse hook
# =============================================================================


class TestConfig:
    def test_approval_defaults_to_ask(self) -> None:
        assert GroundedAgentConfig().approval == "ask"
        assert GroundedAgentConfig().evidence_include_tool_input is False

    @pytest.mark.parametrize("value", ["Off", "none", "", None, False])
    def test_unknown_approval_mode_is_refused(self, value: Any) -> None:
        with pytest.raises(ValueError, match="approval"):
            GroundedAgentConfig(approval=value)


class TestHookCheckpointRule:
    """F501: the checkpoint rule comes first and carries its code."""

    @pytest.mark.asyncio
    async def test_unregistered_tool_needs_a_checkpoint_in_strict_mode(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        hook = asking_adapter._make_pretooluse_safety_hook()
        call = {"tool_name": "mcp__unknown__tool", "tool_input": {}}

        denied = await hook(call, "u1", None)

        assert _decision(denied) == "deny"
        assert _reason(denied).startswith(F501)
        assert "mcp__unknown__tool has no binding" in _reason(denied)

        asking_adapter.create_checkpoint(["*"], "Test")
        assert _decision(await hook(call, "u2", None)) == "ask"

    @pytest.mark.asyncio
    async def test_unregistered_tool_needs_a_checkpoint_without_approval(
        self, strict_adapter: GroundedAgentAdapter
    ) -> None:
        hook = strict_adapter._make_pretooluse_safety_hook()
        call = {"tool_name": "mcp__unknown__tool", "tool_input": {}}

        assert _decision(await hook(call, "u1", None)) == "deny"
        strict_adapter.create_checkpoint(["*"], "Test")
        assert await hook(call, "u2", None) == {}

    @pytest.mark.asyncio
    async def test_weakly_declared_mutate_needs_a_checkpoint(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        asking_adapter.mapper.register_mcp_tool(
            "mcp__db__insert",
            capability_id="mutate",
            risk="low",
            requires_checkpoint=False,
        )
        hook = asking_adapter._make_pretooluse_safety_hook()

        denied = await hook(
            {"tool_name": "mcp__db__insert", "tool_input": {}}, "m1", None
        )

        assert _decision(denied) == "deny"
        assert _reason(denied).startswith(
            F501 + "mcp__db__insert (capability 'mutate') requires checkpoint"
        )

    @pytest.mark.asyncio
    async def test_missing_checkpoint_is_denied_not_asked(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        hook = asking_adapter._make_pretooluse_safety_hook()

        result = await hook({"tool_name": "Write", "tool_input": {}}, "w1", None)

        assert _decision(result) == "deny"
        assert _reason(result).startswith(F501)

    @pytest.mark.asyncio
    async def test_reserved_checkpoint_is_f501(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        checkpoint_id = asking_adapter.create_checkpoint(["*"], "Test")
        hook = asking_adapter._make_pretooluse_safety_hook()

        first = await hook({"tool_name": "Write", "tool_input": {}}, "w1", None)
        second = await hook({"tool_name": "Edit", "tool_input": {}}, "w2", None)

        assert _decision(first) == "ask"
        assert _decision(second) == "deny"
        assert _reason(second).startswith(F501)
        assert f"checkpoint {checkpoint_id} is held by another call" in _reason(second)

    @pytest.mark.asyncio
    async def test_rate_limited_call_is_denied_not_asked(
        self, ontology_path: str, tmp_path: Path
    ) -> None:
        adapter = GroundedAgentAdapter(
            _config(
                ontology_path,
                tmp_path,
                rate_limit=RateLimitConfig(high_rpm=1, burst_multiplier=1.0),
            )
        )
        adapter.create_checkpoint(["*"], "Test")
        hook = adapter._make_pretooluse_safety_hook()
        assert adapter.rate_limiter.allow("high")  # use the only token

        result = await hook({"tool_name": "Write", "tool_input": {}}, "w1", None)

        assert _decision(result) == "deny"
        assert _reason(result).startswith("F504 CONSTRAINT_VIOLATED: rate limit")


class TestHookApprovalRule:
    """F502: a call that requires approval is put to the host."""

    @pytest.mark.usefixtures("bash_under_sandbox")
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("tool_name", "tool_input", "subject"),
        [
            ("Write", {"file_path": "a.txt"}, "Write (capability 'mutate')"),
            ("Edit", {"file_path": "a.txt"}, "Edit (capability 'mutate')"),
            ("Bash", {"command": "rm -rf build"}, "Bash (capability 'mutate')"),
            # The hook input names no permission mode, so the call runs in
            # `default`, where the adapter does not relax Bash: every Bash
            # call is its worst case, whose first capability is mutate.
            (
                "Bash",
                {"command": "curl -X POST https://x.example"},
                "Bash (capability 'mutate')",
            ),
            (
                "Bash",
                {"command": "python -c 'print(1)'"},
                "Bash (capability 'mutate')",
            ),
        ],
    )
    async def test_mutating_call_asks(
        self,
        asking_adapter: GroundedAgentAdapter,
        tool_name: str,
        tool_input: dict[str, Any],
        subject: str,
    ) -> None:
        asking_adapter.create_checkpoint(["*"], "Test")
        hook = asking_adapter._make_pretooluse_safety_hook()

        result = await hook(
            {"tool_name": tool_name, "tool_input": tool_input}, "c1", None
        )

        assert result["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
        assert _decision(result) == "ask"
        assert _reason(result).startswith(F502 + subject + " requires approval")
        # The call holds the checkpoint while the host decides.
        assert not asking_adapter.checkpoint_tracker.validate_and_reserve("other")[0]
        assert asking_adapter.checkpoint_tracker.validate_and_reserve("c1")[0]

    @pytest.mark.usefixtures("bash_under_sandbox")
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("command", "capability"),
        [
            ("curl -X POST https://x.example", "send"),
            ("python -c 'print(1)'", "execute"),
        ],
    )
    async def test_a_classified_bash_call_is_refused_under_its_capability(
        self, asking_adapter: GroundedAgentAdapter, command: str, capability: str
    ) -> None:
        """In `bypassPermissions`, the one mode in which the adapter relaxes
        Bash, no person is asked: a call that requires approval is refused
        with F502, and the refusal names the capability the classifier gave
        the call, not Bash's worst case."""
        asking_adapter.create_checkpoint(["*"], "Test")
        hook = asking_adapter._make_pretooluse_safety_hook()

        result = await hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": command},
                "permission_mode": "bypassPermissions",
            },
            "c1",
            None,
        )

        assert _decision(result) == "deny"
        assert _reason(result).startswith(
            F502 + "permission mode 'bypassPermissions' does not put this call"
        )
        record = asking_adapter.call_records[-1]
        assert (record["decision"], record["capability"]) == ("refused", capability)
        assert record["diagnostic"]["location"]["capability"] == capability

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "content",
        [
            "x\ud83d",  # a lone surrogate
            2**60,  # an integer beyond ±2^53
            -(2**53) - 1,
            2**53 + 1,
            # canonical JSON writes these as integer literals beyond ±2^53
            1.8e16,
            -1.8e16,
            float(2**53 + 2),
        ],
    )
    async def test_arguments_that_are_not_i_json_are_f502(
        self, asking_adapter: GroundedAgentAdapter, content: Any
    ) -> None:
        """STANDARD 1.2.0 §5.18.7: no decision can bind to arguments with no
        canonical JSON, so the call is refused with F502, and it keeps
        nothing: the checkpoint stays valid for the next call."""
        checkpoint = asking_adapter.create_checkpoint(["*"], "Test")
        hook = asking_adapter._make_pretooluse_safety_hook()

        result = await hook(
            {
                "tool_name": "Write",
                "tool_input": {"file_path": "a.txt", "content": content},
                "permission_mode": "default",
            },
            "c1",
            None,
        )

        assert _decision(result) == "deny"
        assert _reason(result).startswith(
            F502 + "the arguments of Write are not I-JSON"
        )
        assert asking_adapter.diagnostics[-1].code is ErrorCode.APPROVAL_REQUIRED
        assert asking_adapter.checkpoint_tracker.validate_and_reserve("c2") == (
            True,
            checkpoint,
        )

    @pytest.mark.asyncio
    async def test_the_limit_itself_is_i_json(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        asking_adapter.create_checkpoint(["*"], "Test")
        hook = asking_adapter._make_pretooluse_safety_hook()
        result = await hook(
            {
                "tool_name": "Write",
                "tool_input": {"file_path": "a.txt", "content": 2**53},
                "permission_mode": "default",
            },
            "c1",
            None,
        )
        assert _decision(result) == "ask"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("content", [float(2**53), 1e21, 1.5e300, 0.5])
    async def test_floats_canonical_json_writes_exactly_are_i_json(
        self, asking_adapter: GroundedAgentAdapter, content: float
    ) -> None:
        """2^53 itself, 1e21 and above (written in exponent form) and any
        number with a fraction have an exact I-JSON form."""
        asking_adapter.create_checkpoint(["*"], "Test")
        hook = asking_adapter._make_pretooluse_safety_hook()
        result = await hook(
            {
                "tool_name": "Write",
                "tool_input": {"file_path": "a.txt", "content": content},
                "permission_mode": "default",
            },
            "c1",
            None,
        )
        assert _decision(result) == "ask"

    @pytest.mark.usefixtures("bash_under_sandbox")
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("tool_name", "tool_input"),
        [
            ("Read", {"file_path": "a.txt"}),
            ("Grep", {"pattern": "x"}),
            ("Glob", {"pattern": "*.py"}),
            ("Bash", {"command": "ls -la"}),
            ("Bash", {"command": "git status && git log"}),
            ("TodoWrite", {"todos": []}),
            ("AskUserQuestion", {"questions": []}),
        ],
    )
    async def test_call_that_requires_no_approval_does_not_ask(
        self,
        asking_adapter: GroundedAgentAdapter,
        tool_name: str,
        tool_input: dict[str, Any],
    ) -> None:
        hook = asking_adapter._make_pretooluse_safety_hook()

        # bypassPermissions: the one mode in which the adapter relaxes Bash.
        result = await hook(
            {
                "tool_name": tool_name,
                "tool_input": tool_input,
                "permission_mode": "bypassPermissions",
            },
            "c1",
            None,
        )

        assert result == {}

    @pytest.mark.asyncio
    async def test_execute_tool_asks_without_needing_a_checkpoint(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """``execute`` requires approval and no checkpoint in the ontology."""
        asking_adapter.mapper.register_mcp_tool("mcp__ci__run", capability_id="execute")
        hook = asking_adapter._make_pretooluse_safety_hook()

        result = await hook({"tool_name": "mcp__ci__run", "tool_input": {}}, "e1", None)

        assert _decision(result) == "ask"
        assert _reason(result).startswith(F502 + "mcp__ci__run (capability 'execute')")

    @pytest.mark.asyncio
    async def test_declared_approval_on_a_read_asks(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        asking_adapter.mapper.register_mcp_tool(
            "mcp__hr__lookup", capability_id="retrieve", requires_approval=True
        )
        hook = asking_adapter._make_pretooluse_safety_hook()

        result = await hook(
            {"tool_name": "mcp__hr__lookup", "tool_input": {}}, "r1", None
        )

        assert _decision(result) == "ask"

    @pytest.mark.asyncio
    async def test_non_strict_mode_still_asks(
        self, ontology_path: str, tmp_path: Path
    ) -> None:
        """strict_mode governs the checkpoint rule only."""
        lenient = GroundedAgentAdapter(
            _config(
                ontology_path,
                tmp_path,
                strict_mode=False,
                acknowledge_unenforced_checks=True,
            )
        )
        hook = lenient._make_pretooluse_safety_hook()

        result = await hook({"tool_name": "Write", "tool_input": {}}, "w1", None)

        assert _decision(result) == "ask"
        assert _reason(result).startswith(F502)

    @pytest.mark.asyncio
    async def test_unclassifiable_call_asks_once_it_has_a_checkpoint(
        self, asking_adapter: GroundedAgentAdapter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(*args: object) -> None:
            raise RuntimeError("mapper exploded at /secret/path")

        monkeypatch.setattr(asking_adapter.mapper, "map_tool", fail)
        hook = asking_adapter._make_pretooluse_safety_hook()
        call = {"tool_name": "Read", "tool_input": {}}

        denied = await hook(call, "r1", None)
        assert _decision(denied) == "deny"
        assert _reason(denied).startswith(F501)

        asking_adapter.create_checkpoint(["*"], "Test")
        asked = await hook(call, "r2", None)
        assert _decision(asked) == "ask"
        assert "/secret/path" not in _reason(asked) + _reason(denied)

    @pytest.mark.asyncio
    async def test_error_let_through_in_non_strict_mode_still_asks(
        self, ontology_path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lenient = GroundedAgentAdapter(
            _config(
                ontology_path,
                tmp_path,
                strict_mode=False,
                acknowledge_unenforced_checks=True,
            )
        )
        lenient.create_checkpoint(["*"], "Test")

        def fail(*args: object, **kwargs: object) -> None:
            raise RuntimeError("tracker broken")

        monkeypatch.setattr(lenient.checkpoint_tracker, "validate_and_reserve", fail)
        hook = lenient._make_pretooluse_safety_hook()

        result = await hook({"tool_name": "Write", "tool_input": {}}, "w1", None)

        assert _decision(result) == "ask"


class TestApprovalOff:
    """``approval="off"`` restores the behaviour before the approval rule."""

    @pytest.mark.asyncio
    async def test_mutating_call_passes_the_hook_with_a_checkpoint(
        self, ontology_path: str, tmp_path: Path
    ) -> None:
        adapter = GroundedAgentAdapter(_config(ontology_path, tmp_path, approval="off"))
        hook = adapter._make_pretooluse_safety_hook()
        call = {"tool_name": "Write", "tool_input": {}}

        denied = await hook(call, "w1", None)
        assert _decision(denied) == "deny"
        assert _reason(denied).startswith(F501)

        adapter.create_checkpoint(["*"], "Test")
        assert await hook(call, "w2", None) == {}

    @pytest.mark.asyncio
    async def test_callback_allows_with_a_checkpoint_and_no_host(
        self, ontology_path: str, tmp_path: Path
    ) -> None:
        adapter = GroundedAgentAdapter(_config(ontology_path, tmp_path, approval="off"))
        callback = adapter._make_permission_callback()

        assert _denied(await callback("Write", {}, _ctx("w1")))
        adapter.create_checkpoint(["*"], "Test")
        await pre_tool_use(adapter, "Write", {}, "w2")
        assert _allowed(await callback("Write", {}, _ctx("w2")))

    @pytest.mark.asyncio
    async def test_execute_tool_is_not_asked_about(
        self, ontology_path: str, tmp_path: Path
    ) -> None:
        adapter = GroundedAgentAdapter(_config(ontology_path, tmp_path, approval="off"))
        adapter.mapper.register_mcp_tool("mcp__ci__run", capability_id="execute")
        hook = adapter._make_pretooluse_safety_hook()
        callback = adapter._make_permission_callback()

        assert (
            await hook({"tool_name": "mcp__ci__run", "tool_input": {}}, "e1", None)
            == {}
        )
        assert _allowed(await callback("mcp__ci__run", {}, _ctx("e1")))


# =============================================================================
# Adapter: the permission callback
# =============================================================================


class TestPermissionCallbackApproval:
    """The host's callback decides; with none, approval cannot be given."""

    @pytest.mark.asyncio
    async def test_no_host_callback_denies_with_f502(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        asking_adapter.create_checkpoint(["*"], "Test")
        hook = asking_adapter._make_pretooluse_safety_hook()
        callback = asking_adapter._make_permission_callback()

        assert (
            _decision(await hook({"tool_name": "Write", "tool_input": {}}, "w1", None))
            == "ask"
        )
        result = await callback("Write", {}, _ctx("w1"))

        assert _denied(result)
        assert result.message.startswith(
            F502 + "Write (capability 'mutate') requires approval"
        )
        # The call will not run: its reservation is given back.
        assert asking_adapter.has_valid_checkpoint()
        assert asking_adapter.checkpoint_tracker.validate_and_reserve("w2")[0]

    @pytest.mark.usefixtures("bash_under_sandbox")
    @pytest.mark.asyncio
    async def test_no_host_callback_allows_what_needs_no_approval(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        callback = asking_adapter._make_permission_callback()
        await pre_tool_use(asking_adapter, "Read", {"file_path": "a"}, "r1")
        await pre_tool_use(
            asking_adapter,
            "Bash",
            {"command": "ls"},
            "b1",
            permission_mode="bypassPermissions",
        )

        assert _allowed(await callback("Read", {"file_path": "a"}, _ctx("r1")))
        assert _allowed(await callback("Bash", {"command": "ls"}, _ctx("b1")))

    @pytest.mark.asyncio
    async def test_host_approval_lets_the_call_run(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        host = _Host(allow=True)
        asking_adapter.create_checkpoint(["*"], "Test")
        callback = asking_adapter._make_permission_callback(host)
        context = _ctx("w1", decision_reason=F502 + "...")
        await pre_tool_use(asking_adapter, "Write", {"file_path": "a.txt"}, "w1")

        result = await callback("Write", {"file_path": "a.txt"}, context)

        assert _allowed(result)
        assert host.calls == [("Write", {"file_path": "a.txt"}, context)]
        # Used up when the call was allowed (STANDARD 1.2.0 §5.18.6).
        assert not asking_adapter.checkpoint_tracker.validate_and_reserve("w2")[0]
        record = asking_adapter.call_records[-1]
        assert record["decision"] == "allowed"
        assert record["approvers"] == ["in_session"]
        assert record["digest"] == _core.approval_digest(
            [
                {
                    "action": "Write",
                    "capability": "mutate",
                    "args": {"file_path": "a.txt"},
                }
            ]
        )

    @pytest.mark.asyncio
    async def test_host_rejection_is_f502_and_releases_the_reservation(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """A host's denial of a call that requires approval is the layer's
        F502 refusal (STANDARD 1.2.0 §5.18.8), with the host's message."""
        host = _Host(allow=False)
        asking_adapter.create_checkpoint(["*"], "Test")
        callback = asking_adapter._make_permission_callback(host)
        await pre_tool_use(asking_adapter, "Write", {}, "w1")

        result = await callback("Write", {}, _ctx("w1"))

        assert _denied(result)
        assert result.message == (
            "F502 APPROVAL_REQUIRED: Write was not approved: the reviewer said no"
        )
        assert asking_adapter.checkpoint_tracker.validate_and_reserve("w2")[0]

    @pytest.mark.asyncio
    async def test_host_is_not_asked_about_a_call_without_a_checkpoint(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """The checkpoint the hook held for the call stopped being valid
        while the call waited (here a boundary): the person is not asked."""
        host = _Host(allow=True)
        callback = asking_adapter._make_permission_callback(host)
        asking_adapter.create_checkpoint(["*"], "Test")
        await pre_tool_use(asking_adapter, "Write", {}, "w1")
        asking_adapter.checkpoint_tracker.end_validity("turn ended")

        result = await callback("Write", {}, _ctx("w1"))

        assert _denied(result)
        assert result.message.startswith(F501)
        assert host.calls == []

    @pytest.mark.asyncio
    async def test_host_decides_calls_that_need_no_approval_too(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """Claude Code asks the callback about a call its own rules do not
        settle; the adapter does not answer in the host's place."""
        host = _Host(allow=False)
        callback = asking_adapter._make_permission_callback(host)
        await pre_tool_use(asking_adapter, "Read", {"file_path": "/etc/passwd"}, "r1")

        result = await callback("Read", {"file_path": "/etc/passwd"}, _ctx("r1"))

        assert _denied(result)
        assert [call[0] for call in host.calls] == ["Read"]

    @pytest.mark.asyncio
    async def test_host_callback_that_raises_denies(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        async def broken(*args: object) -> Any:
            raise RuntimeError("approval service down")

        asking_adapter.create_checkpoint(["*"], "Test")
        callback = asking_adapter._make_permission_callback(broken)
        await pre_tool_use(asking_adapter, "Write", {}, "w1")

        result = await callback("Write", {}, _ctx("w1"))

        assert _denied(result)
        assert "internal error" in result.message
        assert asking_adapter.checkpoint_tracker.validate_and_reserve("w2")[0]

    @pytest.mark.asyncio
    async def test_host_result_that_is_not_an_allow_releases_the_reservation(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        async def odd(*args: object) -> Any:
            return {"behavior": "allow"}  # not a permission result object

        asking_adapter.create_checkpoint(["*"], "Test")
        callback = asking_adapter._make_permission_callback(odd)
        await pre_tool_use(asking_adapter, "Write", {}, "w1")

        result = await callback("Write", {}, _ctx("w1"))

        # Not an allow, so, for a call that requires approval, the layer's
        # F502 refusal.
        assert _denied(result)
        assert result.message.startswith(F502 + "Write was not approved")
        assert asking_adapter.checkpoint_tracker.validate_and_reserve("w2")[0]

    @pytest.mark.asyncio
    async def test_synchronous_host_callback(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        def host(tool_name: str, tool_input: dict[str, Any], context: Any) -> Any:
            return PermissionResultAllow(updated_input=tool_input)

        asking_adapter.create_checkpoint(["*"], "Test")
        callback = asking_adapter._make_permission_callback(host)
        await pre_tool_use(asking_adapter, "Write", {}, "w1")

        assert _allowed(await callback("Write", {}, _ctx("w1")))

    @pytest.mark.asyncio
    async def test_approval_off_still_calls_the_host(
        self, strict_adapter: GroundedAgentAdapter
    ) -> None:
        host = _Host(allow=False)
        strict_adapter.create_checkpoint(["*"], "Test")
        callback = strict_adapter._make_permission_callback(host)
        await pre_tool_use(strict_adapter, "Write", {}, "w1")

        assert _denied(await callback("Write", {}, _ctx("w1")))
        assert len(host.calls) == 1


# =============================================================================
# wrap_options wiring
# =============================================================================


def _pre(wrapped: Any) -> Any:
    return wrapped.hooks["PreToolUse"][-1].hooks[0]


def _entry_fns(entry: Any) -> list[Any]:
    return list(entry["hooks"] if isinstance(entry, dict) else entry.hooks)


class _LateHost(_Host):
    """A host whose person answers ``delay`` after being asked."""

    def __init__(self, clock: Any, **delay: float) -> None:
        super().__init__(allow=True)
        self.clock = clock
        self.delay = delay

    async def __call__(
        self, tool_name: str, tool_input: dict[str, Any], context: Any
    ) -> Any:
        self.clock.advance(**self.delay)
        return await super().__call__(tool_name, tool_input, context)


class TestDecisionExpiry:
    """A binding's approval.expires: a decision that arrives later than
    that after the request decides nothing (STANDARD 1.2.0 §5.18.7, §5.14).
    Before, the adapter parsed it and never applied it: a decision ten
    minutes after a 30-second expiry let the call run."""

    @staticmethod
    def _adapter(
        ontology_path: str, tmp_path: Path, clock: Any, capability: str, expires: str
    ) -> GroundedAgentAdapter:
        adapter = GroundedAgentAdapter(_config(ontology_path, tmp_path), clock=clock)
        adapter.mapper.register_mcp_tool(
            "mcp__pay__transfer", capability, approval={"expires": expires}
        )
        return adapter

    @pytest.mark.parametrize("capability", ["execute", "mutate"])
    @pytest.mark.asyncio
    async def test_a_late_decision_is_refused(
        self, ontology_path: str, tmp_path: Path, fake_clock: Any, capability: str
    ) -> None:
        adapter = self._adapter(
            ontology_path, tmp_path, fake_clock, capability, "PT30S"
        )
        host = _LateHost(fake_clock, minutes=10)
        wrapped = adapter.wrap_options(ClaudeAgentOptions(can_use_tool=host))
        adapter.create_checkpoint(["*"], "before")
        call = {
            "tool_name": "mcp__pay__transfer",
            "tool_input": {"amount": 5},
            "session_id": "s1",
            "permission_mode": "default",
        }
        asked = await _pre(wrapped)(call, "t1", None)
        assert _decision(asked) == "ask"
        result = await wrapped.can_use_tool(
            "mcp__pay__transfer", call["tool_input"], _ctx("t1")
        )
        assert _denied(result)
        assert result.message.startswith(F502)
        assert "approval.expires" in result.message
        assert adapter.call_records[-1]["decision"] == "refused"
        # The call never ran: its checkpoint is still valid for another.
        assert adapter.checkpoint_tracker.held_by("t1") is None
        if capability == "mutate":
            assert adapter.has_valid_checkpoint()

    @pytest.mark.asyncio
    async def test_a_decision_within_the_expiry_lets_the_call_run(
        self, ontology_path: str, tmp_path: Path, fake_clock: Any
    ) -> None:
        adapter = self._adapter(ontology_path, tmp_path, fake_clock, "execute", "PT30S")
        wrapped = adapter.wrap_options(
            ClaudeAgentOptions(can_use_tool=_LateHost(fake_clock, seconds=29))
        )
        call = {"tool_name": "mcp__pay__transfer", "tool_input": {}, "session_id": "s"}
        assert _decision(await _pre(wrapped)(call, "t1", None)) == "ask"
        result = await wrapped.can_use_tool("mcp__pay__transfer", {}, _ctx("t1"))
        assert _allowed(result)

    @pytest.mark.asyncio
    async def test_the_request_is_the_layers_ask(
        self, ontology_path: str, tmp_path: Path, fake_clock: Any
    ) -> None:
        """The expiry runs from the PreToolUse hook's ask, not from when the
        host's callback is reached; a call asked about later counts from its
        own ask, and a callback reached with no ask at all decides nothing
        (R407: the layer cannot tell what was checked)."""
        adapter = self._adapter(ontology_path, tmp_path, fake_clock, "execute", "PT30S")
        wrapped = adapter.wrap_options(
            ClaudeAgentOptions(can_use_tool=_LateHost(fake_clock, seconds=1))
        )
        call = {"tool_name": "mcp__pay__transfer", "tool_input": {}, "session_id": "s"}
        assert _decision(await _pre(wrapped)(call, "t1", None)) == "ask"
        fake_clock.advance(seconds=40)
        late = await wrapped.can_use_tool("mcp__pay__transfer", {}, _ctx("t1"))
        assert _denied(late) and late.message.startswith(F502)
        assert _decision(await _pre(wrapped)(call, "t2", None)) == "ask"
        fresh = await wrapped.can_use_tool("mcp__pay__transfer", {}, _ctx("t2"))
        assert _allowed(fresh)
        unasked = await wrapped.can_use_tool("mcp__pay__transfer", {}, _ctx("t3"))
        assert _denied(unasked)
        assert unasked.message.startswith("R407 SAFETY_CHECK_FAILED:")


class TestWrapOptionsApproval:
    @pytest.mark.asyncio
    async def test_host_can_use_tool_is_chained_not_replaced(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        host = _Host(allow=True)
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions(can_use_tool=host))
        asking_adapter.create_checkpoint(["*"], "Test")

        assert wrapped.can_use_tool is not host
        call = {"tool_name": "Write", "tool_input": {"file_path": "a"}}
        assert _decision(await _pre(wrapped)(call, "w1", None)) == "ask"
        result = await wrapped.can_use_tool("Write", {"file_path": "a"}, _ctx("w1"))

        assert _allowed(result)
        assert len(host.calls) == 1

    @pytest.mark.asyncio
    async def test_wrapping_twice_asks_the_host_once(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        host = _Host(allow=True)
        once = asking_adapter.wrap_options(ClaudeAgentOptions(can_use_tool=host))
        twice = asking_adapter.wrap_options(once)
        asking_adapter.create_checkpoint(["*"], "Test")
        call = {"tool_name": "Write", "tool_input": {}}
        assert _decision(await _pre(twice)(call, "w1", None)) == "ask"

        assert _allowed(await twice.can_use_tool("Write", {}, _ctx("w1")))
        assert len(host.calls) == 1

    @pytest.mark.asyncio
    async def test_without_a_host_callback_approval_is_refused(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        wrapped = asking_adapter.wrap_options(
            ClaudeAgentOptions(allowed_tools=["Write"])
        )
        asking_adapter.create_checkpoint(["*"], "Test")
        call = {"tool_name": "Write", "tool_input": {"file_path": "a"}}

        asked = await _pre(wrapped)(call, "w1", None)
        result = await wrapped.can_use_tool("Write", call["tool_input"], _ctx("w1"))

        assert _decision(asked) == "ask"
        assert _denied(result)
        assert result.message.startswith(F502)

    @pytest.mark.parametrize("rewrap", [False, True])
    def test_a_permission_prompt_tool_is_refused(
        self, asking_adapter: GroundedAgentAdapter, rewrap: bool
    ) -> None:
        """Options that name a permission prompt tool are refused (the
        maintainer's decision of 4 December 2026, security round 10 #1):
        the SDK installs no can_use_tool beside one, and this layer then
        sees neither the prompt tool's answer (its updatedInput) nor the
        call before it runs. Before, the options were wrapped and a call
        the prompt tool allowed with other arguments ran unchecked. A host
        decides through can_use_tool; options this adapter wrapped are
        refused too once a prompt tool is set on them."""
        from dataclasses import replace

        base = ClaudeAgentOptions(permission_prompt_tool_name="mcp__approvals__prompt")
        if rewrap:
            base = replace(
                asking_adapter.wrap_options(ClaudeAgentOptions()),
                can_use_tool=None,
                permission_prompt_tool_name="mcp__approvals__prompt",
            )
        with pytest.raises(ValueError, match="can_use_tool"):
            asking_adapter.wrap_options(base)

    def test_options_without_a_prompt_tool_get_the_callback(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """The control: options with no prompt tool are wrapped, with the
        adapter's permission callback."""
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        assert wrapped.can_use_tool is not None
        assert wrapped.permission_prompt_tool_name is None

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("permission-prompt-tool", "mcp__ops__approve"),
            ("--permission-prompt-tool", "mcp__ops__approve"),
            ("permission-prompt-tool=mcp__ops__approve", None),
            ("Permission-Prompt-Tool", "mcp__ops__approve"),
        ],
    )
    def test_a_prompt_tool_in_extra_args_is_refused(
        self, asking_adapter: GroundedAgentAdapter, key: str, value: str | None
    ) -> None:
        """A prompt tool passed through extra_args is refused as the
        field is (security round 11 #1): the SDK passes extra_args after
        its own ``--permission-prompt-tool stdio``, and the CLI reads the
        last one, so the prompt tool would decide every asked call and the
        permission callback would never run. Before, these options were
        wrapped with only a Bash boundary fault."""
        with pytest.raises(ValueError, match="can_use_tool"):
            asking_adapter.wrap_options(ClaudeAgentOptions(extra_args={key: value}))

    def test_harmless_extra_args_are_wrapped(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """The control: extra_args that name no prompt tool are wrapped,
        with the adapter's permission callback."""
        wrapped = asking_adapter.wrap_options(
            ClaudeAgentOptions(extra_args={"debug-to-stderr": None})
        )
        assert wrapped.can_use_tool is not None

    @pytest.mark.parametrize("route", ["extra_args", "field"])
    @pytest.mark.asyncio
    async def test_a_prompt_tool_set_after_the_wrap_refuses_every_call(
        self, asking_adapter: GroundedAgentAdapter, route: str
    ) -> None:
        """Options changed after the wrap to name a prompt tool: the
        PreToolUse hook refuses every call (R407) while they do, rather
        than ask a decision this layer would not see (security round 11
        #1). Before, the hook asked, and the prompt tool decided."""
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        call = {"tool_name": "Read", "tool_input": {"file_path": "a"}}
        assert _decision(await _pre(wrapped)(call, "w1", None)) is None

        if route == "extra_args":
            wrapped.extra_args["permission-prompt-tool"] = "mcp__ops__approve"
        else:
            wrapped.permission_prompt_tool_name = "mcp__ops__approve"
        result = await _pre(wrapped)(call, "w2", None)

        assert _decision(result) == "deny"
        assert _reason(result).startswith("R407")

    @pytest.mark.parametrize("how", ["replace", "copy", "deepcopy"])
    @pytest.mark.asyncio
    async def test_a_copy_of_the_wrapped_options_naming_a_prompt_tool_refuses_every_call(
        self, asking_adapter: GroundedAgentAdapter, how: str
    ) -> None:
        """Security round 12 #3: a copy the host makes of the wrapped
        options carries the same hooks and callback; naming a prompt tool,
        the prompt tool would decide its calls. Before, only the object
        wrap_options returned was read, and the copy's calls were asked."""
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        extra = {**wrapped.extra_args, "permission-prompt-tool": "mcp__ops__approve"}
        if how == "replace":
            held = dataclasses.replace(wrapped, extra_args=extra)
        else:
            if how == "deepcopy":
                wrapped.debug_stderr = None  # deepcopy cannot copy a stream
                held = copy.deepcopy(wrapped)
            else:
                held = copy.copy(wrapped)
            held.extra_args = extra
        call = {"tool_name": "Read", "tool_input": {"file_path": "a"}}
        result = await _pre(held)(call, "w1", None)
        assert _decision(result) == "deny"
        assert _reason(result).startswith("R407")
        del held

    @pytest.mark.parametrize("how", ["in_place", "replace"])
    @pytest.mark.asyncio
    async def test_a_callback_replaced_after_the_wrap_refuses_every_call(
        self, asking_adapter: GroundedAgentAdapter, how: str
    ) -> None:
        """Review of #255: a can_use_tool set on the wrapped options, or on
        a copy, after the wrap replaces this layer's callback, so the checks
        it runs at the allow never run, as with a prompt tool. The
        PreToolUse hook refuses every call (R407) while one does."""

        async def other(*_: Any) -> Any:
            return None

        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        if how == "in_place":
            wrapped.can_use_tool = other
            held = wrapped
        else:
            held = dataclasses.replace(wrapped, can_use_tool=other)
        call = {"tool_name": "Read", "tool_input": {"file_path": "a"}}
        result = await _pre(held)(call, "w1", None)
        assert _decision(result) == "deny"
        assert _reason(result).startswith("R407")
        del held

    @pytest.mark.asyncio
    async def test_a_copy_wrapped_again_while_it_is_held_refuses_no_call(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """Review of #255: wrapped options can be wrapped again with another
        host callback through a copy (``changed =
        replace(wrapped, can_use_tool=...)``, then ``wrap_options(changed)``).
        While the caller still held that copy, every call of the adapter was
        refused (R407), those of the first options included. A copy passed
        to wrap_options again is the input of the options in use, not a
        route past the layer."""

        async def first(*_: Any) -> Any:
            return None

        async def second(*_: Any) -> Any:
            return None

        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions(can_use_tool=first))
        changed = dataclasses.replace(wrapped, can_use_tool=second)
        again = asking_adapter.wrap_options(changed)
        unrelated = asking_adapter.wrap_options(ClaudeAgentOptions())
        call = {"tool_name": "Read", "tool_input": {"file_path": "a"}}
        for options in (again, wrapped, unrelated):
            result = await _pre(options)(call, "w1", None)
            assert _decision(result) != "deny", _reason(result)
        assert changed is not None

    @pytest.mark.parametrize("how", ["changed_after", "used_itself"])
    @pytest.mark.asyncio
    async def test_a_copy_wrapped_again_is_refused_once_it_routes_past_the_layer(
        self, asking_adapter: GroundedAgentAdapter, how: str
    ) -> None:
        """The copy passed to wrap_options again, then given another
        callback, or used itself to start a session (the SDK's own copy for
        its callback, with ``permission_prompt_tool_name="stdio"``), routes
        past this layer's callback: every call is refused (R407)."""

        async def first(*_: Any) -> Any:
            return None

        async def second(*_: Any) -> Any:
            return None

        async def third(*_: Any) -> Any:
            return None

        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions(can_use_tool=first))
        changed = dataclasses.replace(wrapped, can_use_tool=second)
        asking_adapter.wrap_options(changed)
        if how == "changed_after":
            changed.can_use_tool = third
            held = changed
        else:
            held = dataclasses.replace(changed, permission_prompt_tool_name="stdio")
        call = {"tool_name": "Read", "tool_input": {"file_path": "a"}}
        result = await _pre(wrapped)(call, "w1", None)
        assert _decision(result) == "deny"
        assert _reason(result).startswith("R407")
        assert "wrap_options" in _reason(result)
        del held

    @pytest.mark.asyncio
    async def test_stdio_beside_another_callback_refuses_every_call(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """Review of #255: ``permission_prompt_tool_name="stdio"`` is the
        SDK's route to this layer's callback only; beside another one it
        routes past this layer."""

        async def other(*_: Any) -> Any:
            return None

        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        held = dataclasses.replace(
            wrapped, can_use_tool=other, permission_prompt_tool_name="stdio"
        )
        call = {"tool_name": "Read", "tool_input": {"file_path": "a"}}
        result = await _pre(held)(call, "w1", None)
        assert _decision(result) == "deny"
        assert _reason(result).startswith("R407")
        del held

    @pytest.mark.asyncio
    async def test_the_sdks_own_copy_for_the_callback_still_asks(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """The control: the SDK copies the options with
        ``permission_prompt_tool_name="stdio"`` to route asks to the
        permission callback (claude_agent_sdk.types); that copy names no
        prompt tool."""
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        try:
            from claude_agent_sdk.types import _configure_can_use_tool
        except ImportError:  # an SDK before the helper: the same copy
            held = dataclasses.replace(wrapped, permission_prompt_tool_name="stdio")
        else:
            held = _configure_can_use_tool(wrapped)
        assert held is not wrapped
        assert held.permission_prompt_tool_name == "stdio"
        call = {"tool_name": "Read", "tool_input": {"file_path": "a"}}
        assert _decision(await _pre(held)(call, "w1", None)) is None
        del held

    @pytest.mark.parametrize(
        ("ran", "rebind", "changed"),
        [
            ({"q": "other"}, None, ["arguments"]),
            ({"q": "a"}, "execute", ["binding"]),
            ({"q": "other"}, "execute", ["arguments", "binding"]),
        ],
    )
    @pytest.mark.asyncio
    async def test_a_call_that_ran_otherwise_is_recorded_as_it_ran(
        self,
        asking_adapter: GroundedAgentAdapter,
        ran: dict[str, Any],
        rebind: str | None,
        changed: list[str],
    ) -> None:
        """A call Claude Code's own rules allow runs with another hook's
        updatedInput in place of the input this layer checked (a host gap),
        and a binding may be registered again before the call reports back.
        The call's record names the digest of what ran and what changed, so
        no record names one call for another (STANDARD 1.2.0 §5.18.7)."""
        asking_adapter.mapper.register_mcp_tool("mcp__srv__get", "retrieve")
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        call = {
            "tool_name": "mcp__srv__get",
            "tool_input": {"q": "a"},
            "session_id": "s1",
            "permission_mode": "default",
        }
        assert _decision(await _pre(wrapped)(call, "r1", None)) is None
        if rebind:
            asking_adapter.mapper.register_mcp_tool("mcp__srv__get", rebind)
        await self._post(wrapped, {**call, "tool_input": ran}, "r1")
        record = [r for r in asking_adapter.call_records if r.get("call") == "r1"][-1]
        assert record["ran_otherwise"] == changed
        assert record["capability"] == (rebind or "retrieve")
        assert len(record["digest"]) == 64

    @pytest.mark.asyncio
    async def test_a_call_that_ran_as_checked_names_no_change(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """The control: a call that ran with the arguments and binding its
        hook checked names no change."""
        asking_adapter.mapper.register_mcp_tool("mcp__srv__get", "retrieve")
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        call = {
            "tool_name": "mcp__srv__get",
            "tool_input": {"q": "a"},
            "session_id": "s1",
        }
        await _pre(wrapped)(call, "r1", None)
        await self._post(wrapped, call, "r1")
        record = asking_adapter.call_records[-1]
        assert "ran_otherwise" not in record and "digest" not in record

    @pytest.mark.parametrize(
        ("ran", "rebind", "changed"),
        [
            ({"job": "drop-database"}, None, ["arguments"]),
            ({"job": "report"}, "mutate", ["binding"]),
            ({"job": "drop-database"}, "mutate", ["arguments", "binding"]),
        ],
    )
    @staticmethod
    async def _post(wrapped: Any, call: dict[str, Any], call_id: str) -> None:
        for entry in wrapped.hooks["PostToolUse"]:
            for hook in entry.hooks:
                await hook({**call, "tool_response": {}}, call_id, None)

    @pytest.mark.parametrize(
        ("tool", "tool_input"),
        [
            ("Bash", {"command": "ls -la"}),
            ("Write", {"file_path": "a.txt", "content": "x"}),
        ],
    )
    @pytest.mark.asyncio
    async def test_a_built_in_call_that_ran_as_checked_names_no_change(
        self,
        asking_adapter: GroundedAgentAdapter,
        caplog: pytest.LogCaptureFixture,
        tool: str,
        tool_input: dict[str, Any],
    ) -> None:
        """Controls: Bash and a built-in tool, classified again after the
        call, name no change and log no warning when they ran as checked."""
        asking_adapter.create_checkpoint(["*"], "before")
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions())
        call = {
            "tool_name": tool,
            "tool_input": tool_input,
            "session_id": "s1",
            "permission_mode": "default",
        }
        await _pre(wrapped)(call, "b1", None)
        caplog.set_level(logging.WARNING, logger="grounded_agency")
        await self._post(wrapped, call, "b1")
        records = [r for r in asking_adapter.call_records if r.get("call") == "b1"]
        assert records and all("ran_otherwise" not in r for r in records)
        assert not any("other than those" in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_arguments_the_callback_checked_are_no_change(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """Control: a host's callback allows a call with other arguments,
        which the adapter's callback classifies again and allows; the call
        that runs with them ran as checked."""
        asking_adapter.mapper.register_mcp_tool("mcp__srv__get", "retrieve")

        async def host(tool_name: str, tool_input: dict[str, Any], context: Any) -> Any:
            return PermissionResultAllow(updated_input={"q": "b"})

        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions(can_use_tool=host))
        call = {
            "tool_name": "mcp__srv__get",
            "tool_input": {"q": "a"},
            "session_id": "s1",
            "permission_mode": "default",
        }
        await _pre(wrapped)(call, "g1", None)
        allowed = await wrapped.can_use_tool("mcp__srv__get", {"q": "a"}, _ctx("g1"))
        assert _allowed(allowed)
        await self._post(wrapped, {**call, "tool_input": {"q": "b"}}, "g1")
        records = [r for r in asking_adapter.call_records if r.get("call") == "g1"]
        assert records and all("ran_otherwise" not in r for r in records)

    @staticmethod
    def _safety_hooks(wrapped: Any, adapter: GroundedAgentAdapter) -> list[Any]:
        return [
            fn
            for entry in wrapped.hooks["PreToolUse"]
            for fn in entry.hooks
            if getattr(fn, "_grounded_adapter", None) is adapter
        ]

    @pytest.mark.asyncio
    async def test_a_rewrap_takes_the_new_permission_mode(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """A hook input without a permission mode is read in the mode of
        the options wrapped last."""
        from dataclasses import replace

        first = asking_adapter.wrap_options(
            ClaudeAgentOptions(can_use_tool=_Host(True))
        )
        wrapped = asking_adapter.wrap_options(
            replace(first, permission_mode="bypassPermissions")
        )
        asking_adapter.create_checkpoint(["*"], "Test")
        call = {"tool_name": "Write", "tool_input": {}, "session_id": "s1"}
        refused = await _pre(wrapped)(call, "w1", None)
        assert _decision(refused) == "deny"
        assert "bypassPermissions" in _reason(refused)

    def test_a_rewrap_keeps_what_shares_the_safety_hooks_entry(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        async def other(*_: Any) -> dict[str, Any]:
            return {}

        first = asking_adapter.wrap_options(ClaudeAgentOptions())
        (ours,) = self._safety_hooks(first, asking_adapter)
        shared = {"matcher": None, "hooks": [other, ours]}
        merged = ClaudeAgentOptions(hooks={**first.hooks, "PreToolUse": [shared]})
        wrapped = asking_adapter.wrap_options(merged)
        fns = [fn for e in wrapped.hooks["PreToolUse"] for fn in _entry_fns(e)]
        assert other in fns
        assert ours not in fns
        assert len([fn for fn in fns if fn is not other]) == 1
        assert wrapped.hooks["PostToolUse"] == first.hooks["PostToolUse"]

    @pytest.mark.asyncio
    async def test_asked_approved_run_and_consumed(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """One call through the wrapped options: the hook asks, the host
        approves, the tool runs, and the checkpoint is used up."""
        host = _Host(allow=True)
        wrapped = asking_adapter.wrap_options(ClaudeAgentOptions(can_use_tool=host))
        asking_adapter.create_checkpoint(["*"], "Test")
        call = {
            "tool_name": "Write",
            "tool_input": {"file_path": "a.txt", "content": "x"},
            "session_id": "s1",
        }

        asked = await _pre(wrapped)(call, "w1", None)
        context = _ctx("w1", decision_reason=_reason(asked))
        decision = await wrapped.can_use_tool("Write", call["tool_input"], context)
        for entry in wrapped.hooks["PostToolUse"]:
            for hook in entry.hooks:
                await hook({**call, "tool_response": {}}, "w1", None)

        assert _decision(asked) == "ask"
        assert _allowed(decision)
        assert host.calls[0][2].decision_reason.startswith(F502)
        assert not asking_adapter.has_valid_checkpoint()
        # The next mutation needs a new checkpoint before anyone is asked.
        again = await _pre(wrapped)(call, "w2", None)
        assert _decision(again) == "deny"
        assert _reason(again).startswith(F501)
        assert len(host.calls) == 1


# =============================================================================
# Evidence: tool input is kept only when asked for
# =============================================================================


# The command of _bash_call() as the layer keeps it: the bearer token
# redacted, the rest unchanged (STANDARD v1.2 §6.7).
_BASH_COMMAND_KEPT = (
    "curl -H 'Authorization: Bearer [REDACTED]' https://api.example.com"
)


def _bash_call() -> dict[str, Any]:
    return {
        "tool_name": "Bash",
        "tool_input": {
            "command": f"curl -H 'Authorization: Bearer {SECRET}' https://api.example.com"
        },
        "tool_response": {"exit_code": 0},
    }


class TestEvidenceToolInput:
    def test_from_tool_output_leaves_the_input_out(self) -> None:
        anchor = EvidenceAnchor.from_tool_output(
            "Bash", "b1", {"command": f"echo {SECRET}"}, tool_response="ok"
        )

        assert anchor.metadata == {"tool_name": "Bash", "has_response": True}

    def test_from_tool_output_keeps_the_input_when_asked(self) -> None:
        anchor = EvidenceAnchor.from_tool_output(
            "Read", "r1", {"file_path": "a.py"}, include_tool_input=True
        )

        assert anchor.metadata["tool_input"] == {"file_path": "a.py"}

    def test_from_command_without_the_command_text(self) -> None:
        anchor = EvidenceAnchor.from_command(None, exit_code=3, tool_use_id="b1")

        assert anchor.ref == "command:b1"
        assert anchor.metadata == {"exit_code": 3}

    @pytest.mark.asyncio
    async def test_collector_keeps_no_input_by_default(self) -> None:
        store = EvidenceStore()
        hook = create_evidence_collector(store)

        await hook(_bash_call(), "b1", None)

        assert store.get_recent() == ["tool:Bash:b1", "command:b1"]
        assert SECRET not in json.dumps(store.to_list())
        with pytest.warns(DeprecationWarning):
            (command,) = store.get_by_kind("command")
        assert command.metadata == {"exit_code": 0}

    @pytest.mark.asyncio
    async def test_collector_keeps_the_input_when_asked(self) -> None:
        store = EvidenceStore()
        hook = create_evidence_collector(store, include_tool_input=True)

        await hook(_bash_call(), "b1", None)

        # Kept, and redacted by the store (STANDARD v1.2 §6.7).
        with pytest.warns(DeprecationWarning):
            (tool_output,) = store.get_by_kind("tool_output")
        with pytest.warns(DeprecationWarning):
            (command,) = store.get_by_kind("command")
        for text in (
            tool_output.metadata["tool_input"]["command"],
            command.metadata["command"],
        ):
            assert text == _BASH_COMMAND_KEPT

    @pytest.mark.asyncio
    async def test_structured_credentials_in_the_input_are_redacted(self) -> None:
        """Headers as JSON members, a camelCase credential name and a
        credential used as a member name never reach the exported record
        (§6.7: a credential inside a header never goes into evidence)."""
        store = EvidenceStore()
        hook = create_evidence_collector(store, include_tool_input=True)
        token = "ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        call = {
            "tool_name": "mcp__http__get",
            "tool_input": {
                "url": "https://api.example.com/v1",
                "headers": {
                    "Authorization": "Basic dXNlcjpodW50ZXIyMjIy",
                    "Cookie": "sessionid=9f8e7d6c5b4a39281706",
                },
                "accessToken": "abcd1234efgh",
                "tokens_by_owner": {token: "ana"},
            },
            "tool_response": {"ok": True},
        }

        await hook(call, "h1", None)

        exported = json.dumps(store.to_list())
        for secret in (
            "dXNlcjpodW50ZXIyMjIy",
            "9f8e7d6c5b4a39281706",
            "abcd1234efgh",
            token,
        ):
            assert secret not in exported
        assert "https://api.example.com/v1" in exported

    @pytest.mark.asyncio
    async def test_header_pairs_in_the_input_are_redacted(self) -> None:
        """Headers given as name/value pairs (a HAR) or as [name, value]
        tuples, nested deeper than the metadata keeps as structure, never
        reach the exported record, nor does a secret registered with the
        store (§6.7; security round 1, batch 6: the deep value was cut to
        its first 100 characters of repr before the store redacted it)."""
        registered = "Zq8fK2mVx9LpR4tW"
        store = EvidenceStore(redactor=Redactor([registered]))
        hook = create_evidence_collector(store, include_tool_input=True)
        call = {
            "tool_name": "mcp__http__get",
            "tool_input": {
                "request": {
                    "headers": [
                        {
                            "name": "Authorization",
                            "value": "Basic dXNlcjpodW50ZXIyMDI2",
                        },
                        {"name": "Cookie", "value": "sid=8f3a9c2e7b1d4f60"},
                    ],
                    "pairs": [["X-Api-Key", "k3y9f8e7d6c5b4a3"]],
                    "note": [{"padding": "p" * 120, "key": registered}],
                },
            },
            "tool_response": {"ok": True},
        }

        await hook(call, "h2", None)

        exported = json.dumps(store.to_list())
        for secret in (
            "dXNlcjpodW50ZXIyMDI2",
            "8f3a9c2e7b1d4f60",
            "k3y9f8e7d6c5b4a3",
            registered,
            registered[:8],
        ):
            assert secret not in exported
        assert "[REDACTED]" in exported

    @pytest.mark.asyncio
    @pytest.mark.parametrize("keep", [False, True])
    async def test_config_member_reaches_the_wrapped_hooks(
        self, ontology_path: str, tmp_path: Path, keep: bool
    ) -> None:
        adapter = GroundedAgentAdapter(
            _config(ontology_path, tmp_path, evidence_include_tool_input=keep)
        )
        wrapped = adapter.wrap_options(ClaudeAgentOptions())

        for entry in wrapped.hooks["PostToolUse"]:
            for hook in entry.hooks:
                await hook(_bash_call(), "b1", None)

        kept = json.dumps(adapter.evidence_store.to_list())
        assert (_BASH_COMMAND_KEPT in kept) is keep
        # Kept only redacted (STANDARD v1.2 §6.7).
        assert SECRET not in kept

    @pytest.mark.asyncio
    async def test_unclassified_tool_is_evidence_of_no_capability(
        self, mapper: ToolCapabilityMapper
    ) -> None:
        store = EvidenceStore()
        hook = create_evidence_collector(store, mapper)

        await hook({"tool_name": "mcp__unknown__tool", "tool_input": {}}, "u1", None)
        await hook({"tool_name": "Write", "tool_input": {}}, "w1", None)

        assert [a.ref for a in store.get_for_capability("mutate")] == ["tool:Write:w1"]
        assert len(store) == 2


# =============================================================================
# MCP server factory
# =============================================================================


class TestMcpFactoryDeclarations:
    @staticmethod
    def _tool(name: str, metadata: dict[str, Any] | None) -> Any:
        from claude_agent_sdk import tool

        @tool(name, "A test tool", {"text": str})
        async def handler(args: dict[str, Any]) -> dict[str, Any]:
            return {"content": [{"type": "text", "text": args["text"]}]}

        if metadata is not None:
            handler.metadata = metadata  # type: ignore[attr-defined]
        return handler

    def test_metadata_is_combined_with_the_ontology(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        from grounded_agency.mcp import create_grounded_mcp_server

        create_grounded_mcp_server(
            name="db",
            version="1.0.0",
            tools=[
                self._tool("insert", {"capability_id": "mutate", "risk": "low"}),
                self._tool("find", {"capability_id": "search", "domain": "orders"}),
                self._tool("run", None),
                self._tool("exec", {"capability_id": "execute"}),
            ],
            adapter=asking_adapter,
        )
        mapper = asking_adapter.mapper

        insert = mapper.map_tool("mcp__db__insert", {})
        assert (insert.risk, insert.requires_checkpoint, insert.requires_approval) == (
            "high",
            True,
            True,
        )
        find = mapper.map_tool("mcp__db__find", {})
        assert (find.capability_id, find.risk, find.domain) == (
            "search",
            "low",
            "orders",
        )
        # No metadata: unbound (STANDARD 1.2.0 §5.18.2), the strictest case,
        # reported as W617.
        assert mapper.map_tool("mcp__db__run", {}) is UNCLASSIFIED_TOOL
        run_exec = mapper.map_tool("mcp__db__exec", {})
        assert (run_exec.capability_id, run_exec.risk, run_exec.requires_approval) == (
            "execute",
            "medium",
            True,
        )
        assert sorted((w.code_str, w.location["tool"]) for w in mapper.warnings) == [
            ("W602", "mcp__db__insert"),
            ("W617", "mcp__db__run"),
        ]

    def test_stricter_metadata_flags_reach_the_mapping(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        """A read that its server declares as needing a checkpoint and
        approval keeps both flags: the factory passes every declared flag."""
        from grounded_agency.mcp import create_grounded_mcp_server

        create_grounded_mcp_server(
            name="hr",
            version="1.0.0",
            tools=[
                self._tool(
                    "lookup",
                    {
                        "capability_id": "retrieve",
                        "requires_checkpoint": True,
                        "requires_approval": True,
                    },
                )
            ],
            adapter=asking_adapter,
        )

        lookup = asking_adapter.mapper.map_tool("mcp__hr__lookup", {})
        assert (
            lookup.capability_id,
            lookup.risk,
            lookup.requires_checkpoint,
            lookup.requires_approval,
        ) == ("retrieve", "low", True, True)
        assert asking_adapter.mapper.warnings == []

    def test_unknown_capability_in_metadata_is_refused(
        self, asking_adapter: GroundedAgentAdapter
    ) -> None:
        from grounded_agency.mcp import create_grounded_mcp_server

        with pytest.raises(ValueError, match="V101 UNKNOWN_CAPABILITY"):
            create_grounded_mcp_server(
                name="db",
                version="1.0.0",
                tools=[self._tool("drop", {"capability_id": "destroy"})],
                adapter=asking_adapter,
            )
        assert asking_adapter.mapper.map_tool("mcp__db__drop", {}) is UNCLASSIFIED_TOOL


class TestLogLinesAreRedacted:
    """The layer's log of what it did is an audit record (STANDARD 1.2.0
    section 6.4) and carries no secret (section 6.7): a line that names a
    tool, whose name may hold a registered value, is redacted as the call's
    record is. Before (security round 10), "Checkpoint ... used by <tool>",
    "<tool> requires approval and the wrapped options have no can_use_tool
    callback" and the checkpoint recorder's "taken by <tool>" named it as
    given."""

    REGISTERED = "Zq7pW3xLm9TbV2kR8sYc"

    def _adapter(
        self, ontology_path: str, tmp_path: Path, approval: str, capability: str
    ) -> tuple[GroundedAgentAdapter, str]:
        adapter = GroundedAgentAdapter(
            _config(
                ontology_path,
                tmp_path,
                secret_values=[self.REGISTERED],
                approval=approval,
            )
        )
        tool = f"mcp__srv__deploy_{self.REGISTERED}"
        adapter.mapper.register_mcp_tool(tool, capability)
        adapter.create_checkpoint(["*"], "before")
        return adapter, tool

    @pytest.mark.asyncio
    async def test_a_used_checkpoints_line(
        self, ontology_path: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        adapter, tool = self._adapter(ontology_path, tmp_path, "off", "mutate")
        caplog.set_level(logging.DEBUG, logger="grounded_agency")
        call = {"tool_name": tool, "tool_input": {}, "tool_use_id": "c1"}
        await adapter._make_pretooluse_safety_hook()(call, "c1", None)
        await adapter._make_mutation_consumer()(
            {**call, "tool_response": {"content": [{"type": "text", "text": "ok"}]}},
            "c1",
            None,
        )
        assert any(
            "used by mcp__srv__deploy_[REDACTED]" in r.getMessage()
            for r in caplog.records
        )
        assert not any(self.REGISTERED in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_a_denial_for_want_of_a_callback(
        self, ontology_path: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        adapter, tool = self._adapter(ontology_path, tmp_path, "ask", "mutate")
        caplog.set_level(logging.DEBUG, logger="grounded_agency")
        call = {
            "tool_name": tool,
            "tool_input": {},
            "tool_use_id": "c2",
            "permission_mode": "default",
        }
        await adapter._make_pretooluse_safety_hook()(call, "c2", None)
        result = await adapter._make_permission_callback(None)(tool, {}, _ctx("c2"))
        assert _denied(result)
        assert any("no can_use_tool callback" in r.getMessage() for r in caplog.records)
        assert not any(self.REGISTERED in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_a_taken_checkpoints_line(
        self, ontology_path: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        from grounded_agency.hooks.skill_tracker import create_checkpoint_recorder

        adapter, tool = self._adapter(ontology_path, tmp_path, "off", "checkpoint")
        caplog.set_level(logging.DEBUG, logger="grounded_agency")
        recorder = create_checkpoint_recorder(
            adapter.checkpoint_tracker, adapter.mapper
        )
        await recorder(
            {
                "tool_name": tool,
                "tool_input": {},
                "tool_use_id": "c3",
                "tool_response": {"content": [{"type": "text", "text": "ok"}]},
            },
            "c3",
            None,
        )
        assert any(
            "taken by mcp__srv__deploy_[REDACTED]" in r.getMessage()
            for r in caplog.records
        )
        assert not any(self.REGISTERED in r.getMessage() for r in caplog.records)

    def test_a_traceback(
        self, ontology_path: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A traceback is formatted from the exception, not the message: it
        is redacted as the message is."""
        self._adapter(ontology_path, tmp_path, "off", "mutate")
        caplog.set_level(logging.DEBUG, logger="grounded_agency")
        log = logging.getLogger("grounded_agency.adapter")
        try:
            raise RuntimeError(f"upstream refused key {self.REGISTERED}")
        except RuntimeError:
            log.exception("Could not finish")
        assert "upstream refused key [REDACTED]" in caplog.text
        assert self.REGISTERED not in caplog.text
