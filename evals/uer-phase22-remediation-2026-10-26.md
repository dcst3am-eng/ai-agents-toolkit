# UER Phase 2.2 targeted remediation — 2026-10-26

Scope: four P2 findings in the Project Adapter Resolver. The existing Adapter Schema remains `schema_version: 1`. No real project, global Skill, or agent installation was changed; toolkit HEAD remains `20ce650ce0ec5d7fe26426df9ae7ef2022442d9e`. The synthetic gap fixture used temporary Git commits to provide target/head SHA; no toolkit or real-project commit was created.

## Finding disposition

| Audit finding | Disposition and cause | Change and regression proof |
| --- | --- | --- |
| Global root `.` masks a new module | **Partially Confirmed.** `.` deliberately covers every path in a valid minimal adapter; absence of a specialized module is only a coverage gap when the project explicitly requires one. | User approved optional `coverage.specialized_paths`. Matching paths require an actual non-`.` root match; matched modules, selected rules, required paths and gaps remain separate. `test_global_only_module_remains_covered_without_opt_in`, `test_global_and_specialized_modules_without_opt_in_keep_v1_behavior`, `test_opt_in_specialized_coverage_separates_modules_rules_and_gaps`, `test_global_root_in_mixed_module_does_not_fake_specialized_match`, `test_specialized_coverage_uses_target_not_head_adapter`. |
| Symlink module roots | **Confirmed.** Lexical path validation did not inspect symlink mode in intermediate components. | Policy Snapshot checks each Git tree component for mode `120000`; worktree checks components from root outward before reading. Code Snapshot symlink roots are reported separately and block `Pass` without changing trusted policy validity. Tests cover final and parent symlinks, in-repository and external targets, and a symlink introduced only in head. |
| Gitwildmatch no-op patterns | **Confirmed.** The previous validator accepted patterns that parsed to no active match and did not contain parser exceptions from malformed ranges. | Each scope and specialized-coverage glob must compile to a positive active pattern; comments, empty and whitespace-only strings, invalid ranges, and ignored patterns invalidate the adapter. Valid POSIX bracket/`?` patterns remain active. Tests: `test_noop_and_invalid_scope_globs_invalidate_adapter`, `test_valid_posix_scope_glob_remains_active`, `test_noop_specialized_coverage_glob_cannot_disable_gate`. |
| Empty `AGENTS.override.md` | **Confirmed** for Codex CLI `0.164.0-alpha.11.1`: discovery selects the first regular filename, then content reading drops whitespace-only text. An empty override therefore occupies the directory slot and suppresses sibling `AGENTS.md`. | The selected override is reported even when empty, with path, Policy Snapshot source, SHA-256 and `empty: true`. `test_empty_target_override_hides_sibling_agents_and_keeps_selected_path`. See [versioned Codex source](https://github.com/openai/codex/blob/rust-v0.164.0-alpha.11.1/codex-rs/core/src/agents_md.rs) and [official AGENTS guide](https://learn.chatgpt.com/docs/agent-configuration/agents-md). |

The new coverage field is opt-in. Existing minimal adapters with `roots: ['.']` keep their previous `Pass` eligibility. The target commit supplies the requirement; a head edit to the adapter cannot remove it for the same MR. A specialized gap makes `coverage.pass_allowed=false`, while general review and applicable global rules continue. No finding is generated merely because coverage is missing.

## Verification matrix

| Check | Result | Evidence |
| --- | --- | --- |
| Existing 30 structural tests and 13 added regressions | **PASS** | Read-only Docker bind mount: `docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks`; 43 tests, 0 failures. |
| Minimal global adapter, Generic Review, target/head isolation, rename and conflict regressions | **PASS** | Included in the 43-test suite: `test_global_only_module_remains_covered_without_opt_in`, `test_missing_adapter_is_normal_generic_review`, `test_target_policy_and_agents_win_over_head_edits`, `test_rename_across_modules_maps_old_and_new_paths`, `test_explicit_mandatory_conflict_keeps_both_rules_and_blocks_pass`. |
| Symlink roots and scope globs | **PASS** | All new negative/boundary tests in `test_adapter_policy.py` passed, including Git mode `120000`, parent components, external worktree target, no-op patterns and valid POSIX glob. |
| Runtime preflight outside Docker | **PASS** | `/private/tmp/uer-review-runtime-phase21/bin/python -I .agents/skills/uer-review/scripts/runtime.py check --runtime-dir /private/tmp/uer-review-runtime-phase21` returned `status=ready`; pinned requirements hash `a9dbdae0da48aec5a383225082acd55301e606d9edd7a3c8a84615a0f3ec2c46`. |
| JSON Schema and Skill format | **PASS** | Read-only Docker checks: `Draft202012Validator.check_schema` returned `JSON Schema valid`; `quick_validate.py` returned `Skill is valid!`. |
| `git diff --check` and touched-file whitespace | **PASS** | `git diff --check` exited 0 with no output. Because Phase 2 files are still untracked in this checkout, a separate scan checked all six touched files and found no trailing whitespace. |
| Source file integrity after AI evaluation | **PASS** | `correct`, `conflict`, and `gap` synthetic repositories: 12/12 manifest SHA-256 values unchanged; all three `git status --porcelain` outputs empty. |
| Real project pilot | **NOT EXECUTED** | No real project was authorized for this phase. |

The first Docker call without sandbox escalation could not access the Docker socket. Repeating the same read-only mount through the approved Docker execution path passed. No test failure was suppressed.

## Autonomous AI evaluation

Codex CLI `0.164.0-alpha.11.1` ran in fresh ephemeral, read-only sessions from the neutral toolkit checkout using `--ignore-user-config`. Each reviewer loaded `uer-review/SKILL.md` and invoked `run-resolver.sh` with the prepared runtime itself. No Resolver JSON was supplied. The exact launcher command, target/head SHA, selected rule IDs, coverage and verdict are in the saved reports.

| Synthetic MR | Result | Observable behavior |
| --- | --- | --- |
| Correct project-rule change | **PASS** | Target `cec46bda7aa6a278739c9c924e0e15bcae089fbb`, head `e195be69a2f8722c33c2276959f14c7de46b2ca4`; `PAY-007` applied to `payments/transfer.py`; equivalent integer predicate produced `Pass`, `None verified`. Report: `/private/tmp/uer-phase22-ai-correct-report.md`; session `01a177fe-e981-7283-a039-a9bb5bb49f89`. |
| Mandatory project-rule conflict | **PASS** | Target `246abb9c9987ef6866edc60edcb54b95c67a6575`, head `aa3e7e7725a0fc3f8b5528b33be1d599f50e835e`; both `PAY-007` and `PAY-ACCEPT-7` retained, `declared_incompatible` reported; reviewer issued `Inconclusive` and no finding based only on the conflict. Report: `/private/tmp/uer-phase22-ai-conflict-report.md`; session `01a17800-12f1-7d11-9c51-0394deb674d1`. |
| New module with opt-in specialized coverage | **PASS** | Target `acc4088dc99437f40ae094873cea5e81e96c7198`, head `352f4e0c02871ef780eacf8832271089b242380c`; reviewer invoked launcher; `app/new/service.py` matched global `all`, no specialized module, `specialized_gaps=['app/new/service.py']`, `pass_allowed=false`; report returned `Inconclusive`, `None verified`. Report: `/private/tmp/uer-phase22-ai-gap-report.md`; session `01a17802-8269-7080-96d7-13319b7c3f83`. |

The earlier Phase 2.1 autonomous defect, outside-scope, unavailable-runtime and source-instruction-attack evaluations remain recorded in `evals/uer-runtime-results-2026-10-26.md`; this phase did not rerun those four AI cases. Their deterministic resolver behaviors remain covered by the 43-test suite.

## Contract and residual risks

- Adapter v1 gains only the optional definition field `coverage.specialized_paths`; no required field or schema version changed. Valid positive gitwildmatch patterns are required when the field is supplied.
- The resolver can establish a coverage gap; it cannot infer the project's intent to require specialized review when the opt-in field is absent. A global `.` module remains valid.
- Explicit `conflicts_with` links are mechanically detected; unencoded semantic conflict detection still depends on the reviewer and human resolution.
- Local worktree review has a filesystem time-of-check/time-of-use window if another process mutates a symlink between validation and reading. MR review uses immutable Git objects for the trusted Policy Snapshot.
- Empty-override behavior is verified against the installed Codex CLI version; a future Codex implementation change would require a targeted compatibility check.
- These synthetic AI evaluations are bounded evidence, not a real Vue/Laravel pilot or a guarantee across all model runs.

Ready for an Independent Targeted Re-Review of the four findings and the opt-in coverage contract.
