"""git, as the safety layer runs it on its own behalf.

A repository's content can hold what git reads as configuration: a
directory that holds ``HEAD``, ``objects/`` and ``refs/`` is a git directory
to git (an embedded bare repository), and its ``config`` can name programs
git runs (``core.fsmonitor`` when it refreshes the index, a textconv driver
when it shows a diff) and its ``hooks/`` scripts git runs. The layer's own
git commands turn those off (:data:`SAFE_GIT_OPTIONS`) and fetch nothing
(:func:`safe_git_environment`), and :func:`git_dir_is_made` tells a git
directory git made for a work tree from one a repository may have shipped.
The plugin's hooks do the same (``hgit`` and ``git_dir_is_made`` in
``hooks/pretooluse_require_checkpoint.sh``).
"""

from __future__ import annotations

import os

__all__ = [
    "SAFE_GIT_OPTIONS",
    "git_dir_is_made",
    "git_program",
    "repository_environment",
    "safe_git_environment",
]

# Options for every git command the layer runs: no fsmonitor program and no
# hook, whatever the repository's configuration says.
SAFE_GIT_OPTIONS: tuple[str, ...] = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
)


def git_program() -> str | None:
    """The ``git`` this layer runs on its own behalf: the first executable
    file named ``git`` in an absolute directory of this process's ``PATH``,
    or None. A relative entry (``node_modules/.bin``, an empty entry, which
    stands for the working directory) is skipped: it would find a program
    the repository the process runs in ships (security round 11 #18), where
    ``shutil.which`` would take it."""
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if not os.path.isabs(entry):
            continue
        candidate = os.path.join(entry, "git")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# The variables that change how git reads a pathspec: the layer's own
# reads name ':/' (the whole index) and literal paths, and read them as git
# does by default.
PATHSPEC_VARIABLES = (
    "GIT_LITERAL_PATHSPECS",
    "GIT_GLOB_PATHSPECS",
    "GIT_NOGLOB_PATHSPECS",
    "GIT_ICASE_PATHSPECS",
)


def safe_git_environment() -> dict[str, str]:
    """This process's environment with lazy fetching turned off
    (``GIT_NO_LAZY_FETCH``), so a command the layer runs never asks a
    promisor remote for an object, and without the variables that change
    how git reads a pathspec (``PATHSPEC_VARIABLES``): with
    ``GIT_LITERAL_PATHSPECS=1`` git reads ``:/`` as a file of that name, and
    a read of the whole index lists nothing."""
    env = {k: v for k, v in os.environ.items() if k not in PATHSPEC_VARIABLES}
    return {**env, "GIT_NO_LAZY_FETCH": "1"}


def repository_environment() -> dict[str, str]:
    """:func:`safe_git_environment` without any other of git's variables
    either (every name that starts with ``GIT_``), for the read of whether a
    repository ships a file: ``GIT_DIR``, ``GIT_WORK_TREE``,
    ``GIT_INDEX_FILE``, ``GIT_CEILING_DIRECTORIES``, ``GIT_CONFIG_*`` and the
    rest can move the index, the work tree or the repository git reads, and
    a read of another index, or of none, lists nothing. git then reads the
    repository that holds the directory it runs in, as it finds it by
    default; :func:`~..layer_records.refused_repository` takes the same
    environment."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**env, "GIT_NO_LAZY_FETCH": "1"}


def git_dir_is_made(git_dir: str) -> bool:
    """Whether ``git_dir``, an absolute git directory as ``git rev-parse
    --absolute-git-dir`` prints it, is one git makes for a work tree: a
    ``.git`` directory, or a linked worktree's or a submodule's under one.
    git refuses a path with a ``.git`` component in a repository, so no
    clone or checkout writes one; any other git directory may be repository
    content, whose configuration and hooks git would read and run."""
    path = git_dir.replace(os.sep, "/") if os.sep != "/" else git_dir
    return (
        path.endswith("/.git") or "/.git/worktrees/" in path or "/.git/modules/" in path
    )
