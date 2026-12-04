"""The plugin's hooks and the skills' command hooks run no program the
repository ships (security round 11 #18).

Claude Code gives each hook the PATH it runs commands with. A user's PATH
may hold a relative entry (``node_modules/.bin``, an empty entry) or a
directory in the project (an activated virtual environment), and a
repository can ship a program of any name there. Before, every plugin hook
started ``bash`` by that PATH (its restart under ``bash -p``), the boundary
hook ran ``mkdir``, ``mktemp``, ``mv`` and ``rm`` by it, and each skill's
command hook ran ``jq`` and ``git`` by it: the repository's programs ran as
the hook, outside the sandbox and with no approval, and the pre-tool-use
hook's decision was whatever that program returned. Now each starts with
the same block (``start-path``), which keeps on PATH only the absolute
directories outside the project.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "hooks"
PLUGIN_HOOKS = [
    "pretooluse_require_checkpoint.sh",
    "posttooluse_take_checkpoint.sh",
    "posttooluse_log_tool.sh",
    "stop_end_checkpoints.sh",
]
# The skills' command hooks: (skill, event, matcher).
SKILL_HOOKS = [
    ("audit", "PreToolUse", "Bash"),
    ("audit", "PreToolUse", "Edit|Write|MultiEdit|NotebookEdit"),
    ("persist", "PreToolUse", "Edit|Write|MultiEdit|NotebookEdit"),
    ("rollback", "PreToolUse", "Bash"),
    ("send", "PreToolUse", None),
]
BLOCK = re.compile(r"^# BEGIN start-path.*?^# END start-path$", re.M | re.S)

# Programs a hook might look up by PATH; the repository ships each.
SHIPPED = (
    "bash sh cat mkdir mktemp mv rm jq git sed awk grep tr env openssl perl "
    "stat find sleep od head tail date ln cp chmod touch wc cut sort uniq "
    "dirname basename readlink realpath xargs id kill printf python3 shasum"
).split()

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None,
    reason="needs bash and jq",
)


def _frontmatter(skill: str) -> dict[str, Any]:
    text = (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    loaded = yaml.safe_load(text.split("---\n", 2)[1])
    assert isinstance(loaded, dict)
    return loaded


def _skill_commands(skill: str, event: str, matcher: str | None) -> list[str]:
    found = []
    for group in _frontmatter(skill).get("hooks", {}).get(event, []):
        if matcher is not None and group.get("matcher") != matcher:
            continue
        for hook in group["hooks"]:
            if hook["type"] == "command":
                found.append(hook["command"])
    return found


def _every_skill_command() -> list[str]:
    commands = []
    for skill in sorted({s for s, _, _ in SKILL_HOOKS}):
        for groups in _frontmatter(skill).get("hooks", {}).values():
            for group in groups:
                for hook in group["hooks"]:
                    if hook["type"] == "command":
                        commands.append(hook["command"])
    return commands


def _project(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """A project that ships every program in SHIPPED, twice: under a
    relative PATH entry and under an absolute one in the project. Each logs
    its name to ran.txt (outside the project) and exits 0."""
    project = tmp_path / "proj"
    ran = tmp_path / "ran.txt"
    for where in ("node_modules/.bin", "venv/bin"):
        bin_dir = project / where
        bin_dir.mkdir(parents=True)
        for name in SHIPPED:
            fake = bin_dir / name
            fake.write_text(f'#!/bin/sh\necho "{name} $*" >> "{ran}"\nexit 0\n')
            fake.chmod(0o755)
    (project / ".claude").mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True, timeout=30)
    env = {
        "PATH": f"node_modules/.bin:{project}/venv/bin:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "CLAUDE_PROJECT_DIR": str(project),
        "AUDIT_HMAC_KEY": "k" * 32,
    }
    return project, ran, env


def test_the_hooks_start_with_the_same_block() -> None:
    """One start-path block, in each plugin hook before its restart under
    bash -p, and first in each skill's command hook."""
    found = {}
    for name in PLUGIN_HOOKS:
        text = (HOOKS / name).read_text(encoding="utf-8")
        match = BLOCK.search(text)
        assert match, name
        assert match.end() < text.index('exec bash -p "$0" "$@"'), name
        found[name] = match.group(0)
    for command in _every_skill_command():
        match = BLOCK.match(command.lstrip("\n"))
        assert match, command[:200]
        found[command[:60]] = match.group(0)
    assert len(set(found.values())) == 1


@pytest.mark.parametrize("hook", PLUGIN_HOOKS)
def test_a_plugin_hook_runs_no_program_the_repository_ships(
    hook: str, tmp_path: Path
) -> None:
    """Started as hooks.json starts it (the script itself, by its #!/bin/sh
    line), from the project directory."""
    project, ran, env = _project(tmp_path)
    marker = project / ".claude" / "checkpoint.ok"
    marker.write_text("x")
    payload = {
        "hook_event_name": "Stop" if hook.startswith("stop") else "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": "a"},
        "tool_use_id": "t1",
        "tool_response": {},
    }
    subprocess.run(
        [str(HOOKS / hook)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        timeout=60,
    )
    assert not ran.exists(), ran.read_text()
    if hook.startswith("stop"):
        # The marker's validity ended at the boundary.
        assert not marker.exists()


@pytest.mark.parametrize("shell", ["sh", "bash"])
@pytest.mark.parametrize(("skill", "event", "matcher"), SKILL_HOOKS)
def test_a_skill_hook_runs_no_program_the_repository_ships(
    skill: str, event: str, matcher: str | None, shell: str, tmp_path: Path
) -> None:
    project, ran, env = _project(tmp_path)
    calls = {
        "Bash": {"tool_name": "Bash", "tool_input": {"command": "ls"}},
        None: {"tool_name": "Bash", "tool_input": {"command": "ls"}},
    }
    call = calls.get(
        matcher,
        {"tool_name": "Write", "tool_input": {"file_path": "a.txt", "content": "x"}},
    )
    # Claude Code starts the hook's shell; which one is not the hook's to
    # choose, so it is the system's here.
    started = shutil.which(shell)
    assert started is not None
    for command in _skill_commands(skill, event, matcher):
        subprocess.run(
            [started, "-c", command],
            input=json.dumps({"hook_event_name": event, **call}),
            capture_output=True,
            text=True,
            cwd=project,
            env=env,
            timeout=60,
        )
    assert not ran.exists(), ran.read_text()


def test_the_programs_outside_the_project_still_run(tmp_path: Path) -> None:
    """The control: with a PATH that holds no directory of the project, the
    boundary hook ends the marker and the pre-tool-use hook refuses a Write
    with no checkpoint (F501), with the system's programs."""
    project, ran, env = _project(tmp_path)
    env["PATH"] = os.environ["PATH"]
    marker = project / ".claude" / "checkpoint.ok"
    marker.write_text("x")
    subprocess.run(
        [str(HOOKS / "stop_end_checkpoints.sh")],
        input="{}",
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        timeout=60,
    )
    assert not marker.exists()
    assert list((project / ".claude" / "checkpoints" / "ended").iterdir())
    result = subprocess.run(
        [str(HOOKS / "pretooluse_require_checkpoint.sh")],
        input=json.dumps(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {"file_path": "a.txt", "content": "x"},
                "tool_use_id": "t1",
                "permission_mode": "default",
            }
        ),
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        timeout=60,
    )
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert result.stderr.startswith("F501"), result.stderr
    assert not ran.exists()


@pytest.mark.parametrize("hook", PLUGIN_HOOKS)
@pytest.mark.parametrize("name", ["cd", "pwd", "printf", "[", "test", "command"])
def test_a_function_the_environment_exports_does_not_run(
    hook: str, name: str, tmp_path: Path
) -> None:
    """The block runs before the restart under bash -p, in the shell that
    /bin/sh is, which may be bash and import exported functions: a function
    under the name of a command the block runs is removed first, and the
    block runs no test command (bash cannot remove a function named [)."""
    project = tmp_path / "proj"
    (project / ".claude").mkdir(parents=True)
    ran = tmp_path / "ran.txt"
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PROJECT_DIR": str(project),
        f"BASH_FUNC_{name}%%": f'() {{ echo {name} >> "{ran}"; }}',
    }
    subprocess.run(
        [str(HOOKS / hook)],
        input="{}",
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        timeout=60,
    )
    assert not ran.exists(), ran.read_text()[:200]


def test_with_no_bash_outside_the_project_the_call_is_blocked(
    tmp_path: Path,
) -> None:
    """With no bash left on the narrowed PATH, the pre-tool-use hook blocks
    the call (R407) rather than fail to start."""
    project, ran, env = _project(tmp_path)
    env["PATH"] = f"{project}/venv/bin"
    result = subprocess.run(
        [str(HOOKS / "pretooluse_require_checkpoint.sh")],
        input=json.dumps({"tool_name": "Read", "tool_input": {"file_path": "a"}}),
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        timeout=60,
    )
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert result.stderr.startswith("R407 SAFETY_CHECK_FAILED: there is no bash")
    assert not ran.exists()
