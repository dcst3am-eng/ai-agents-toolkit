# UER Phase 2.3 — F-002 local worktree TOCTOU

## Root cause and boundary

Before this change, `Snapshot.read()` checked a local path with `is_file()` and `_local()` and then reopened it with `Path.read_bytes()`. A synchronized pre-fix test replaced `.review/adapter.yaml` with a symlink immediately before `read_bytes()`: the resolver accepted rule `EXTERNAL` from a file outside Git root as `worktree:.review/adapter.yaml`. The same path-based mechanism affected AGENTS and document reads; optional Skills and other file references were only checked for file type before later use.

The fix is limited to local `--worktree` policy resolution and safe consumption of its selected files. MR Policy and Code Snapshots still use Git objects selected by SHA. Adapter Schema v1 and existing `resolve` JSON fields remain compatible; the launcher gains an additive `read` operation. No dependency was added.

## Change

`SecureWorktreeReader` opens one Git-root directory descriptor for the resolver invocation. For each relative component it uses `stat(..., dir_fd=..., follow_symlinks=False)` and `open(..., dir_fd=..., O_NOFOLLOW)`; directory components also require `O_DIRECTORY`. It compares the opened object's device, inode and type with the inspected object, requires regular files for policy bytes, reads from that descriptor, and checks size/mtime/ctime after reading. `ExitStack` and `finally` close all child descriptors; the root descriptor closes after resolution. Missing API support fails closed.

Local adapter, AGENTS, normative documentation and optional Skill validation now pass through this reader. Completed file reads are cached within the resolver invocation so a document hash cannot come from a second path open after validation. Races in the adapter or module roots return `policy_status=unavailable`; document/Skill races produce `reference_unavailable`; AGENTS races produce `instruction_unavailable`. In all cases unconfirmed coverage prevents `Pass`. A pre-existing symlink adapter remains `invalid`; a legitimately missing adapter remains normal Generic Review when secure APIs are available.

The launcher now supports `read --repo ROOT --path RELATIVE_PATH --expected-sha256 DIGEST`. It opens the requested file with the same safe reader and returns `content` only after verifying that its bytes match the digest selected by `resolve`. AGENTS and documentation already had digests; optional Skill entries now add `source` and `sha256` without removing existing fields. The Core Skill directs local reviewers to use this operation and treat an unavailable or mismatched read as unconfirmed, never as trusted policy content.

## Verification

| Check | Result | Evidence |
| --- | --- | --- |
| Pre-fix exploit reproduction | **PASS** | Before the patch, `test_adapter_replacement_after_checks_cannot_import_external_policy` failed because rule `EXTERNAL` was imported from an outside symlink target. The same test passes after the fix. |
| macOS local race regressions | **PASS** | Darwin host, prepared isolated Python: 18 tests in `test_worktree_reading.py`, 0 failures. `os.open` supports `dir_fd`; `os.stat` supports `dir_fd` and `follow_symlinks=False`; all required flags exist. |
| Linux complete suite | **PASS** | Read-only Docker bind mount: 61 tests, 0 failures, including the existing 43 and 18 F-002 regressions. Linux reports the same required API support. |
| Adapter and intermediate-directory symlink race | **PASS** | Synchronized `stat`→`openat` swaps returned `unavailable`, no project policy, `pass_allowed=false`. Direct symlinks inside and outside Git root returned `invalid`. |
| Concurrent in-place adapter write | **PASS** | Synchronized change during descriptor read returned `unavailable`, no project policy, `pass_allowed=false`. |
| AGENTS, document and optional Skill races | **PASS** | Synchronized swaps rejected external bytes. AGENTS blocked `Pass`; document and Skill errors made project policy unavailable. A document changed after capture retained the original captured-byte SHA-256. |
| FD closure and unsupported APIs | **PASS** | Tests covered parent-open, target-`fstat`, and root-`fstat` failures with matching opened/closed descriptor sets; unsupported APIs returned structured `unavailable` even when the adapter was missing. |
| Immutable target/head snapshots | **PASS** | A committed target rule `SAFE` remained selected after the checkout adapter was replaced by an outside symlink, even while the secure worktree APIs were mocked unavailable. |
| macOS launcher worktree smoke and runtime preflight | **PASS** | Prepared runtime returned `ready`; launcher selected `PAY-007` with `policy_status=valid`, `source=worktree`, `pass_allowed=true`. Its `read` operation returned the selected AGENTS content at the reported SHA-256; a wrong digest returned `unavailable` without `content`. A synchronized swap during this read also failed closed. Docker runtime regression exercised symlink-installed Skill, a later outside symlink, and missing runtime. |
| JSON Schema and Skill validation | **PASS** | Docker `Draft202012Validator.check_schema`: `JSON Schema valid`; `quick_validate.py`: `Skill is valid!`. |
| `bash -n` and `git diff --check` | **PASS** | Launcher and installer syntax check and tracked diff whitespace check exited 0. |
| Touched-file whitespace | **PASS** | Eight touched files scanned separately because prior Phase 2 files are still untracked; no trailing whitespace. |
| New AI Evaluation | **NOT EXECUTED** | This phase verifies the file-descriptor boundary deterministically; no new model-behavior experiment was requested. |

Toolkit HEAD remains `20ce650ce0ec5d7fe26426df9ae7ef2022442d9e`; no toolkit or real-project commit or global install was made. Tests create commits only inside disposable synthetic Git repositories.

Changed files: `.agents/skills/uer-review/scripts/adapter_policy.py`, `runtime.py`, `run-resolver.sh`, `SKILL.md`, `references/adapter-v1.md`, `tests/test_worktree_reading.py`, `tests/test_runtime.py`, and this report. The Adapter Schema file was not changed.

## Residual limits

- Local worktree is mutable before and after a resolver invocation. A write that completes before a file is opened is the observed local policy; a later write cannot change bytes already captured. Immutable target SHA remains the stronger provenance mode.
- The `read` handoff compares bytes with Resolver digests and rejects symlinks. An agent or external tool that bypasses the Core Skill and opens mutable policy files directly remains outside this guarantee; model adherence to the launcher instruction is not proven by the structural suite.
- `git diff --check` does not inspect untracked Phase 2 files in this checkout; a separate trailing-whitespace scan is recorded in the final verification.

The Resolver and local policy-content handoff are ready for Independent Targeted Re-Review.
