# UER v0.1 Foundation closure and Phase 3 handoff

Date: 2026-10-26. Toolkit baseline before the proposed commit: `20ce650ce0ec5d7fe26426df9ae7ef2022442d9e` (`main`). This document records the scope decision and the working-tree candidate; it is not a release tag, baseline commit, or evidence of a real-project pilot.

## Scope decision

| Area | v0.1 status | Boundary |
| --- | --- | --- |
| Git Snapshot Review | Supported | Fixed full `BASE_SHA`, trusted target `TARGET_SHA` as Policy Snapshot, and reviewed `HEAD_SHA` as Code Snapshot. The target policy must be an owner-approved commit, not policy introduced by the reviewed head. |
| Generic Review without an adapter | Supported within Git Snapshot Review | Missing `.review/adapter.yaml` is reported as `policy_status=missing`; evidence validation and the report still apply. |
| Project-Aware Review with Adapter v1 | Supported within Git Snapshot Review | Adapter, target instructions, documents and optional Skills come from the trusted Policy Snapshot. Head adapter changes are candidates only. Resolver coverage and conflict gates apply. |
| Local Worktree Review | Experimental; excluded from supported v0.1 scenarios | Mutable checkout and separate `resolve`/`read` operations do not provide a proven end-to-end policy handoff. A `read` call is not bound to the `resolve` invocation whose digest it receives. Do not use this mode for the v0.1 pilot or describe it as safe or complete. |

The final independent audit's F-001, F-002, F-003 and F-004 are accepted as fixed **within their verified scope** by the owner's decision. This closure does not extend that verdict to Experimental behavior. The unbound `read` observation remains a confirmed Local Worktree limitation; no protocol change is planned in this iteration. Global Invariants, Evidence Validation, immutable snapshot provenance, `coverage.pass_allowed` gating, and the read-only reviewer contract remain mandatory.

The report verdict is `Pass`, `Changes required`, or `Inconclusive` under the Core Skill. `Pass` is not project-owner acceptance. Missing trusted target provenance, uncertain instruction isolation, unavailable runtime, invalid/unavailable/incompatible policy, unconfirmed required coverage, or a required unresolved conflict must prevent a `Pass`. Validated findings remain visible even when the verdict is `Inconclusive`.

## Current working-tree inventory

At closure preparation, there were no staged files. `README.md` is modified relative to HEAD. The following files are untracked and constitute the proposed Foundation candidate:

- Method and role: `.agents/skills/uer-review/SKILL.md`, `.codex/agents/universal-reviewer.toml`.
- Adapter contract and implementation: `.agents/skills/uer-review/references/adapter-v1.md`, `.agents/skills/uer-review/schema/adapter-v1.schema.json`, `.agents/skills/uer-review/scripts/adapter_policy.py`, `.agents/skills/uer-review/scripts/run-resolver.sh`, `.agents/skills/uer-review/scripts/runtime.py`.
- Repository setup: `.gitignore`, `AGENTS.md`, `Dockerfile`, `requirements-resolver.txt`, `scripts/install-local.sh`.
- Audit and closure documents: `docs/uer-phase-2-1-audit.md`, `docs/uer-v0.1-foundation-closure.md`.
- Evaluation fixtures and records: `evals/prepare_runtime_cases.py`, `evals/uer-adapter-results-2026-10-26.md`, `evals/uer-adapter.md`, `evals/uer-phase22-remediation-2026-10-26.md`, `evals/uer-phase23-f002-remediation-2026-10-26.md`, `evals/uer-runtime-ai.md`, `evals/uer-runtime-results-2026-10-26.md`, `evals/uer-smoke.md`.
- Tests: `tests/test_adapter_policy.py`, `tests/test_foundation.py`, `tests/test_runtime.py`, `tests/test_worktree_reading.py`.

`README.md` adds the architecture, setup, testing, safety and v0.1 scope guidance. The untracked files add the reviewer method and role, Adapter v1 resolver and schema, isolated runtime launcher, temporary-home installer, synthetic tests and evaluation records. The code for Experimental Local Worktree Review remains in this candidate for traceability, but its presence does not make it a supported v0.1 path. No Foundation file is staged or committed.

## Artifact and secret check

The working tree contains ignored `.DS_Store` and `tests/__pycache__/` with Python bytecode. Neither appears in `git status --porcelain=v1 --untracked-files=all`; `.gitignore` excludes both. A filename scan found no `.env`, private-key, certificate, database or virtual-environment file in the repository. A pattern scan over visible text found no private-key blocks or common GitHub, GitLab, OpenAI, AWS or assignment-style secret tokens. This is a bounded local scan, not a claim that all possible secrets can be detected. Before any commit, review the exact staged diff and rerun the secret/artifact scan on the staged set.

## Fresh closure checks

- `docker build -t ai-agents-toolkit-checks .`: **PASS**. The image was built from this checkout.
- `docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks`: **PASS**, 61 tests, 0 failures. This includes Git Snapshot resolver, Foundation, runtime and Experimental worktree regression tests; passing worktree tests do not change its support status.
- Skill Creator `quick_validate.py` in the same Docker image with read-only mounts: **PASS** (`Skill is valid!`).
- `bash -n` on both shell entry points, `git diff --check`, and a text-file trailing-whitespace scan including untracked files: **PASS**.
- Local filename and text-pattern secret/artifact scans: **PASS within the bounded patterns described above**. Ignored Finder and Python cache files remain on disk and are excluded from the candidate.

These checks do not replace a Phase 3 run on a real Vue project. They do not independently reopen the owner's final audit verdict on F-001–F-004.

## Baseline commit proposal — not executed

Propose **one Foundation baseline commit** containing the exact modified and untracked source/document/test files listed above, with subject `docs(uer): establish v0.1 Git Snapshot baseline` (or a broader `feat(uer): establish v0.1 Git Snapshot baseline` if the owner wants the first implementation identified as a feature). Keep `.DS_Store`, `__pycache__`, temporary runtime directories and any real-project files outside the commit. Stage explicit paths, inspect `git diff --cached --stat` and `git diff --cached --check`, confirm the staged secret scan, then commit only after owner authorization. This proposal does not stage files or create a commit.

## Phase 3: safe read-only Vue pilot

1. Select one bounded, non-sensitive Vue change with a known expected contract and an owner-approved target commit. Record immutable full `BASE_SHA`, `TARGET_SHA`, `HEAD_SHA` and the repository URL/path. Ensure the target Policy Snapshot is trusted and was not supplied by the reviewed head. Do not use `--worktree` or an uncommitted diff.
2. Launch from a neutral directory or trusted target checkout so head/source `AGENTS.md` has not already been injected as session instructions. Use an enforced read-only parent execution context; the agent TOML is an instruction, not an OS sandbox. Use a separately prepared, checked Python 3.12 runtime; do not install dependencies during review.
3. Invoke `universal_reviewer` with the three SHAs. It must load the Core Skill itself and invoke `run-resolver.sh resolve --repo ROOT --base-ref BASE_SHA --policy-ref TARGET_SHA --head-ref HEAD_SHA`. Record the command, loaded Skill path, policy/code sources, selected rule IDs, conflicts and `coverage.pass_allowed`. If policy trust or isolation cannot be established, stop with `Inconclusive`.
4. Have the reviewer inspect the bounded diff, affected Vue contracts, callers and available tests. A finding needs a precise location, trigger, causal path, impact and evidence. Record checks actually run and any unavailable browser, API or project environment separately. Do not let the reviewer edit code, install packages, post comments, or accept business risk.
5. Independently compare project `git status` and selected source hashes before and after. Retain the Engineering Report and resolver evidence. The project owner reviews findings and decides any fixes or later rollout. A successful synthetic evaluation or read-only pilot does not establish production safety or authorize automatic merge.

The Phase 3 pilot remains **not executed** in this closure. No real Vue project, project adapter, external service or user home was changed here.
