# Action-template specification, schema_version 1

Personal `*.yaml` templates are **declarative workflow data** and not programs, script
sources, or independent authorization. A template can be invoked only through
an explicit, unambiguous user command, after live project/issue discovery and
all guards. A template neither creates MCP tools nor bypasses permissions.

Keep templates in the personal directory selected by the precedence rules in
`SKILL.md`, outside the Toolkit source and installed symlink. They are not Git
deliverables and do not require a separate repository. The JSON schema and
offline validation scripts belong to `components/redmine-task-management/` in
Toolkit. See the [component README](../../../../components/redmine-task-management/README.md)
for migration and Docker commands.

The canonical machine-checkable subset is in
`components/redmine-task-management/schemas/action-template-v1.schema.json` (for offline linting). The schema
cannot validate live issue state, employee eligibility, intent semantics or
permission to write. Offline checks are performed by
`components/redmine-task-management/scripts/validate_templates.py`; unit tests exercise routing examples.

## Top-level fields

| Field | Meaning |
| --- | --- |
| `schema_version: 1` | Only supported version. Fail closed on unknown versions. |
| `id` | Unique lower-case hyphenated workflow identifier. |
| `operation` | `transition`, `create_task`, `create_bug`, or a future explicitly authorized `workflow`. Earlier transition templates omitted it; interpret that legacy form as `transition` only for compatibility. New templates MUST specify it. |
| `phrases` | User utterances signaling the action; synonyms can be matched by meaning only when scope/operation give one valid route. |
| `generic_process` | Allows generic `передай/переведи` intents when unambiguous; not a general permission to mutate. Never set on creation routes. |
| `scope.project_ids` | Verified Redmine numeric project IDs. A single-ID route is more specific than a multi-ID route for the same operation and source state. |
| `scope.project_name` | Optional second guard: must match the current live project. |
| `scope.assigned_to` | `current_user` requires issue's current assignee to equal verified current MCP principal. |
| `scope.source_status` | Required source status for a transition; must match the freshly read issue. |
| `inputs` | Human/verified-context values that must be resolved *before* the first write. |
| `preflight` | Explicit project/field/tracker/context checks. Unknown check => stop. |
| `steps` | Ordered writes; every step has target, intended `set`, and verification fields. |
| `stop_after` | `handoff`, `creation`, or `operation`, ending the authorized sequence after verification. |

## Input and resolution model

A declared input has `name`, `resolution`, `source`, `required`.

- `source: user_required`: direct user message must supply it, or agent asks.
- `source: user_or_verified_context`: resolve from the direct message or
  checked issue/repository evidence, **not** from unverified task prose.
- `source: user_or_default`: resolve explicit choice or project-specific
  declared default, never by guessing a person.
- Resolutions include `member`, `issue`, `text`, `project`, `version`, `status`,
  `tracker`, `custom_field`, `hours`, `activity`, `date`, `file`.
- `$input.<name>` must reference a declared input. A missing or unresolved
  required parameter blocks **all** writes in the chain, including upload.
- `$result.<name>.<field>` may reference only a field named in the `verify`
  list of an earlier step with that `save_as`. For example, `verify:
  [upload_id]` permits `$result.ticket.upload_id`, not `$result.ticket.id`.
  Runtime readback must confirm the field before a later write uses it;
  outputs cannot be fabricated to satisfy preflight.

A handoff with `assignee.source: user_required` must also declare an `inputs`
member entry. A priority-assignee list uses its declared people in order
only when they exactly match currently valid project members. An absent or
renamed person can be skipped **before the write**, but a failed write must
not try the next candidate without fresh user authorization.

## Preflight checks and semantics

- `tracker_available`: named tracker must belong to the current project.
- `parent_same_project_and_relevant`: required parent is one exact task with
  a verified relationship to requested work; otherwise ask. This check is
  *project policy* rather than an intrinsic Redmine requirement.
- `parent_same_project_if_supplied`: verify only when a parent was provided;
  omit optional `parent_issue_id` otherwise.
- `assignee_project_member`, `tester_project_member`: resolve one current
  named human member in the intended project; this does not prove target-status
  eligibility.
- `custom_field_available`: verify current field ID and name in project
  metadata. Verify type and tracker binding there when exposed. If they are
  hidden, a scoped template may use a recent existing issue in the same
  project/tracker to corroborate field presence and expected stored-value
  shape. That does not prove edit permission or enumerate valid values. If
  neither metadata nor a matching issue can corroborate the expected shape,
  stop before creation and request an authoritative field contract.
- `error_type_if_available`: for the configured error tracker, if the named
  field exists, obtain a valid value when missing and `if_missing:
  ask_and_set`. Preserve an
  existing value; do not unnecessarily replace it.
- `fixed_version`: preserve existing version, otherwise obtain user choice
  when `if_missing: ask_and_set`; verify project eligibility for the chosen
  version, not just its presence in a wrapper response.

All required preflight inputs for every step must be resolved prior to the
first mutation. If the current MCP lacks a read API for a required metadata
check, ask/report rather than marking it passed. `allowed_statuses`, if
provided by an installed Redmine version and surfaced by MCP, verifies workflow
transition; it does not prove which assignees are allowed after transition.

## Actions and verification

| Action | MCP write candidate | Rule |
| --- | --- | --- |
| `update_issue` | `update_redmine_issue` | Use current issue, merge `status_id`, `assigned_to_id`, required custom fields/version and note in one update when possible. |
| `create_issue` | `create_redmine_issue` | Resolve project/tracker/fields **before** creation; use its new ID for verification. |
| `upload` | `create_upload_ticket` plus approved upload transport | Verify final attachment association, not ticket alone. |
| `log_time`, `edit_time` | `manage_time_entry` | Verify record ID, ownership, date, hours and activity; never replay uncertain entries. |

The `set` object is **agent-facing semantic data**, not an MCP request body.
The agent MUST map it to currently advertised tool fields. `verify` lists
fields that must be observed after the write; `collected_fields` means all
preflight-collected values actually sent. `save_as` binds a verified result
for later steps; `issue: current` targets the resolved issue. A custom field
with `value_format: user_id_list` requires an array of string user IDs in the
shape supported by the wrapper.

### Description formatting

`description.markup: markdown` requests a Markdown-rendered description: use
blank lines, `**Heading**` plus blank line, `- item` lists, numbered lists and
Markdown links. **Verify that this deployment actually uses Markdown**; if
not, stop/report the formatting mismatch rather than posting literal markup.
A subject with a configured prefix uses that prefix exactly once.

A conditional section with
`when: production_code_changed_and_affected_functionality_known` appears
only if **both** parts are backed by evidence. It describes impacted user/API
behavior and how QA should inspect it. Do not assert an unobserved failure
or offload checking unit tests to QA.

When a required parent is unavailable, ask rather than inserting an unrelated
parent. An optional `parent_issue_id` is omitted altogether when absent.
After creation verify project, tracker, subject, description, parent when set,
assignee, tester and every requested or defaulted custom field.

## Creating new templates

Capture a reusable workflow **only after** all performed writes are verified.
Describe only the observed route, never infer a future lifecycle. Replace
one-off IDs/comments/hours/dates/paths with inputs; retain project IDs and
approved defaults only when they are true team policy. Offer the YAML to the
user and save it to their selected personal directory only after approval.
An explicit request to create/save that template is already approval for that
scope; do not ask for it twice. Do not promote partially applied or
unverified workflows to known-good templates.

Follow current request intent over template defaults without bypassing hard
prerequisites. Changes to this format or allowed actions require updating the
schema, validator, tests and staging checklist together.

### Multi-step sequences

The format allows `upload`, `log_time` and `edit_time` writes as intermediate
steps only when the direct command authorized the entire sequence. For
`create_task`/`create_bug`, uploads may precede one final `create_issue`. For
`transition`, authorized upload/time steps may precede one final
`update_issue` with a target status. Time logging is also a standalone direct
operation, valid at any point in the task lifecycle; it needs neither an
issue edit nor a handoff. An explicit time-only `operation: workflow` can end
with `stop_after: operation`, independently of source status. Every step must
be individually verified before moving to the next; a verified output may be
referenced through `$result.<save_as>.<field>`. New multi-step routes require
separate regression tests and staging approval before deployment. Templates
cannot declare arbitrary code or unknown MCP mutating tools.
