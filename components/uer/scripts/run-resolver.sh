#!/usr/bin/env bash
set -euo pipefail

runtime_dir=${UER_REVIEW_RUNTIME_DIR:-$HOME/.local/share/uer-review/runtime-v1}
if [[ ${1:-} == --runtime-dir ]]; then
  if [[ $# -lt 3 ]]; then
    printf 'Usage: %s [--runtime-dir ABSOLUTE_DIRECTORY] {resolve|read} ARGS...\n' "$0" >&2
    exit 2
  fi
  runtime_dir=$2
  shift 2
fi
operation=${1:-}
if [[ $operation != resolve && $operation != read ]]; then
  printf 'Usage: %s [--runtime-dir ABSOLUTE_DIRECTORY] {resolve|read} ARGS...\n' "$0" >&2
  exit 2
fi
shift

if [[ ! -x $runtime_dir/bin/python ]]; then
  printf 'UER resolver runtime missing: %s\n' "$runtime_dir" >&2
  if [[ $operation == read ]]; then
    printf '%s\n' '{"status":"unavailable","diagnostics":[{"code":"runtime_missing","message":"Prepare the isolated resolver runtime before reading local policy"}]}'
  else
    printf '%s\n' '{"execution_mode":"generic","policy_status":"unavailable","coverage":{"global_checks":"preserved","project_policy":"unconfirmed","required_checks":"unconfirmed","unmapped_paths":[],"pass_allowed":false},"diagnostics":[{"code":"runtime_missing","message":"Prepare the isolated resolver runtime before review"}]}'
  fi
  exit 0
fi

component_scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
if resolver_output=$("$runtime_dir/bin/python" -I "$component_scripts/runtime.py" "$operation" --runtime-dir "$runtime_dir" -- "$@"); then
  if [[ $resolver_output == \{* ]]; then
    printf '%s\n' "$resolver_output"
    exit 0
  fi
fi
printf 'UER resolver runtime could not start or returned no JSON: %s\n' "$runtime_dir" >&2
if [[ $operation == read ]]; then
  printf '%s\n' '{"status":"unavailable","diagnostics":[{"code":"runtime_unstartable","message":"Prepared resolver runtime failed; inspect interpreter and reinstall explicitly"}]}'
else
  printf '%s\n' '{"execution_mode":"generic","policy_status":"unavailable","coverage":{"global_checks":"preserved","project_policy":"unconfirmed","required_checks":"unconfirmed","unmapped_paths":[],"pass_allowed":false},"diagnostics":[{"code":"runtime_unstartable","message":"Prepared resolver runtime failed; inspect interpreter and reinstall explicitly"}]}'
fi
