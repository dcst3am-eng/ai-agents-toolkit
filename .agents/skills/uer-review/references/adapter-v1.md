# Project Adapter Contract v1

The Project Adapter is project-owned declarative review context. It is not an agent, a command runner, or a replacement for the global `uer-review` method. Place it at `.review/adapter.yaml` in the reviewed repository. The canonical schema is [adapter-v1.schema.json](../../../../components/uer/contracts/adapter-v1.schema.json) in the Toolkit UER component.

## Minimal adapter

```yaml
schema_version: 1
project:
  id: sample
  name: Sample project
modules:
  - id: project
    roots: ["."]
```

## Optional policy data

```yaml
documentation:
  - id: api-contract
    path: docs/api-contract.md
rules:
  - id: API-001
    category: business
    classification: invariant
    statement: An account response must not contain another tenant's data.
    scope:
      modules: [api]
      paths: ["app/api/**/*.php"]
    references: [api-contract]
    conflicts_with: [API-002]
verification:
  - id: api-tests
    kind: test
    paths: [tests/Feature/Api]
    scope:
      modules: [api]
extensions:
  skills:
    - id: api-context
      path: .agents/skills/api-context/SKILL.md
      scope:
        modules: [api]
```

`project` requires `id` and `name`. Each module requires a stable `id` and one or more directory `roots`. Optional `documentation`, `rules`, `verification`, and `extensions.skills` entries each require a stable ID. IDs are unique across those collections. `rules.category` is `engineering`, `architecture`, or `business`; `rules.classification` is `invariant`, `standard`, or `recommendation`. The first two are mandatory within scope; classification does not set finding severity. A project-wide invariant uses a module rooted at `.`. `rules.references` names documentation IDs. `conflicts_with` names other rule IDs and is symmetric for resolution even if declared on one side.

Projects that require explicit module coverage for selected source paths can opt in without changing the minimal adapter:

```yaml
coverage:
  specialized_paths: ["app/**", "services/**"]
```

For a changed path matching one of these patterns, at least one module root other than `.` must match that path. A global root still appears in `paths.<path>.modules`, and its rules still appear in `paths.<path>.rules`; it does not satisfy specialized coverage by itself. The result separately lists `coverage.specialized_required_paths` and `coverage.specialized_gaps`. A gap makes required coverage unconfirmed and blocks `Pass`. Without `coverage`, existing adapters retain their previous behavior, including a single global module rooted at `.`. Patterns should name only paths for which specialized coverage is genuinely required.

Every scoped item has nonempty `scope.modules` referencing defined module IDs. Optional `scope.paths` and `coverage.specialized_paths` use positive gitwildmatch patterns relative to Git root. Each pattern must parse into an active positive match; comments, blank/no-op patterns, and malformed patterns invalidate the adapter. A scoped item applies only when both module and path match. A file can match several modules, and all relevant items remain visible. There is no implicit priority between overlapping modules. A module root can be predeclared before a directory appears; an added path outside all roots is reported as unmapped and prevents an unconditional Pass.

Paths are canonical, relative, and confined to the verified project Git root. No absolute path, `..`, URL, negated glob, or symlink reference is accepted. Local project policy (`--project-policy`) and Experimental code-worktree review use one Git-root descriptor, no-follow traversal, checked object identity/type and descriptor reads for adapter, AGENTS, documentation and project Skills. A path swap or detected in-place change makes policy unavailable; unavailable secure APIs never fall back to ordinary path reads. Historical target-policy mode checks symlink modes in the Git tree. A Code Snapshot that replaces a selected module root with a symlink blocks `Pass` and emits `code_module_root_symlink`. Normative documentation and Skills must exist as regular policy files. Verification `paths` declare existing files/directories, never commands. Unknown fields, duplicate YAML keys, broken references and duplicate IDs invalidate the adapter.

## Snapshots and execution

Ordinary MR resolution adds `--project-policy`: adapter, instructions, documentation and scoped Skills come from the local project directory, including untracked/uncommitted policy files. Code still comes from fixed BASE/HEAD; dirty local source is not the reviewed code. Target SHA remains a revision anchor. The active rules need not exist in either MR branch. HEAD adapter changes are separately reported as candidates; they do not silently replace the selected local context. In each directory, `AGENTS.override.md` occupies the instruction slot even when empty and suppresses sibling `AGENTS.md`.

The local `policy_snapshot` reports `source: project_directory`, `sha: null`, target `anchor_sha` and a `project_policy` manifest containing absolute root, sorted file paths, hashes (or null for relevant absent paths) and a digest of the file list. Secure hash-bound `read` returns selected contents only when they still match. Persist the complete manifest in Review State and verify it before dependent writes; a single successful file read does not validate the whole handoff. Changed files or newly present instructions require re-resolution and evidence revalidation. Explicitly omitting `--project-policy` retains historical target-commit policy semantics. `--worktree` reviews local code as well as policy and remains Experimental.

The empty-override behavior follows [Codex CLI `0.164.0-alpha.11.1` source](https://github.com/openai/codex/blob/rust-v0.164.0-alpha.11.1/codex-rs/core/src/agents_md.rs): discovery selects the first regular candidate in a directory before the reader discards whitespace-only content. The [official AGENTS.md guide](https://learn.chatgpt.com/docs/agent-configuration/agents-md) states the filename precedence and that empty files add no instruction text; its wording alone does not distinguish sibling fallback from a claimed directory slot.

The review entry point is `components/uer/scripts/run-resolver.sh` relative to the Toolkit root. Resolve it from the loaded Skill's real directory, including installed symlinks. Ordinary MR review uses `resolve --base-ref BASE_SHA --policy-ref TARGET_SHA --head-ref HEAD_SHA --project-policy`; `--worktree` is the separate Experimental code interface. The launcher uses a separately prepared isolated Python runtime. `components/uer/scripts/runtime.py prepare` is explicit setup with an absolute external runtime directory and Python 3.12 executable; it installs pinned dependencies, records their hash and preserves incompatible existing paths. Review never installs packages.

The default runtime path is `$HOME/.local/share/uer-review/runtime-v1`. `UER_REVIEW_RUNTIME_DIR` or the launcher's `--runtime-dir` selects another already prepared location. The launcher uses that venv's Python and performs preflight before calling the resolver. Missing or stale runtime returns `policy_status=unavailable` with `pass_allowed=false` and a diagnostic. Examples, from the toolkit or any directory:

```bash
bash /path/to/ai-agents-toolkit/components/uer/scripts/run-resolver.sh resolve \
  --repo /path/to/reviewed/repo --base-ref BASE_SHA \
  --policy-ref TARGET_SHA --head-ref HEAD_SHA --project-policy

bash /path/to/ai-agents-toolkit/components/uer/scripts/run-resolver.sh resolve \
  --repo /path/to/reviewed/repo --base-ref BASE_SHA --worktree
```

The JSON result separates `execution_mode` (`generic` or `project_aware`), `policy_status` (`missing`, `valid`, `invalid`, `unavailable`, `incompatible`), and `coverage`. A missing adapter is normal Generic Review. An invalid, unavailable, or incompatible policy sets `coverage.required_checks=unconfirmed` and `coverage.pass_allowed=false`; general checks still proceed. An unmapped changed path, specialized coverage gap, Code Snapshot module-root symlink, or active conflict involving a mandatory rule also sets `pass_allowed=false`. The reviewer can report validated findings but cannot conclude `Pass` when required project coverage is unconfirmed.

`paths` lists selected module/rule/verification/Skill IDs, applicable instruction paths/hashes and `code_source` per path. `policy` contains rule statements and source refs plus documentation path/hash refs. Project-directory policy sources are distinct from code commit SHAs. `conflicts` retains both rule IDs and their sources, scopes, path and reason; human review still assesses semantic contradictions and their effect on the conclusion.
