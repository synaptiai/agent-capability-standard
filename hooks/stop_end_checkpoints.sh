#!/bin/sh
# Claude Code starts this hook with the env of the project's settings files
# applied (repository content): it runs under bash -p, which reads no
# BASH_ENV or ENV file, imports no shell function and ignores SHELLOPTS,
# BASHOPTS, CDPATH and GLOBIGNORE, and starts itself so when started another
# way (as /bin/sh, bash reads none of them either). While those files set
# any other variable, the pre-tool-use hook refuses every call.
# BEGIN start-path (the same in the plugin's hooks and the skills' command hooks; tests/test_project_settings.py keeps them so)
# Before any program runs, PATH keeps only the absolute directories outside
# the project directory, each as the system resolves it (all of them where
# the project is the user's home directory, or holds it, as the password
# database gives it): a relative entry, or one in the project, would run the
# repository's bash, jq, git or mkdir as this hook, outside the sandbox and
# with no approval. POSIX sh, so a hook started by sh runs it too; each name
# it sets starts with acs_. A directory's name is read with an x printed
# after it and taken off with the line break, as a name may end in one.
# A function the environment exports under the name of a command this block
# runs would run in its place (bash, as /bin/sh, imports them); they are
# removed first (unset is a special built-in, which no function replaces in
# POSIX mode), and the block runs no test command: bash cannot remove a
# function named [.
unset -f cd pwd printf command 2> /dev/null
# The PATH the hook was given is kept, unnarrowed, in acs_given_path (and
# ACS_HOOK_GIVEN_PATH across the restart under bash -p): the agent's commands
# run with it, and the pre-tool-use hook reads it to classify them.
case $- in *p*) acs_given_path=${ACS_HOOK_GIVEN_PATH-${PATH-}} ;; *) acs_given_path=${PATH-} ;; esac
ACS_HOOK_GIVEN_PATH=$acs_given_path
export ACS_HOOK_GIVEN_PATH
acs_project=${CLAUDE_PROJECT_DIR:-${CLAUDE_PLUGIN_ROOT:-$PWD}}
case $acs_project in /*) ;; *) acs_project=./$acs_project ;; esac
acs_project=$(cd -P -- "$acs_project" 2> /dev/null && pwd -P && printf x) && acs_project=${acs_project%??} || acs_project=
acs_home=$(unset HOME; acs_tilde=~; case $acs_tilde in (/*) cd -P -- "$acs_tilde" 2> /dev/null && pwd -P && printf x ;; esac) && acs_home=${acs_home%??}
case $acs_home in "") ;; *) case $acs_home/ in "$acs_project"/*) acs_project= ;; esac ;; esac
acs_rest=${PATH:-}:
acs_path=
while :; do
  case $acs_rest in "") break ;; esac
  acs_entry=${acs_rest%%:*}
  acs_rest=${acs_rest#*:}
  case $acs_entry in /*) ;; *) continue ;; esac
  acs_entry=$(cd -P -- "$acs_entry" 2> /dev/null && pwd -P && printf x) || continue
  acs_entry=${acs_entry%??}
  case $acs_entry/ in "${acs_project:-//}"/*) continue ;; esac
  acs_path=${acs_path:+$acs_path:}$acs_entry
done
PATH=${acs_path:-/dev/null}
export PATH
# END start-path
case $- in *p*) ;; *) exec bash -p "$0" "$@" ;; esac
# End the checkpoint marker's validity at an execution boundary, after which
# an earlier checkpoint authorises nothing (STANDARD 1.2.0 §5.18.6). The
# boundaries are the end and the start of a turn and of a session: hooks.json
# runs this hook on Stop, on StopFailure (an API error ended the turn, and
# Stop does not run), on UserPromptSubmit (a new turn starts: this also ends
# a marker a turn left when it was interrupted or the session was killed),
# on SessionStart and on SessionEnd. The scope is the project directory, so a
# boundary of any session in it ends the marker.
#
# It files .claude/checkpoint.ok under .claude/checkpoints/ended/ (or removes
# it, when it is not a regular file or cannot be moved), and keeps
# .claude/checkpoints/used/ and ended/, and the commits a rollback looks up
# (<git dir>/acs/checkpoints/commits/): a checkpoint whose validity ended can
# still be restored. It always exits 0: a Stop hook that exits 2 would stop
# Claude from stopping, and a UserPromptSubmit hook that exits 2 would refuse
# the prompt.
set -uo pipefail

cat > /dev/null 2>&1 || true

if [[ -n "${CLAUDE_PROJECT_DIR:-}" ]]; then
  claude_dir="${CLAUDE_PROJECT_DIR}/.claude"
elif [[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]]; then
  claude_dir="${CLAUDE_PLUGIN_ROOT}/.claude"
else
  claude_dir="$(pwd)/.claude"
fi
marker="${claude_dir}/checkpoint.ok"
ended_dir="${claude_dir}/checkpoints/ended"
if [ -f "$marker" ] && [ ! -L "$marker" ]; then
  (umask 077 && mkdir -p "$ended_dir") 2>/dev/null || true
  if ended=$(mktemp "${ended_dir}/turn-ended.XXXXXX" 2>/dev/null) && mv -f "$marker" "$ended" 2>/dev/null; then
    exit 0
  fi
  rm -f "${ended:-}" 2>/dev/null || true
fi
rm -f "$marker" 2>/dev/null || true
exit 0
