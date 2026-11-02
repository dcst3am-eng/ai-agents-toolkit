# Redmine MCP capability contract (live verification required)

This is **not** an authoritative schema for a particular MCP deployment. The
skill references these candidate tool names and behavior; the connected MCP
server's actual advertised tool definitions and results are the source of
truth. Record mismatches and halt a write if a needed capability is missing.

A server-version string is specific to its MCP implementation, not the MCP
wire protocol revision. A changed version calls for capability discovery;
neither the Redmine REST API nor the MCP protocol guarantees that a wrapper
exposes particular methods or field structures.

| Need | Candidate tool(s) | Runtime checks |
| --- | --- | --- |
| Identity/server status | `get_mcp_server_info`, `get_current_user` | authenticated principal, read-only, version, available tool names |
| Resolve projects | `list_redmine_projects` | numeric ID/name pair; pagination where present |
| List/read issue | `list_redmine_issues`, `get_redmine_issue` | paging, includes, journal availability, null semantics |
| Status metadata | `list_redmine_issue_statuses`, `get_issue_allowed_statuses` | allowed-status tool is optional; global status list is not transition permission |
| Member mapping | `list_project_members` | one exact user (not group), active membership; no guarantee of status-specific assignability |
| Create/update | `create_redmine_issue`, `update_redmine_issue` | exact wrapper argument schema, field shape, error details, write permission |
| Attachments | `get_redmine_attachment`, `create_upload_ticket` | file size/type, source restrictions, expiring ticket/upload ID, verified issue association |
| Hierarchy | `list_subtasks` | parent/child project integrity |
| Time | `list_time_entry_activities`, `manage_time_entry`, `list_time_entries` | project activity ID, hours/date, record identity and ownership |

Discover trackers, priorities, versions and custom-field metadata using the
read-only tools **actually available** in the connected deployment. Do not
invent a `list_*` call because a name sounds plausible. Unknown required
metadata is a question/blocker, not a default value.

Do not assume `list_redmine_versions(project_id=...)` returns only eligible
versions: a wrapper may return versions from other projects for a scoped
call. Check each candidate's `project.id` against the
target project. A version owned by another project needs separately verified
sharing/eligibility; `sharing: system` or mere presence in this response alone
is insufficient. If eligibility cannot be established, ask instead of writing.

Some deployments expose custom-field ID/name while returning `null` for
format and tracker bindings; a tracker filter may then refuse the request.
For a scoped
template, ID/name may be corroborated with a recent existing issue of the same
project and tracker: confirm that the field is present and its stored value has
the expected shape. This is observational evidence, not proof of edit
permissions, field definition, or every allowed value. If the evidence is
missing or inconsistent, stop before creation or request authoritative metadata.

## Mapping semantic fields to write arguments

Examples below are **illustrations**, not an excuse
to ignore live schemas:

- Semantic `status: "Code review"` becomes the live status ID in an update.
- Semantic `assignee` becomes a verified user principal and then the MCP's
  assigned-user field (e.g. `assigned_to_id`). A project member may still be
  rejected by Filter Assignable after the status transition.
- Semantic `fixed_version` becomes a version ID valid for the project.
- Semantic `custom_fields` becomes the actual MCP field structure. Check each
  configured ID/name, field type and supported value encoding live.
- For a note and status handoff, prefer a **single** issue update where the
  live tool supports those fields.
- A direct status-only update sends `status_id` without an assignee field;
  verify the assignee remained unchanged. Handoffs may require both fields.
- Check `error`, `unapplied_fields` and `unverified_fields` **when returned**.
  Missing diagnostic keys do not imply verification; read back anyway.

For issue data, Redmine's public REST documentation describes paginated issue
queries, journals, `allowed_statuses` (Redmine 5+), `custom_fields` and status
updates. These REST features **do not automatically prove** an MCP wrapper
supports all of them. Consult https://www.redmine.org/projects/redmine/wiki/Rest_Issues .

## Assignability limitation

Do not assume a validated preview of **assignable principals for a new target
status** exists. `list_project_members` only proves membership. Do not
claim status-specific eligibility. After one atomic status+assignee update,
verify both fields; if Redmine clears/rejects the assignee, stop and report.
A future preview endpoint may be used only after separately documenting its
verified schema and semantics.

## Concurrency and idempotency

Freshly read `updated_on` plus a second read is a detection measure, not an
atomic compare-and-set. Some wrappers expose a description-specific
`description_expected_sha256` guard; use it only if the connected tool exposes
and documents it. Do not claim comparable guarantees for status/assignee.

After timeout/5xx on `create`, `notes`, `upload`, or `log_time`, never replay
until evidence establishes whether it committed. Read recent records and
narrow candidates by issue ID/project/subject, author, time and content;
if still ambiguous, report **unknown**, do not manufacture a new record.
