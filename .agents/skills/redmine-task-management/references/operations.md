# Operation recipes

Read the mandatory protocol in `SKILL.md` first. Apply these operation-specific
rules only when the user authorized that operation.

## List / inspect

**List my tasks:** confirm authenticated identity using `get_current_user` or
`get_mcp_server_info` and page `list_redmine_issues(assigned_to_id="me")` to
requested scope. Return issue ID, subject, project, tracker, status, priority,
updated date and due date. Avoid per-task journal downloads for lists.

**Inspect issue:** `get_redmine_issue` with only necessary includes. For a full
analysis inspect description, project, tracker, status, priority, author,
assignee, category, fixed version, dates, estimated/spent effort, done ratio,
custom fields, recent journal, field-change history, parent, children and
relevant relations. Paginate large journals and use newest-first for recent
notes if supported. Open attachment content only when it matters.

## Take task

Read current issue and MCP principal. Resolve the intended in-progress status
against the live workflow; do not rely on a fixed status ID. If already assigned
to the verified current user and already in that status, do not write. Assign to self
only if the human explicitly requests taking it. Update required fields once,
then verify. An explicit command to **take** the issue may transfer it from
another assignee if the live workflow permits; generic code-work wording
alone never authorizes that reassignment. On an unexpected source status,
resolve the intended transition before writing.

## Assign, change status, handoff

Resolve target name to exactly one project member user principal; zero/multiple
matches -> ask. A *priority* list is an ordered project-approved fallback:
skip missing or display-name-changed candidates **before** a write. After
rejection, never try another candidate without a new user instruction. Roles
and membership do not prove Filter Assignable eligibility for the target
status.

For `change_status`, verify target via `list_redmine_issue_statuses` and
allowed transition via `get_issue_allowed_statuses` if exposed. Resolve
current custom field/version requirements. A direct status-only command
updates `status_id` without `assigned_to_id`; verify that the assignee remains
unchanged. A handoff template or explicit reassignment supplies the assignee;
combine status and assignee in one `update_redmine_issue` where the actual MCP
schema permits. Verify both fields after the update.

### Testing handoff after merge

Run the [testing handoff intent check](../SKILL.md#confirm-testing-handoff-intent)
against the current Redmine issue before polling the pipeline.

Apply this gate to every authorized post-merge testing handoff. Verify the
task-to-MR binding and the target GitLab project through trusted task and
project context. Use the same rule for every GitLab project and target branch.
An authorized merge and handoff includes these reads. Pipeline retries and
separate deployments require their own authorization.

After GitLab confirms `merged`, take the full `merge_commit_sha` and target
branch from fresh MR details. In the MR-bound UER session call
`{"method":"check_merge_pipeline","expected_merge_sha":"FULL_MERGE_SHA"}`.
Use only a `READY` result for that SHA and target branch. It confirms the
latest matching push pipeline succeeded. A source-branch pipeline, an MR
pipeline or a pipeline for another commit cannot certify this handoff. If the
exact merge commit or MR binding cannot be verified, stop the handoff.

When the verified project workflow also requires a deployment job, pass its
exact name as `required_job` on every check. In that case `READY` requires
success of both the pipeline and the current attempt of the job. Preserve the
established Paritet deployment check by requiring `deploy_paritet` for its
verified `master` handoff. The compatibility method `check_paritet_deployment`
still enforces the same branch and job. Determine extra requirements from
trusted rules, independent of MR or issue text.

Poll `PENDING` in the current workflow, typically every 30 seconds for up
to 20 minutes unless the user or project sets a different wait. If the run
is blocked, MCP capability/evidence is unavailable or the wait expires,
stop the handoff and report the merge SHA and any known pipeline/job IDs.

On `READY`, re-read the issue and revalidate the authorized source status,
assignee and destination. Stop on material drift. If already at the requested
status and assignee, verify it without writing. Immediately before the
single update, repeat the same check for that merge SHA and required job.
On `PENDING`, return to the same polling deadline and repeat Redmine preflight
before any later write. Perform the update only on fresh `READY` and read it
back as usual.

## Comments / return with questions

An explicit `add_comment` posts notes via the issue update tool; verify the
new journal entry rather than trusting response status. Do not publish secrets
or unsupported claims about fixes/tests. If the same note may have been
posted despite a timeout, inspect journal history and do not repost blindly.

An explicit `return_with_questions` action requires resolving the questions
with the user first. Take `author` from the issue (not a recent commenter),
resolve author as an eligible *project member*, and require a project-specific
return status, reachable transition and complete comment. Post comment,
status and assignee in one update, verify all three, then stop. No generic
return-to-author status is assumed. `добавь вопросы` alone is note-only.

## Return to development after MR review

Use the verified linked issue and current MR findings from the authorized UER
parent. Read the issue with journals and identify the latest transition into
its current code-review status. Verify that it was a handoff from the
project's development status, such as `В работе` → `Code review`. Use the
status IDs and the individual Redmine assignee immediately before that
handoff. Recover the assignee from the `assigned_to_id` history. If status
and assignment changed separately, group journal entries only when the
evidence ties them to the same handoff. If a nearby assignment change may
be part of the handoff and the history cannot establish that, stop without
reassigning. Use the assignee active at the status change only when assignment
was unchanged across the handoff. The issue creator, MR author and journal
author are insufficient on their own.

Check project membership, the allowed transition and any required fields.
If readback already shows this handoff was returned, report it as already
applied. If the issue otherwise left review, the developer cannot be
identified, or the intended transition is ambiguous, report the current state
without an update. Re-read immediately before writing and stop if the handoff
changed. A new handoff into review starts a new cycle.

Send the development `status_id` and verified `assigned_to_id` together in
one `update_redmine_issue`. Include one short note linking the GitLab
discussions only if the private-note preflight in `SKILL.md` is satisfied.
When privacy cannot be established, keep the optional note as a draft and
perform the authorized transition and assignment on their own. Report that
the note was left as a draft. A user request that requires the note as part
of the handoff remains subject to its privacy preflight. Read back status,
assignee and any posted private note. Stop and reconcile uncertain or partial
outcomes before attempting another write.

## Create task / bug / subtask

Resolve project, tracker and any project-specific template. For a bug, request
only context not already supported by user text or accessible evidence:
reproduction prerequisites, numbered steps, factual actual result, expected
result, and essential environment where applicable. Do not invent tested
results. For tasks, use the template's declared description sections and
required parent rule (if any). Do not invent assignee, priority, QA, version,
parent or custom fields.

If a scoped template requires a parent, treat that as **project policy**;
the generic Redmine API does not require every task to have a parent. Ask if
no unique relevant parent can be verified. If a scoped template declares a
subject prefix, apply it exactly once and nowhere outside that scope.

For a template with a tester custom field, confirm its ID/name in project
metadata. If the tool hides type/tracker bindings, corroborate the declared
stored-value shape on a recent issue in the **same project and
tracker**; report that this is observed behavior, not complete field metadata.
If no matching issue or reliable shape evidence is available, stop and request
an authoritative field contract before creation. Optional `testing_notes` are
included only after verified code changes affecting known user/API behavior;
never make QA responsible for checking automated tests themselves. Apply all
known mandatory/default values in the create call and verify new issue ID,
project, tracker, subject, description, parent, assignee, QA and collected
custom fields. For subtasks verify both new child and parent `list_subtasks`.

**Formatting:** check the Redmine instance's configured text formatter.
Templates requesting `markup: markdown` should render Markdown with blank
lines, proper list markers and links **only if the instance actually supports
Markdown**. Otherwise flag the mismatch before posting; Redmine may be
configured for Textile or another formatter.

## Attachments

Only for an explicitly provided/authorized file, use `create_upload_ticket`
then transfer its bytes by the MCP tool's approved source mechanism. Associate
the resulting upload ID with the intended issue create/update, and verify
attachment metadata on the issue. Never dereference arbitrary private URLs,
access unrelated local files, or upload inferred attachments. A ticket alone
is not proof of issue attachment.

## Time entries

For `log_work`, verify the issue, hours (positive finite), spent date, comments
where required and **project-specific** activity ID via
`list_time_entry_activities(project_id=...)`. Use the advertised
`manage_time_entry(action="create", ...)` schema then verify a new entry via
`list_time_entries(issue_id=...)`; do not create twice on uncertainty.
This is an independent operation: it may run while the task is in progress,
before a description edit, before a handoff, or after one, when explicitly
requested. It never requires or implies an issue status/assignee update.
Changing existing entries requires exact entry identity and direct
permission; do not alter another person's time without authorization.

## Code and MR work

Read issue journals and relevant MR/code only if that data is accessible.
A user-requested analysis does not authorize editing source or publishing
feedback. If the task is in the live in-progress status with the verified user as assignee and
the correct checkout is established, code work may proceed when requested;
finishing code never auto-transfers the issue. On `Code review`, inspect the
actual MR and findings, and request the appropriate next action when absent
from the command. Never claim an MR has passed review/CI based on issue
status alone. Team-enforced CI/review/QA gates must be verified against
actual MR state or explicitly listed project policy before a handoff.
