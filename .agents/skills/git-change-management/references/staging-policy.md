# Safe staging policy

## Inventory first

Before changing the index, inspect repository root/worktree, current branch, `git status --porcelain=v1 --untracked-files=all`, and `git diff --cached`. Record which changes predate the agent's implementation. A pre-existing staged path is **not automatically part of this task**, even if its filename looks relevant.

Do not accidentally operate in a parent repository, a nested repository, a submodule, or a linked worktree other than the intended one.

## What belongs in Git

**Usually include when required by the task:** application source, tests/fixtures, migrations, necessary configuration, schemas, shared documentation, intentional infrastructure changes, and reproducible dependency manifests and lockfiles (for example, `composer.lock` or `package-lock.json` if the repository tracks them and dependency updates are intended).

**Usually exclude unless explicitly justified:** local analysis plans or experiment notes, ephemeral agent scratch files, temporary prompts, personal TODOs, unapproved drafts, runtime logs, coverage reports, build outputs, caches, `.env` and variants containing values, credentials, tokens, dumps, IDE-local settings, generated debug fixtures, and unrelated user changes.

The filename alone is not sufficient. Evaluate whether the artifact has ongoing value for teammates, build reproducibility, operations, future development, or auditability. Shared engineering decisions or accepted permanent design documents may be legitimate tracked deliverables. Do not force-add ignored content without separate approval. Do not silently edit `.gitignore` merely to hide local artifacts.

## Path- and hunk-scoped staging

- Newly created project file: `git add -- src/path/new-file.php`.
- Modified task-owned file: `git add -- src/path/existing-file.php` after inspecting the diff.
- Modified file that mixes unrelated edits: use `git add -p -- src/path/existing-file.php` or an equivalent **reviewed hunk-scoped** staging operation. If safe separation is not possible, ask.
- Intentional deletion: stage only that deletion after confirming it is in scope; `git add -- old/path.php` can stage a tracked deletion.
- Never stage recursively from repository root; never use a global add command, even when it looks convenient.
- When an agent edits a staged file again, re-inspect and restage only the intended final content. Staging holds a snapshot, not an automatic mirror of the working tree.

## Before any commit

Inspect `git diff --cached --name-status`, `git diff --cached`, and `git diff --cached --check`. Check for accidental secrets, personal data, debug instrumentation, credentials, binary files, generated content, and unrelated edits. Distinguish staged from unstaged edits in the same path. If pre-existing staged hunks or another task's changes are present, stop and seek instruction. Do not run `git reset`, `git restore --staged`, or other index manipulation on user-owned changes without approval.

Do not falsely report that all files are included if some intended changes remain unstaged. Conversely, do not stage changes merely to achieve a clean `git status`.
