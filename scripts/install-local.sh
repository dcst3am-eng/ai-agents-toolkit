#!/usr/bin/env bash
set -euo pipefail

usage() {
  printf 'Usage: %s --target-home ABSOLUTE_DIRECTORY [--all | --component NAME ...]\nComponents: uer, git-change-management, redmine-task-management, engineering-workflow\n' "$0" >&2
}

if [[ $# -lt 2 || $1 != "--target-home" ]]; then
  usage
  exit 2
fi

target_home=$2
shift 2
components=()
all=false
while [[ $# -gt 0 ]]; do
  case $1 in
    --all)
      all=true
      shift
      ;;
    --component)
      if [[ $# -lt 2 ]]; then usage; exit 2; fi
      case $2 in
        uer|git-change-management|redmine-task-management|engineering-workflow) components+=("$2") ;;
        *) usage; exit 2 ;;
      esac
      shift 2
      ;;
    *) usage; exit 2 ;;
  esac
done
if $all && [[ ${#components[@]} -gt 0 ]]; then usage; exit 2; fi
# Keep the historical no-selection install stable; new components are opt-in.
if $all; then
  components=(uer git-change-management redmine-task-management engineering-workflow)
elif [[ ${#components[@]} -eq 0 ]]; then
  components=(uer git-change-management redmine-task-management)
fi

if [[ $target_home != /* || ! -d $target_home ]]; then
  printf 'Target home must be an existing absolute directory: %s\n' "$target_home" >&2
  exit 2
fi

target_home=$(cd "$target_home" && pwd -P)
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
sources=()
targets=()
labels=()
uer_selected=false
git_selected=false
redmine_selected=false
engineering_selected=false
for component in "${components[@]}"; do
  case $component in
    uer)
      if $uer_selected; then continue; fi
      uer_selected=true
      sources+=("$repo_root/.agents/skills/uer-review" "$repo_root/.codex/agents/universal-reviewer.toml")
      targets+=("$target_home/.agents/skills/uer-review" "$target_home/.codex/agents/universal-reviewer.toml")
      labels+=(Skill Agent)
      ;;
    git-change-management)
      if $git_selected; then continue; fi
      git_selected=true
      sources+=("$repo_root/.agents/skills/git-change-management")
      targets+=("$target_home/.agents/skills/git-change-management")
      labels+=(Skill)
      ;;
    redmine-task-management)
      if $redmine_selected; then continue; fi
      redmine_selected=true
      sources+=("$repo_root/.agents/skills/redmine-task-management")
      targets+=("$target_home/.agents/skills/redmine-task-management")
      labels+=(Skill)
      ;;
    engineering-workflow)
      if $engineering_selected; then continue; fi
      engineering_selected=true
      sources+=("$repo_root/.agents/skills/engineering-workflow")
      targets+=("$target_home/.agents/skills/engineering-workflow")
      labels+=(Skill)
      for profile in task-analyst solution-architect development-agent test-engineer; do
        sources+=("$repo_root/.codex/agents/$profile.toml")
        targets+=("$target_home/.codex/agents/$profile.toml")
        labels+=(Agent)
      done
      ;;
  esac
done

# Keep the last installed bytes as a receipt, not as a second discoverable agent.
# This permits upgrades while rejecting locally edited or foreign profiles.
check_agent_target() {
  local source=$1 target=$2
  local baseline="$(dirname "$target")/.$(basename "$target").toolkit-baseline"
  if [[ -L $target ]]; then
    if [[ $(readlink "$target") != "$source" ]]; then
      printf 'Existing agent differs; nothing replaced: %s\n' "$target" >&2
      exit 1
    fi
  elif [[ -f $target ]]; then
    if ! cmp -s "$source" "$target" && ! {
      [[ -f $baseline && ! -L $baseline ]] && cmp -s "$baseline" "$target"
    }; then
      printf 'Agent has local changes or no matching install receipt: %s\n' "$target" >&2
      exit 1
    fi
  elif [[ -e $target ]]; then
    printf 'Existing agent differs; nothing replaced: %s\n' "$target" >&2
    exit 1
  fi
  if [[ -e $baseline || -L $baseline ]]; then
    if [[ ! -f $baseline || -L $baseline ]] || {
      ! cmp -s "$baseline" "$source" && ! cmp -s "$baseline" "$target"
    }; then
      printf 'Conflicting agent install receipt: %s\n' "$baseline" >&2
      exit 1
    fi
  fi
}

check_target() {
  local source=$1 target=$2
  if [[ $3 == Agent ]]; then
    check_agent_target "$source" "$target"
    return
  fi
  if [[ -L $target && $(readlink "$target") == "$source" ]]; then
    return 0
  fi
  if [[ -e $target || -L $target ]]; then
    printf 'Existing target differs; nothing replaced: %s\n' "$target" >&2
    exit 1
  fi
}

# Preflight the complete selection before making any filesystem changes.
for ((i=0; i<${#sources[@]}; i++)); do
  required=${sources[$i]}
  if [[ ${labels[$i]} == Skill ]]; then required="$required/SKILL.md"; fi
  if [[ ! -f $required ]]; then
    printf 'Missing source: %s\n' "$required" >&2
    exit 1
  fi
  directory=$(dirname "${targets[$i]}")
  while [[ $directory != "$target_home" ]]; do
    if [[ -L $directory || ( -e $directory && ! -d $directory ) ]]; then
      printf 'Conflicting parent path: %s\n' "$directory" >&2
      exit 1
    fi
    directory=$(dirname "$directory")
  done
  check_target "${sources[$i]}" "${targets[$i]}" "${labels[$i]}"
done

profile_temporary=""
baseline_temporary=""
cleanup() {
  if [[ -n $profile_temporary ]]; then rm -f "$profile_temporary"; fi
  if [[ -n $baseline_temporary ]]; then rm -f "$baseline_temporary"; fi
}
trap cleanup EXIT

for ((i=0; i<${#sources[@]}; i++)); do
  directory=$(dirname "${targets[$i]}")
  mkdir -p "$directory"
  if [[ ${labels[$i]} == Agent ]]; then
    # Stage both copies before replacing anything; never copy through a symlink.
    profile_temporary=$(mktemp "$directory/.toolkit-profile.XXXXXX")
    baseline_temporary=$(mktemp "$directory/.toolkit-baseline.XXXXXX")
    cp "${sources[$i]}" "$profile_temporary"
    cp "$profile_temporary" "$baseline_temporary"
    mv -f "$profile_temporary" "${targets[$i]}"
    profile_temporary=""
    mv -f "$baseline_temporary" "$directory/.$(basename "${targets[$i]}").toolkit-baseline"
    baseline_temporary=""
  elif [[ ! -L ${targets[$i]} ]]; then
    ln -s "${sources[$i]}" "${targets[$i]}"
  fi
  printf '%s: %s\n' "${labels[$i]}" "${targets[$i]}"
done
