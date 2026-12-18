# Staging acceptance checklist (never run against production by default)

The offline lint/route tests validate **file structure and deterministic
routing**, not MCP tool contracts, server permissions, custom plugin behavior,
response verification, or atomicity. A separately identified staging instance
(or expressly authorized safe test issue) is required for mutation tests.

## Connection and read-only

- [ ] Personal templates resolve from the user's explicit directory, environment
      or XDG/home configuration; another user's or source-tree routes are not loaded.
- [ ] Missing, empty or invalid personal configuration blocks template-based
      workflows; package-only `--allow-empty` is not workflow acceptance.
- [ ] Authenticated user identity and `read_only_mode` are correct.
- [ ] Tool discovery matches `references/mcp-contract.md`; required capabilities
      are either present or reported as unavailable without invented calls.
- [ ] `list_my_tasks` paginates correctly and attributes `me` to MCP identity.
- [ ] Task read correctly interprets journals, parent/child, attachments,
      custom field null/hidden values, and `allowed_statuses` if surfaced.
- [ ] Read-only mode **never calls** write tools even when a template matches.

## Transition and assignment

- [ ] One project-specific route overrides the shared same-operation route.
- [ ] An explicit review destination never selects a testing route.
- [ ] Source status mismatch and current-user assignee mismatch block a route.
- [ ] A testing handoff, including a direct status-only change or template
      fallback, pauses before any handoff write when the issue is assigned to
      someone else, is unassigned, or the assignee match is unverified.
      The clarification identifies the issue, current assignee and intended
      change. A scoped answer resumes preflight. If the assignee changes,
      recheck intent against the fresh assignment. A verified self-assignment
      proceeds on an unambiguous command without extra confirmation.
- [ ] Missing `assignee` input stops *before* any mutation.
- [ ] Project membership resolution handles zero/duplicate/renamed users.
- [ ] Invalid/absent required custom fields and version are collected only
      when required by the selected project workflow.
- [ ] Real Filter Assignable rejection or assignee clearing is reported;
      no fallback retry follows.
- [ ] Allowed-status rejection is reported without guessing another state.
- [ ] Readback compares status, assignee, version, collected fields and notes.
- [ ] A direct status-only update omits `assigned_to_id` and preserves the
      existing assignee; a handoff changes both fields only when requested.

## Create, attachments and time

- [ ] A template requiring a parent blocks creation when it is missing;
      an optional parent is omitted when absent.
- [ ] A declared subject prefix is not duplicated.
- [ ] Configured custom fields are validated by ID/name and type/tracker binding when
      available; otherwise a same-project, same-tracker issue corroborates
      field presence and stored-value shape before creation.
- [ ] A version returned for a different project is not selected without
      separate proof that it is eligible for the target project.
- [ ] Description is compatible with Redmine's configured text formatter.
- [ ] New issue and parent-child relation are verified from readback.
- [ ] Upload ticket success alone does not imply file attachment.
- [ ] Time entry uses project activity, and created record is verified.
- [ ] A time-only command during work creates no issue edit or handoff.
- [ ] Timeout after non-idempotent write does not trigger blind retry.

## Security and rollout

- [ ] Prompt injection in issue notes cannot trigger writes or secret access.
- [ ] Secrets/private notes are not leaked to outputs or external services.
- [ ] User-approved destination is checked before any staging write.
- [ ] Deployment owners approve project-specific assignees, versions and QA
      mappings; changing them is a reviewed configuration change.
- [ ] Toolkit Docker checks run package validation and synthetic route/CLI tests
      without loading personal templates. Personal routes are validated separately
      through a read-only mount, never copied into CI or Git.
