---
name: git-change-management
description: Govern Git changes whenever implementing tasks, creating repository files, staging changes, preparing commits, or pushing. Stage only durable task-related work, resolve commit branches from Redmine tasks or explicit user instructions, and require explicit permission for commit and push.
---

# Git Change Management

Apply this skill in **every Git-backed implementation task**, even if the user has not asked for a commit. The skill governs staging, task-branch resolution, commit proposals, and publication. It never overrides stronger repository policies.

## Non-negotiable authority rules

1. **Staging is allowed** for clearly task-owned, repository-worthy changes after checking the existing index. Staging does not authorize a commit.
2. **Never commit without explicit, scope-specific user authorization.** An initial instruction to commit once the named task is complete counts; otherwise present a proposal after the implementation stage and request confirmation. Completion, passing tests, or approval to proceed to the next stage is not commit authorization. One authorization permits one commit, unless the user explicitly approves a multi-commit plan.
3. **Never push without explicit user authorization for push.** Commit permission never implies push permission. A single instruction may explicitly authorize both operations, but they remain separate actions.
4. The restrictions apply equally to shell Git commands, Git APIs, IDE integrations, and MCP tools. Do not circumvent them by creating commits remotely or through other agents.
5. Never force-push, amend, rebase, reset, cherry-pick, clean, stash, discard changes, or bypass hooks unless the user separately authorizes the relevant operation and its impact is understood. Never bypass checks just to make a commit succeed.
6. Never use `git add .`, `git add -A`, `git commit -a`, broad pathspecs, or `git add -f` as a shortcut. Use deliberate file and, when necessary, hunk selections.

## Step 1 — Establish repository and branch context

Before the first Git modification, determine the correct repository/worktree, current branch, HEAD, and the initial working-tree/index state. Distinguish pre-existing user changes (staged, unstaged, untracked) from the agent's changes. Preserve the user's staged content, including index hunks; do not assume a staged file belongs to the current task.

Resolve the commit target before staging for the commit:

- **Known Redmine task ID.** Use exactly `iss_<positive decimal task number>`, for example `iss_12312312`. If already on that branch, stay there. If currently on another branch, including `iss_<other number>`, find and switch to the exact target branch. Create it from the established base if it does not exist. Ask if the user explicitly names a different target in the same request or if verified task IDs conflict.
- **No known Redmine task ID.** If the user specifies the target by name or explicitly asks to commit on the current branch, use that branch, including `main` when project rules permit it. If the user did not specify a target, ask which branch to commit to, even if the current branch matches `iss_<number>`. Do not guess a task ID from the current branch or treat it as implicit branch selection.

When a switch is needed, look for the exact local branch and, if absent, check for the exact branch on the applicable remote. Use the existing local branch or create a local tracking branch from the verified remote branch. Create a new branch only when the target is absent and its base is clear. Before creating any branch, tell the user its exact name and the ref it will start from. Ask if the remote or base is ambiguous. Preserve pre-existing work and the index. Switch or create the branch when Git can do so safely and the task changes can be isolated from unrelated changes. Ask when conflicts, another worktree, or mixed changes prevent safe placement. Never overwrite an existing branch or commit on detached HEAD. Follow applicable repository branch policies and surface conflicts with the requested target.

## Step 2 — Keep the index meaningful during implementation

Read [staging-policy.md](references/staging-policy.md). As durable implementation artifacts are created, stage only relevant, task-owned files explicitly (`git add -- path/to/file`). Include necessary tracked modifications and deletions in the eventual candidate set; never treat the task as only newly added files. Use hunk staging if one file mixes task changes with unrelated user changes.

Keep exploratory notes, local plans, drafts, prompts, scratch scripts, debug output, caches, dumps, personal settings, environment files, credentials, generated artifacts, and unrelated modifications out of the index **unless the user deliberately designates an artifact as a shared repository deliverable**. A plan or document intentionally meant for ongoing team use can belong in Git.

At a task checkpoint, inspect the exact staged diff, compare it with the requested outcome, and check for secrets and accidental artifacts. Existing staged changes outside the task are a stop condition for committing; do not silently unstage or include them.

## Step 3 — Prepare the commit (no commit yet)

Read [commit-policy.md](references/commit-policy.md). Describe **what changed in behavior or capability, why, and what other layers were affected**, not which filenames changed. Base every assertion on the actual diff, tests, and task requirements; do not invent filters, tests, dependencies, or integrations.

Use a clear subject and an optional explanatory body. For a known Redmine task, include exactly one standalone final reference line, separated by a blank line:

`refs #<task_number> BUGID: <task_number>`

Both IDs must exactly match the positive decimal number in `iss_<task_number>`. Without a known Redmine task, follow the repository's message conventions and do not invent a task reference. Prefer Russian for the human-readable summary/body when that matches the project's language; preserve technical names as needed.

Present the proposed commit scope, selected files or hunks, meaningful message, tests/limitations, branch, and task ID when known. If commit permission has not already been explicitly granted, ask for it now and stop before `git commit`.

## Step 4 — Commit only with scoped permission

Immediately before a permitted commit, recheck the selected branch, task ID when known, index contents, unexpected staged files, and final diff. Run relevant risk-based checks and at least:

- `git status --short`
- `git diff --cached --stat`
- `git diff --cached --check`
- `git diff --cached`

Run the optional deterministic validator before committing when Python 3 is available:

Run from the target Git repository. Resolve the real directory of this loaded skill, including any installed symlink; the Toolkit root is three parents above that directory. The helper lives in `components/git-change-management/scripts/` under that root:

- For a known Redmine task, run `python3 /absolute/path/to/ai-agents-toolkit/components/git-change-management/scripts/preflight.py --message /path/to/proposed-message.txt`.
- Without a known Redmine task, pass `--branch <confirmed-target-branch>` with the same command to verify the selected branch and check the message without requiring a task reference.

This validator checks structural Git invariants; it does **not** verify semantic message quality, code correctness, authorization, or absence of secrets. These require agent review. Renew approval only for a material change to the authorized scope, staged content, or resolved target. Selecting or switching to the target under Step 1 is covered by the original commit authorization.

Create only the approved commit, without `--no-verify`, `--amend`, or extra implicit commits. On hook failure, explain the cause; do not bypass the hook. Confirm the resulting commit SHA and subject. Leave unapproved work untouched and unpushed.

## Step 5 — Push only on explicit request

On a separate explicit push instruction, verify branch, remote/upstream destination, pushed commit range, and absence of unexpected local commits. Do not push unrelated history or other branches. If upstream choice is ambiguous, ask. Never use `--force` or `--force-with-lease` without explicit separate authorization. Report destination and result; do not automatically open a merge request or update Redmine unless separately authorized.

## Completion report

Report compactly: `branch`, `Redmine task` when known, files/hunks staged and intentionally excluded, validation/test status, proposed or created commit message, resulting SHA if committed, and push status (`not requested`, `pending`, or completed). Distinguish `staged`, `committed`, and `pushed`; never claim a step that did not happen.
