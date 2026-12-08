# Deterministic route selection and write protocol

## Route resolution (order matters)

1. Parse the direct user's intent into an explicit operation: `create_task`,
   `create_bug`, `transition`, or an untemplated single action. Never let a
   generic phrase override an explicit destination such as `Code review`.
2. Read the issue's **current** project ID/name, tracker, status, assignee,
   author and other route fields. If creating an issue, verify the target
   project from the direct command or the repository's explicit binding.
3. Resolve the personal template directory as specified in `SKILL.md`, then load
   its `*.yaml` only for an explicit creation or handoff command. Missing, empty
   or invalid configuration blocks a template-based workflow; do not use a
   generic operation to bypass those rules.
   Apply `scope.project_ids`, `scope.project_name`, `scope.source_status`, and
   `scope.assigned_to` filters. `source_status` is a live label resolved to ID,
   not a hardcoded status ID.
4. For transitions, filter by user-requested target status if explicit; then
   match an exact phrase or an unambiguous semantic equivalent. `generic_process`
   permits generic handoff commands only if one operation+route remains.
5. For a *single operation*, a one-project route overrides a shared route.
   Two equally specific candidates -> **ask**; do not arbitrarily choose a
   filename or first-list order. Never prefer a testing route over an explicit
   review request because it is more project-specific.
6. The direct user can override a template's default target/assignee, but an
   explicit conflict with required scope/status/approval conditions requires
   resolution, not silent bypass.
7. If a valid configured template set has no match, follow the stated **single
   direct action** when it is unambiguous and authorized. Ask for any missing
   target or required input after resolving the applicable defaults.
8. For direct `create_task` with no explicit assignment and no applicable
   template for the project and operation, assign the task to the requester.
   An absent or empty template directory counts as no match for an explicitly
   requested direct creation. Template-based requests and unreadable, invalid,
   or ambiguous template configurations still require resolution before a write.
   Confirm the Redmine account belongs to the human requester and verify their
   project membership. Pass the confirmed numeric `assigned_to_id` in the
   creation call and verify the assignee by reading back the new issue.
   Resolve any uncertainty about the requester's account or project membership
   before creation. Apply the preflight rules below for assignee eligibility,
   including when Redmine provides no eligibility preview.

The offline route preview tests exact phrases and static scopes. Fuzzy language
interpretation, live workflow permissions and current project data **cannot**
be proved by that preview.

## Preflight before first mutation

- Enumerate **every** planned write in the selected authorized sequence, not
  just its first step. Confirm the stop point and dependencies. Example:
  upload -> create issue may require a file, target project, tracker, subject,
  assignee and QA field. A separate time-only command is its own sequence;
  do not block it on missing information for a possible later edit or handoff.
- Resolve user inputs (`$input.name`) and observed current state; resolve all
  current IDs through available read-only MCP metadata tools. Reject unknown
  schema versions, actions, placeholder names or malformed templates.
- Enforce status/assignee guard, project membership and every declared
  preflight. Absence of an `allowed_statuses` capability is an *unknown*
  preflight condition, not an approval. An unavailable assignee eligibility
  preview does not equal a rejection; record it as a known limitation and
  rely on one validated write + readback when user intent is explicit.
- Detect an existing value: do not write a redundant assignment/version/custom
  field merely to enforce the template. If all requested fields are already
  correct, return **already satisfied**, not a false success from a new write.
- Do not create first and then fill a required/default field in a second
  update when the create MCP tool can include that field.
- For a direct *status-only* command, omit `assigned_to_id` and verify that
  the current assignee stayed unchanged. A selected handoff route or an
  explicit reassignment command can require both status and assignee. This is
  an operation/authorization distinction, not a Redmine API requirement.
- For project-specific tester/assignee defaults, resolve against live user
  principals and project membership; a copied template does not grant
  personnel permissions. Vacation suffixes or altered names do not count as
  exact approved display-name matches.

## Write, verify, stop

Use at most one status+assignee+required-fields issue update when possible.
Read the issue immediately before calling the write tool; check route guards
again. On a successful response, read the issue and compare ID-based fields
and any posted notes/journal. On failures or unverifiable changes, stop **all**
remaining steps and return an honest state table: `verified`, `not applied`,
`unknown`. Never silently reassign to the second preference after a rejected
write. One handoff ends the chain.

`stop_after: creation`: stop after creation and verification. `stop_after:
handoff`: stop after assignment/status transfer and verification. Any further
lifecycle transition, code patch, MR action or testing action needs its own
user instruction. Time can be logged separately on an explicit command at
any point during work, including before edits or a handoff; a time-only
command does not select a handoff route or change the issue.

For example, a one-project testing route overrides a shared testing route in
that project when both match the current issue and command. It never overrides
an explicit review destination. If no route matches, a directly specified
status and assignee may still be used when the live workflow permits them.
