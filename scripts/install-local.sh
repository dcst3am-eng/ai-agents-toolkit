#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 || $1 != "--target-home" ]]; then
  printf 'Usage: %s --target-home ABSOLUTE_DIRECTORY\n' "$0" >&2
  exit 2
fi

target_home=$2
if [[ $target_home != /* || ! -d $target_home ]]; then
  printf 'Target home must be an existing absolute directory: %s\n' "$target_home" >&2
  exit 2
fi

target_home=$(cd "$target_home" && pwd -P)
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
skill_source="$repo_root/.agents/skills/uer-review"
agent_source="$repo_root/.codex/agents/universal-reviewer.toml"
skill_target="$target_home/.agents/skills/uer-review"
agent_target="$target_home/.codex/agents/universal-reviewer.toml"

for source in "$skill_source/SKILL.md" "$agent_source"; do
  if [[ ! -f $source ]]; then
    printf 'Missing source: %s\n' "$source" >&2
    exit 1
  fi
done

for directory in "$target_home/.agents" "$target_home/.agents/skills" "$target_home/.codex" "$target_home/.codex/agents"; do
  if [[ -L $directory || ( -e $directory && ! -d $directory ) ]]; then
    printf 'Conflicting parent path: %s\n' "$directory" >&2
    exit 1
  fi
done

check_target() {
  local source=$1 target=$2
  if [[ -L $target && $(readlink "$target") == "$source" ]]; then
    return 0
  fi
  if [[ -e $target || -L $target ]]; then
    printf 'Existing target differs; nothing replaced: %s\n' "$target" >&2
    exit 1
  fi
}

check_target "$skill_source" "$skill_target"
check_target "$agent_source" "$agent_target"

mkdir -p "$target_home/.agents/skills" "$target_home/.codex/agents"

if [[ ! -L $skill_target ]]; then
  ln -s "$skill_source" "$skill_target"
fi
if [[ ! -L $agent_target ]]; then
  ln -s "$agent_source" "$agent_target"
fi

printf 'Skill: %s\nAgent: %s\n' "$skill_target" "$agent_target"
