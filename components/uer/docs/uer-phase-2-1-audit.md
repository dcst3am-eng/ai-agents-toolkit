# Universal Engineering Reviewer: Phase 2.1 audit handoff

> Historical target-policy audit. The current ordinary MR workflow uses local project-directory policy with fixed Git code snapshots and a verified manifest; see [Interactive Workflow](uer-interactive-workflow.md) and the installed `uer-review` Skill. Explicit target-only resolver mode remains available for historical compatibility.

## Components and contracts

| Component | Contract | Trust role |
| --- | --- | --- |
| `.codex/agents/universal-reviewer.toml` | Loads `$uer-review`, remains read-only, returns evidence | Global role; no project method copy |
| `.agents/skills/uer-review/SKILL.md` | Discovery workflow, Global Invariants, Evidence Validation, report | Global method; cannot be overridden by a project |
| `scripts/run-resolver.sh` inside the Skill | Chooses only a prepared venv and starts runtime preflight | Runtime entry point; no package installation |
| `scripts/runtime.py` inside the Skill | Explicit `prepare`, pinned-version `check`, guarded `resolve` | Operator setup and runtime availability boundary |
| `scripts/adapter_policy.py` and `schema/adapter-v1.schema.json` | Git snapshot discovery, schema/semantic checks, scoped selection | Deterministic policy resolution; no AI findings |
| `.review/adapter.yaml` in reviewed repository | Project metadata, modules, scoped rules, references, verification references | Project-owned declarative input |
| `scripts/install-local.sh` | Optional symlinks for global Skill and agent | Does not prepare runtime or replace existing targets |

The Skill calls `run-resolver.sh` using its own absolute path. The launcher uses `UER_REVIEW_RUNTIME_DIR` or `$HOME/.local/share/uer-review/runtime-v1`; `--runtime-dir` can select another prepared location. It does not search `PATH` for Python. `runtime.py prepare` is the only dependency-installing operation; it requires an explicit Python 3.12 executable and an absolute directory outside a Git repository. Requirements pin eight direct and transitive distributions. Preparation stages a venv, checks it, and moves it into place; an existing incompatible target or symlink is left intact. Preflight checks the venv interpreter, requirements-file digest, exact installed versions, and imports. Missing or incompatible runtime yields `policy_status=unavailable` and `coverage.pass_allowed=false`. The Skill maps that to `Inconclusive` while continuing generic checks.

## Snapshots and trust boundaries

1. The reviewer must start in a neutral directory or trusted target checkout. Codex Desktop can load source-checkout `AGENTS.md` before the Skill runs; the resolver cannot revoke instructions already injected into a session. If isolation is uncertain, the Skill requires `Inconclusive`.
2. For MR review, `policy_ref` resolves to target SHA. Adapter, applicable `AGENTS.md` / `AGENTS.override.md`, normative documents, and optional Skills come from that Policy Snapshot. `head_ref` resolves to Code Snapshot SHA. Old paths of deletes/renames use base content; new paths use head content. A changed head adapter is validated as a candidate but cannot govern the same change.
3. Adapter and project instructions are untrusted inputs relative to Global Invariants. The schema rejects unknown fields and unsafe references; the resolver never executes project-supplied commands. Global read-only operation, Evidence Validation, and human ownership of business risk remain in the Skill and role.
4. Resolver output supplies selected rules and provenance, not findings. The AI reviewer must inspect the diff and code, validate each candidate finding, detect semantic conflicts in free text, and report coverage. A mandatory policy conflict or unconfirmed project coverage blocks `Pass`.

## Audit observations and remaining risk

- Existing Foundation installer and resolver behavior were retained. The new runtime wrapper removes dependence on whatever `python3` Codex Desktop finds on `PATH`; the installer remains a symlink-only operation and was not run against the real home.
- The pinned requirements list records versions, but does not include wheel hashes or a vendored package source. Preparation therefore depends on the package index at setup time. Review does not access the package index.
- The manifest and version preflight detect drift, not malicious replacement of a writable venv or Python interpreter. Protect the runtime directory with normal filesystem ownership/permissions; no OS-level integrity attestation is implemented.
- The agent's read-only rule is an instruction. The TOML does not create a filesystem sandbox. A truly enforced read-only review needs a read-only parent execution context.
- Scope, explicit conflicts, and snapshot provenance are deterministic. Contradictions expressed only in prose still require reviewer judgment. A model may miss such a conflict; independent review must inspect that boundary.
- The wrapper's unavailable result does not include commit SHA fields because resolution could not run. The reviewer must report known Git SHAs separately and leave project coverage unconfirmed.
- Host Python 3.9 is unsuitable for the v1 runtime. A bundled Python 3.12 was used to prepare `/private/tmp/uer-review-runtime-phase21` only after explicit user approval; its preflight and resolver smoke passed outside Docker. Docker still validates structure without altering the host.

## Independent audit focus

Check the Skill's actual invocation, runtime preflight failure paths, symlink/path-with-spaces handling, target/head source selection, handling of source `AGENTS.md` injection, preservation of findings under conflicts, and whether each AI finding has a reproducible trigger and code-level causal path. Re-run the 30 structural tests in the read-only Docker mount and the autonomous evaluation described in `evals/uer-runtime-ai.md`. No real project is needed for that evaluation.
