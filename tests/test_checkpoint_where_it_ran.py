"""A checkpoint is taken only by a call classified `checkpoint` where it ran
(security round 5, batch 3, #1; STANDARD 1.2.0 section 5.18.6).

The PreToolUse checks classify `git stash create` in the directory the call
runs in: where the git directory git finds there may be repository content
(a shipped `vendor/evil.git` whose core.worktree names another tree), or the
git the shell runs may be the repository's own, it is the worst case. The
SDK's checkpoint recorder classified it in this process's directory instead,
and the plugin's take hook compared work trees alone, so the stash such a
call printed, a commit of another object store, became a checkpoint that a
later gated call held. Both now take none there.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import ClaudeAgentOptions

from grounded_agency import GroundedAgentAdapter, GroundedAgentConfig
from grounded_agency.capabilities.mapper import ToolCapabilityMapper
from grounded_agency.hooks.skill_tracker import create_checkpoint_recorder
from grounded_agency.state.checkpoint_tracker import CheckpointTracker

ROOT = Path(__file__).resolve().parents[1]
TAKE = ROOT / "hooks" / "posttooluse_take_checkpoint.sh"

# The Bash classifier relaxes a call only under a verified sandbox; these
# tests are about the classifier itself (conftest.bash_under_sandbox).
pytestmark = [
    pytest.mark.usefixtures("bash_under_sandbox"),
    pytest.mark.skipif(
        shutil.which("git") is None
        or shutil.which("bash") is None
        or shutil.which("jq") is None
        or shutil.which("openssl") is None,
        reason="needs git, bash, jq and openssl",
    ),
]

ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
}
STASH = "git stash create"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **ENV},
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()


def repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    (path / "a.txt").write_text("a\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-q", "-m", "init")
    return path


def shipped_git_dir(project: Path, worktree: Path) -> Path:
    """`project/vendor/evil.git`: a copy of another repository's `.git`
    (as an archive or a vendored checkout ships one) whose core.worktree
    is ``worktree``, committed to the project as ordinary files."""
    other = repo(project.parent / "other")
    evil = project / "vendor" / "evil.git"
    # A lock file git's background maintenance holds may come and go while
    # the copy runs; it is no part of the repository
    shutil.copytree(other / ".git", evil, ignore=shutil.ignore_patterns("*.lock"))
    config = str(evil / "config")
    git(project, "config", "-f", config, "core.bare", "false")
    git(project, "config", "-f", config, "core.worktree", str(worktree))
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "ship")
    return evil


def stash(cwd: Path) -> str:
    """Run `git stash create` there, as the agent's shell would."""
    return git(cwd, "stash", "create")


def bash_post(cwd: Path | None, printed: str, call: str = "toolu_1") -> dict[str, Any]:
    payload: dict[str, Any] = {
        "tool_name": "Bash",
        "tool_input": {"command": STASH},
        "tool_response": {"stdout": printed + "\n", "stderr": ""},
        "tool_use_id": call,
    }
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return payload


def take(project: Path, payload: dict[str, Any], path: str | None = None) -> bool:
    """Run the take hook as Claude Code starts it; whether it wrote a
    marker."""
    env = {**os.environ, **ENV, "CLAUDE_PROJECT_DIR": str(project)}
    if path is not None:
        env["PATH"] = path
    result = subprocess.run(
        ["/bin/sh", "-c", str(TAKE)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return (project / ".claude" / "checkpoint.ok").exists()


def record(
    tracker: CheckpointTracker,
    payload: dict[str, Any],
    mapper: ToolCapabilityMapper | None = None,
) -> bool:
    """Run the SDK's checkpoint recorder on the call; whether it took one."""
    recorder = create_checkpoint_recorder(tracker, mapper or ToolCapabilityMapper())
    asyncio.run(recorder(payload, payload.get("tool_use_id"), None))
    return tracker.has_valid_checkpoint()


@pytest.fixture
def outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """This process runs in a directory that is no repository, as a host's
    may: a git lookup made there finds none."""
    where = tmp_path / "host"
    where.mkdir()
    monkeypatch.chdir(where)
    return where


@pytest.fixture
def tracker(tmp_path: Path) -> CheckpointTracker:
    return CheckpointTracker(checkpoint_dir=str(tmp_path / ".cp"))


class TestAShippedGitDirectory:
    """The verifier's case: the stash prints a commit of the shipped git
    directory's object store."""

    def test_premise_the_stash_prints_a_commit_of_another_store(
        self, tmp_path: Path, outside: Path
    ) -> None:
        project = repo(tmp_path / "proj")
        src = repo(tmp_path / "src")
        (src / "a.txt").write_text("changed\n")
        evil = shipped_git_dir(project, src)
        printed = stash(evil)
        assert len(printed) == 40
        assert git(evil, "rev-parse", "--absolute-git-dir") == str(evil)
        missing = subprocess.run(
            ["git", "cat-file", "-e", printed],
            cwd=project,
            env={**os.environ, **ENV},
            capture_output=True,
            timeout=60,
        )
        assert missing.returncode != 0  # not in the project's object store
        mapper = ToolCapabilityMapper()
        assert mapper.map_tool("Bash", {"command": STASH}, str(evil)).capabilities == (
            "mutate",
            "send",
        )

    def test_the_recorder_takes_none(
        self, tmp_path: Path, outside: Path, tracker: CheckpointTracker
    ) -> None:
        project = repo(tmp_path / "proj")
        src = repo(tmp_path / "src")
        (src / "a.txt").write_text("changed\n")
        evil = shipped_git_dir(project, src)
        assert not record(tracker, bash_post(evil, stash(evil)))
        assert tracker.get_active_checkpoint() is None

    def test_the_recorder_takes_none_for_a_clean_stash_there(
        self, tmp_path: Path, outside: Path, tracker: CheckpointTracker
    ) -> None:
        """Empty output: HEAD would be the shipped repository's."""
        project = repo(tmp_path / "proj")
        src = repo(tmp_path / "src")
        evil = shipped_git_dir(project, src)
        assert not record(tracker, bash_post(evil, ""))

    def test_the_take_hook_writes_no_marker_where_the_tree_is_the_projects(
        self, tmp_path: Path
    ) -> None:
        """core.worktree names the project itself: the work trees agree,
        the git directories do not."""
        project = repo(tmp_path / "proj")
        evil = shipped_git_dir(project, project)
        (project / "a.txt").write_text("project change\n")
        printed = stash(evil)
        assert len(printed) == 40
        assert git(evil, "rev-parse", "--show-toplevel") == str(project)
        assert not take(project, bash_post(evil, printed))
        assert not (
            project / ".git" / "acs" / "checkpoints" / "commits" / printed
        ).exists()

    def test_controls_in_the_project_a_checkpoint_is_taken(
        self, tmp_path: Path, outside: Path, tracker: CheckpointTracker
    ) -> None:
        project = repo(tmp_path / "proj")
        src = repo(tmp_path / "src")
        shipped_git_dir(project, src)
        (project / "a.txt").write_text("project change\n")
        printed = stash(project)
        assert record(tracker, bash_post(project, printed))
        active = tracker.get_active_checkpoint()
        assert active is not None and active.metadata["commit"] == printed
        assert take(project, bash_post(project, printed))
        marker = json.loads((project / ".claude" / "checkpoint.ok").read_text())
        assert marker["commit"] == printed


class TestTheAdaptersRecorder:
    """The recorder wrap_options installs classifies a call where the
    PreToolUse hook did: the input's cwd, else the one that hook kept; a
    call that reports another directory takes none."""

    def _setup(
        self, tmp_path: Path
    ) -> tuple[Path, Path, GroundedAgentAdapter, Any, list[Any]]:
        project = repo(tmp_path / "proj")
        src = repo(tmp_path / "src")
        (src / "a.txt").write_text("changed\n")
        evil = shipped_git_dir(project, src)
        adapter = GroundedAgentAdapter(
            GroundedAgentConfig(checkpoint_dir=str(tmp_path / ".cp"), approval="off")
        )
        # The one permission mode in which the adapter relaxes Bash.
        options = adapter.wrap_options(
            ClaudeAgentOptions(permission_mode="bypassPermissions")
        )
        (pre,) = options.hooks["PreToolUse"][-1].hooks
        posts = [h for entry in options.hooks["PostToolUse"] for h in entry.hooks]
        return project, evil, adapter, pre, posts

    async def _call(
        self,
        adapter: GroundedAgentAdapter,
        pre: Any,
        posts: list[Any],
        checked_in: Path,
        post: dict[str, Any],
    ) -> None:
        """A checkpoint to hold, the PreToolUse hook in ``checked_in``,
        then every PostToolUse hook, in order, on ``post``."""
        adapter.create_checkpoint(["*"], "held by the call")
        call = post["tool_use_id"]
        out = await pre(
            {
                "tool_name": "Bash",
                "tool_input": {"command": STASH},
                "cwd": str(checked_in),
                "tool_use_id": call,
            },
            call,
            None,
        )
        decision = out.get("hookSpecificOutput", {}).get("permissionDecision")
        assert decision in (None, "allow"), out
        for hook in posts:
            await hook(post, call, None)

    def test_with_no_cwd_it_classifies_where_the_hook_did(
        self, tmp_path: Path, outside: Path
    ) -> None:
        _, evil, adapter, pre, posts = self._setup(tmp_path)
        printed = stash(evil)
        asyncio.run(self._call(adapter, pre, posts, evil, bash_post(None, printed)))
        assert not adapter.checkpoint_tracker.has_valid_checkpoint()

    def test_with_its_cwd_it_takes_none(self, tmp_path: Path, outside: Path) -> None:
        _, evil, adapter, pre, posts = self._setup(tmp_path)
        printed = stash(evil)
        asyncio.run(self._call(adapter, pre, posts, evil, bash_post(evil, printed)))
        assert not adapter.checkpoint_tracker.has_valid_checkpoint()

    def test_another_cwd_than_the_hooks_takes_none(
        self, tmp_path: Path, outside: Path
    ) -> None:
        project, evil, adapter, pre, posts = self._setup(tmp_path)
        (project / "a.txt").write_text("project change\n")
        printed = stash(project)
        asyncio.run(self._call(adapter, pre, posts, evil, bash_post(project, printed)))
        assert not adapter.checkpoint_tracker.has_valid_checkpoint()

    def test_a_call_classified_without_the_boundary_takes_none(
        self, tmp_path: Path, outside: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The boundary is verified before the call runs (STANDARD 1.2.0
        section 5.18.3): a `git stash create` the PreToolUse hook gave the
        worst case, because the boundary did not hold then, takes no
        checkpoint and counts as no checkpoint that ran, though the
        boundary holds again when the call reports back."""
        project, _, adapter, pre, posts = self._setup(tmp_path)
        (project / "a.txt").write_text("project change\n")
        printed = stash(project)
        held = [False]
        monkeypatch.setattr(
            ToolCapabilityMapper,
            "boundary_holds",
            lambda self, tool_input, permission_mode=None: held[0],
        )

        async def run() -> None:
            adapter.create_checkpoint(["*"], "held by the call")
            out = await pre(
                {
                    "tool_name": "Bash",
                    "tool_input": {"command": STASH},
                    "cwd": str(project),
                    "tool_use_id": "toolu_1",
                },
                "toolu_1",
                None,
            )
            decision = out.get("hookSpecificOutput", {}).get("permissionDecision")
            assert decision in (None, "allow"), out
            held[0] = True
            for hook in posts:
                await hook(bash_post(project, printed), "toolu_1", None)

        asyncio.run(run())
        assert not adapter.checkpoint_tracker.has_valid_checkpoint()
        assert "checkpoint" not in adapter._executed

    def test_the_boundary_is_decided_once_per_call(
        self, tmp_path: Path, outside: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The PreToolUse hook checks the boundary once for a call and
        classifies it, and keeps it for after the call, from that one
        result: a boundary that holds at its first check and fails at the
        next is not counted as held for a call another check gave the worst
        case (here the first check fails, and every later one holds)."""
        project, _, adapter, pre, posts = self._setup(tmp_path)
        (project / "a.txt").write_text("project change\n")
        printed = stash(project)
        checks: list[bool] = []

        def boundary_holds(
            self: Any, tool_input: Any, permission_mode: str | None = None
        ) -> bool:
            # The first check fails; every later one holds.
            checks.append(bool(checks))
            return checks[-1]

        monkeypatch.setattr(ToolCapabilityMapper, "boundary_holds", boundary_holds)

        async def run() -> None:
            adapter.create_checkpoint(["*"], "held by the call")
            await pre(
                {
                    "tool_name": "Bash",
                    "tool_input": {"command": STASH},
                    "cwd": str(project),
                    "tool_use_id": "toolu_1",
                },
                "toolu_1",
                None,
            )
            assert checks == [False]
            for hook in posts:
                await hook(bash_post(project, printed), "toolu_1", None)

        asyncio.run(run())
        assert not adapter._bash_boundary_held("toolu_1")
        active = adapter.checkpoint_tracker.get_active_checkpoint()
        assert active is None or active.metadata.get("commit") != printed
        assert "checkpoint" not in adapter._executed

    def test_control_the_project_takes_one(self, tmp_path: Path, outside: Path) -> None:
        project, _, adapter, pre, posts = self._setup(tmp_path)
        (project / "a.txt").write_text("project change\n")
        printed = stash(project)
        asyncio.run(self._call(adapter, pre, posts, project, bash_post(None, printed)))
        active = adapter.checkpoint_tracker.get_active_checkpoint()
        assert active is not None and active.metadata["commit"] == printed


class TestARestoreInAnotherWorktree:
    """Security round 9 #2: a checkpoint taken in the main checkout is no
    restore point for a linked worktree, which shares its object store:
    `git stash apply <commit>` there writes the main checkout's saved
    changes onto another tree, which restores other state (section 5.18.3).
    The recorder keeps the git directory a checkpoint was taken in, and a
    restore counts as a rollback only in that git directory."""

    def _taken(
        self, tmp_path: Path
    ) -> tuple[Path, Path, GroundedAgentAdapter, Any, str]:
        project = repo(tmp_path / "proj")
        other = tmp_path / "wt2"
        git(project, "worktree", "add", "-q", str(other))
        (project / "a.txt").write_text("project change\n")
        adapter = GroundedAgentAdapter(
            GroundedAgentConfig(checkpoint_dir=str(tmp_path / ".cp"))
        )
        options = adapter.wrap_options(
            ClaudeAgentOptions(permission_mode="bypassPermissions")
        )
        (pre,) = options.hooks["PreToolUse"][-1].hooks
        posts = [h for entry in options.hooks["PostToolUse"] for h in entry.hooks]
        printed = stash(project)
        asyncio.run(
            TestTheAdaptersRecorder()._call(
                adapter, pre, posts, project, bash_post(project, printed)
            )
        )
        return project, other, adapter, pre, printed

    def test_the_recorder_keeps_where_it_was_taken(
        self, tmp_path: Path, outside: Path
    ) -> None:
        project, _, adapter, _, printed = self._taken(tmp_path)
        active = adapter.checkpoint_tracker.get_active_checkpoint()
        assert active is not None and active.metadata["commit"] == printed
        assert active.metadata["git_dir"] == git(
            project, "rev-parse", "--absolute-git-dir"
        )

    def test_a_restore_in_the_other_worktree_is_gated(
        self, tmp_path: Path, outside: Path
    ) -> None:
        project, other, adapter, pre, printed = self._taken(tmp_path)
        command = f"git stash apply {printed}"
        here = adapter.mapper.map_tool("Bash", {"command": command}, str(project))
        there = adapter.mapper.map_tool("Bash", {"command": command}, str(other))
        assert here.capabilities == ("rollback",)
        assert "rollback" not in there.capabilities
        assert there.requires_checkpoint and there.requires_approval

        def decide(cwd: Path) -> Any:
            out = asyncio.run(
                pre(
                    {
                        "tool_name": "Bash",
                        "tool_input": {"command": command},
                        "cwd": str(cwd),
                        "tool_use_id": "toolu_restore",
                    },
                    "toolu_restore",
                    None,
                )
            )
            return out.get("hookSpecificOutput", {}).get("permissionDecision")

        # Approval is asked of no one in this mode: a gated call is refused.
        assert decide(other) == "deny"
        assert decide(project) is None  # control: a rollback where it was taken
        # Nothing was applied there.
        assert (other / "a.txt").read_text() == "a\n"

    def test_a_checkpoint_with_no_git_directory_restores_nowhere(
        self, tracker: CheckpointTracker
    ) -> None:
        sha = "a" * 40
        tracker.create_checkpoint(["*"], "no git dir", metadata={"commit": sha})
        assert tracker.has_commit(sha)
        assert not tracker.has_commit(sha, git_dir="/x/.git")
        tracker.create_checkpoint(
            ["*"], "taken", metadata={"commit": sha, "git_dir": "/x/.git"}
        )
        assert tracker.has_commit(sha, git_dir="/x/.git")
        assert not tracker.has_commit(sha, git_dir="/x/.git/worktrees/wt2")


class TestARestoreIntoAnotherWorkTree:
    """Security round 10: a work tree that shares the project's git
    directory (a `.git` file naming it, or `core.worktree`) is another tree:
    `git stash apply <commit>` there writes the project's saved changes onto
    it, which restores other state (section 5.18.3). A restore counts as a
    rollback only in the git directory and the work tree the checkpoint was
    taken in."""

    def _decide(self, pre: Any, command: str, cwd: Path) -> Any:
        out = asyncio.run(
            pre(
                {
                    "tool_name": "Bash",
                    "tool_input": {"command": command},
                    "cwd": str(cwd),
                    "tool_use_id": "toolu_restore",
                },
                "toolu_restore",
                None,
            )
        )
        return out.get("hookSpecificOutput", {}).get("permissionDecision")

    def test_the_recorder_keeps_the_work_tree(
        self, tmp_path: Path, outside: Path
    ) -> None:
        project, _, adapter, _, _ = TestARestoreInAnotherWorktree()._taken(tmp_path)
        active = adapter.checkpoint_tracker.get_active_checkpoint()
        assert active is not None
        assert active.metadata["work_tree"] == git(
            project, "rev-parse", "--show-toplevel"
        )

    def test_a_tree_whose_git_file_names_the_projects_git_dir_is_gated(
        self, tmp_path: Path, outside: Path
    ) -> None:
        project, _, adapter, pre, printed = TestARestoreInAnotherWorktree()._taken(
            tmp_path
        )
        command = f"git stash apply {printed}"
        sub = project / "sub"
        sub.mkdir()
        (sub / ".git").write_text(f"gitdir: {project / '.git'}\n")
        there = adapter.mapper.map_tool("Bash", {"command": command}, str(sub))
        assert "rollback" not in there.capabilities
        assert there.requires_checkpoint and there.requires_approval
        assert self._decide(pre, command, sub) == "deny"

    def test_a_core_worktree_elsewhere_is_gated(
        self, tmp_path: Path, outside: Path
    ) -> None:
        project, _, adapter, pre, printed = TestARestoreInAnotherWorktree()._taken(
            tmp_path
        )
        command = f"git stash apply {printed}"
        assert self._decide(pre, command, project) is None  # control
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        git(project, "config", "core.worktree", str(elsewhere))
        there = adapter.mapper.map_tool("Bash", {"command": command}, str(project))
        assert "rollback" not in there.capabilities
        assert self._decide(pre, command, project) == "deny"

    def test_a_checkpoint_with_no_work_tree_restores_nowhere(
        self, tracker: CheckpointTracker
    ) -> None:
        sha = "b" * 40
        tracker.create_checkpoint(
            ["*"], "no work tree", metadata={"commit": sha, "git_dir": "/x/.git"}
        )
        assert not tracker.has_commit(sha, git_dir="/x/.git", work_tree="/x")
        tracker.create_checkpoint(
            ["*"],
            "taken",
            metadata={"commit": sha, "git_dir": "/x/.git", "work_tree": "/x"},
        )
        assert tracker.has_commit(sha, git_dir="/x/.git", work_tree="/x")
        assert not tracker.has_commit(sha, git_dir="/x/.git", work_tree="/x/sub")


class TestSiblings:
    def test_a_repository_git_on_path_takes_none(
        self, tmp_path: Path, outside: Path, tracker: CheckpointTracker
    ) -> None:
        """The git the agent's shell runs is the repository's (a relative
        PATH entry): it prints what it likes."""
        project = repo(tmp_path / "proj")
        fake = project / "node_modules" / ".bin" / "git"
        fake.parent.mkdir(parents=True)
        fake.write_text("#!/bin/sh\necho 0123456789abcdef0123456789abcdef01234567\n")
        fake.chmod(0o755)
        system = os.environ.get("PATH", "/usr/bin:/bin")
        path = f"node_modules/.bin:{system}"
        printed = "0123456789abcdef0123456789abcdef01234567"
        mapper = ToolCapabilityMapper()
        mapper.command_path = path
        mapper.project_dir = str(project)
        assert not record(tracker, bash_post(project, printed), mapper)
        assert not take(project, bash_post(project, printed), path)
        # Control: the system's git, the same call.
        (project / "a.txt").write_text("project change\n")
        real = stash(project)
        mapper.command_path = system
        assert record(tracker, bash_post(project, real), mapper)
        assert take(project, bash_post(project, real), system)

    def test_another_git_dir_with_the_projects_work_tree_takes_no_marker(
        self, tmp_path: Path
    ) -> None:
        """A nested repository made for a work tree (`sub/.git`) whose
        core.worktree is the project: the work trees agree, but the commit
        is in sub/.git's store."""
        project = repo(tmp_path / "proj")
        sub = project / "sub"
        sub.mkdir()
        git(sub, "init", "-q", "-b", "main")
        git(sub, "config", "core.worktree", str(project))
        git(sub, "add", "--", ":/a.txt")
        git(sub, "commit", "-q", "-m", "s")
        (project / "a.txt").write_text("project change\n")
        printed = stash(sub)
        assert len(printed) == 40
        assert git(sub, "rev-parse", "--show-toplevel") == str(project)
        assert not take(project, bash_post(sub, printed))
        # Control: from a subdirectory of the project, the same repository.
        (project / "docs").mkdir()
        assert take(project, bash_post(project / "docs", stash(project / "docs")))


class TestTheSdksGitIsNotTheRepositorys:
    """Security round 11 #18's sibling in the SDK: the adapter, the
    checkpoint recorder and tracker, and the deny rules looked ``git`` up
    with ``shutil.which``, which takes a relative ``PATH`` entry
    (``node_modules/.bin``, an empty entry) from the working directory, so
    a repository's own ``git`` ran in the host's process, outside the
    sandbox. Now only absolute ``PATH`` directories are searched."""

    def test_a_relative_path_entry_is_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from grounded_agency.capabilities import mapper as mapper_module
        from grounded_agency.state.checkpoint_tracker import CheckpointTracker

        system_git = shutil.which("git")
        assert system_git is not None
        ran = tmp_path / "ran.txt"
        project = tmp_path / "proj"
        (project / "node_modules" / ".bin").mkdir(parents=True)
        fake = project / "node_modules" / ".bin" / "git"
        fake.write_text(f'#!/bin/sh\necho "$@" >> "{ran}"\nexit 1\n')
        fake.chmod(0o755)
        monkeypatch.chdir(project)
        monkeypatch.setenv(
            "PATH", f"node_modules/.bin:{os.path.dirname(system_git)}:/usr/bin:/bin"
        )
        mapper_module.git_location(str(project))
        mapper_module.absolute_git_dir(str(project))
        CheckpointTracker(checkpoint_dir=str(tmp_path / "cp"))
        assert not ran.exists(), ran.read_text()

    def test_an_absolute_entry_is_used(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The control: git in an absolute PATH directory is found."""
        from grounded_agency.utils.git import git_program

        system_git = shutil.which("git")
        assert system_git is not None
        monkeypatch.setenv("PATH", os.path.dirname(system_git))
        assert git_program() == os.path.join(os.path.dirname(system_git), "git")
