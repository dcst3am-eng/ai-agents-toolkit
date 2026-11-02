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

Paths are canonical, relative, and confined to Git root. No absolute path, `..`, URL, negated glob, or symlink reference is accepted. Every component of a module root is checked for symlink mode in the Policy Snapshot Git tree. In local `--worktree` mode, the resolver opens one Git-root directory descriptor, traverses relative components with no-follow directory opens, verifies object identity and type, and reads adapter, AGENTS, documentation, and optional Skill bytes from the opened file descriptor. A path change during opening or an in-place change detected during reading makes the relevant policy input unavailable; no path-based read follows an earlier check. If the required openat/no-follow APIs are unavailable, local policy remains unavailable rather than falling back to ordinary path reads. A Code Snapshot that replaces a trusted module root with a symlink leaves the target adapter valid but blocks `Pass` and emits `code_module_root_symlink`. Normative documentation and Skill files must exist as regular files in the Policy Snapshot. Verification `paths` must name an existing regular file or directory; verification declares availability, never a command. The resolver does not execute project content. Unknown fields, duplicate YAML keys, broken references, and duplicate IDs invalidate the entire adapter.

## Snapshots and execution

MR resolution reads the adapter, instructions, documentation, and Skills from the target commit SHA (Policy Snapshot) and compares base to head (Code Snapshot). Old paths of deletes and renames refer to base; new paths refer to head. The adapter candidate in head is validated separately when changed, but its rules and coverage requirements do not govern the same MR. In each directory, an existing `AGENTS.override.md` occupies the instruction slot even when empty; its path, source and SHA-256 are reported with `empty: true`, and sibling `AGENTS.md` is not selected. Local Worktree Review is Experimental and excluded from supported UER v0.1 scenarios. It uses the current checkout for both snapshots and records `worktree` provenance. The reader anchors each resolver invocation, but the checkout can change after it returns. The launcher's `read --repo ROOT --path RELATIVE_PATH --expected-sha256 DIGEST` operation safely opens a selected local AGENTS, documentation, or Skill file and returns its content only when its bytes still match the digest from resolution. This is an additive operation; existing `resolve` fields remain in place, and optional Skill entries additionally include their source and SHA-256. A `read` call carries a path and digest but is not bound to a particular `resolve` invocation; its result does not establish end-to-end local policy provenance. Supported v0.1 review uses fixed target/head Git SHAs and a trusted target Policy Snapshot.

The empty-override behavior follows [Codex CLI `0.164.0-alpha.11.1` source](https://github.com/openai/codex/blob/rust-v0.164.0-alpha.11.1/codex-rs/core/src/agents_md.rs): discovery selects the first regular candidate in a directory before the reader discards whitespace-only content. The [official AGENTS.md guide](https://learn.chatgpt.com/docs/agent-configuration/agents-md) states the filename precedence and that empty files add no instruction text; its wording alone does not distinguish sibling fallback from a claimed directory slot.

The review entry point is `components/uer/scripts/run-resolver.sh` relative to the Toolkit root. Resolve that root from the loaded Skill's real directory, including any installed symlink. The supported v0.1 invocation uses `resolve --base-ref BASE_SHA --policy-ref TARGET_SHA --head-ref HEAD_SHA` with fixed full Git SHAs; the `--worktree` example below documents only the Experimental interface. It runs with Git and a separately prepared isolated Python runtime. `components/uer/scripts/runtime.py prepare` is the explicit setup operation; it takes an absolute `--runtime-dir` outside the Git repository and an absolute `--python` path to Python 3.12. It creates a venv, installs exactly the versions in the toolkit's `components/uer/requirements.txt`, records their hash, and refuses to replace an existing incompatible path. Repeating preparation against a matching runtime is a no-op. Review never installs packages.

The default runtime path is `$HOME/.local/share/uer-review/runtime-v1`. `UER_REVIEW_RUNTIME_DIR` or the launcher's `--runtime-dir` selects another already prepared location. The launcher uses that venv's Python and performs preflight before calling the resolver. Missing or stale runtime returns `policy_status=unavailable` with `pass_allowed=false` and a diagnostic. Examples, from the toolkit or any directory:

```bash
bash /path/to/ai-agents-toolkit/components/uer/scripts/run-resolver.sh resolve \
  --repo /path/to/reviewed/repo --base-ref BASE_SHA \
  --policy-ref TARGET_SHA --head-ref HEAD_SHA

bash /path/to/ai-agents-toolkit/components/uer/scripts/run-resolver.sh resolve \
  --repo /path/to/reviewed/repo --base-ref BASE_SHA --worktree
```

The JSON result separates `execution_mode` (`generic` or `project_aware`), `policy_status` (`missing`, `valid`, `invalid`, `unavailable`, `incompatible`), and `coverage`. A missing adapter is normal Generic Review. An invalid, unavailable, or incompatible policy sets `coverage.required_checks=unconfirmed` and `coverage.pass_allowed=false`; general checks still proceed. An unmapped changed path, specialized coverage gap, Code Snapshot module-root symlink, or active conflict involving a mandatory rule also sets `pass_allowed=false`. The reviewer can report validated findings but cannot conclude `Pass` when required project coverage is unconfirmed.

`paths` lists selected module/rule/verification/Skill IDs, applicable target-snapshot instruction paths and hashes, and `code_source` per path. `policy` contains rule statements and source refs plus documentation path/hash refs. `conflicts` retains both rule IDs and records their sources, scopes, path, and reason; the resolver does not discard either. Human review is still needed to identify semantic contradictions in free text and to decide their effect on the conclusion.
