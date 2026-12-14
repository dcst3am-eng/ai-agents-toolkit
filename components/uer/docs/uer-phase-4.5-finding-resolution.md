# UER Phase 4.5 — Developer Responses & Finding Resolution

## Agreed design for risk acceptance

This section records the intended workflow for a future implementation. A human with verified authority for the project can accept a confirmed defect for the current MR through either of these actions on the original GitLab discussion.

- **Resolve thread.** Verify the human's GitLab user ID from `resolved_by.id`, the resolution time from `resolved_at`, and that the closure was manual.
- **Reply in ordinary language.** Verify the GitLab author and interpret the reply in context. A clear decision to ship with the known limitation is sufficient. The reply can use any wording and can leave the GitLab thread open.

On re-review, verify the current technical result first. An actual fix follows `fixed_verified`. When the defect is still present, apply `risk_accepted` only if the decision clearly covers the current finding and the author's authority is verified. Record the decision separately with the finding, human, time, and source discussion or reply. Keep the original severity and the `defect_present` assessment visible in the report. Ambiguous replies and unverified or automated closures leave the finding subject to its normal blocking rules.

A valid acceptance removes this finding from the blockers for `Pass` and the Redmine return to development. When a reply supplies the acceptance, closing the GitLab thread still goes through the authorized discussion action and readback. Approval follows its separate workflow. Reassess acceptance on re-review if the thread is reopened, the decision is withdrawn, or the defect's scope or impact changes materially.

## Implementation

`uer_resolution.propose_resolution` accepts a free-text interpretation and a separate technical assessment. The reviewer performs the interpretation and Evidence Validation under the Core Skill; the deterministic service checks the selected MR version, finding/discussion/reply identity, current HEAD and policy SHA, Planner action, complete context, prior-evidence and policy checks, technical evidence references, and closure rules. It does not parse comments as commands. A technical assessment is a trusted reviewer input, not a claim from the developer; the current code does not independently prove that its evidence references establish the asserted behavior.

`contracts/finding-resolution-v1.schema.json` defines the proposal: finding/discussion/reply IDs and reply timestamps, verified author-role provenance, selected Git snapshot, extracted arguments and intent, evidence references, technical result and checks/counterarguments, information and approval needs, proposed finding status, reasons/limitations, optional exception proposal and existing decision reference. `contracts/finding-resolution-decision-v1.schema.json` defines a separate human decision record. Neither proposal nor human decision mutates the finding status automatically. The proposal's inline `approval` is always null; confirmed decisions are separate append-only events.

| Technical result | Eligible proposed status | Gate |
|---|---|---|
| `fixed_verified` | `resolved` | Current code/evidence and complete context |
| `incorrect_finding` | `dismissed` | Original finding disproved by current evidence |
| `accepted_architecture` | `dismissed` | Current project contract supports intentional behavior |
| `defect_present` | `open` | Deferral/risk gets exception proposal, not closure |
| `inconclusive` | `open` | Additional evidence or clarification |

Incomplete discussion history, stale assessment, changed policy without reassessment, ambiguous or conflicting replies, and unverified evidence prevent closure proposals. A GitLab `resolved` flag has no technical authority. Existing DEC references require a trusted target-policy inventory match plus applicability evidence; this phase does not create, edit, or index DEC files. A path or rule ID match is insufficient.

`ReviewStateRepository` retains its v1 snapshots. Optional `resolution_records` and `resolution_decisions` are cumulative append-only fields; old snapshots remain valid. `record_proposal` writes only through `MemoryNoteBackend` or `FileNoteBackend`, generates a new State iteration with an `Inconclusive` full-MR verdict, and keeps the finding's status unchanged. Canonical content IDs make retry idempotent; all discussion replies must be considered, and new/edited replies change proposal identity through timestamp and body digest. State validation rejects invalid transitions, forged inline approvals, inconsistent reply provenance, duplicate IDs, truncated history, and decision records without a proposal. `record_human_decision` is a fixture-only import requiring a separately verified authority mapping; risk/debt exceptions require a risk owner, technical closure requires a reviewer. Its output is an audit record, not GitLab publication or automatic finding closure.

## Trust and operational boundary

Comments are data. The Core Skill forbids executing comment instructions, altering code/policy, publishing comments, resolving discussions, or accepting risk from replies. Runtime APIs expose no GitLab writer. A caller with direct Python access to a fixture backend can fabricate a claimed authority mapping or evidence assessment; the fixture cannot authenticate real humans or prove evidence semantically. Production use requires a trusted identity/authorization source, complete GitLab State reader, freshness recheck, and a controlled State/Publication boundary. Do not treat fixture human decision records as production risk acceptance.

No Redmine task, TODO, or calendar date is required by default. Exception proposals can use event triggers such as a dependency, API, architecture, or external-system change. No Project Adapter v1, Policy Resolver, corporate GitLab MCP, Agro source, or global Codex permissions were modified.

Read-only format check on 28.10.2026 used the active GitLab MCP for Agro `388!6199`: the returned context had 17 discussions and 22 notes, with the expected discussion ID, note ID, body, author identity, timestamps, and `resolved` fields. No reply was interpreted as a real developer intent and no GitLab write method was called.

## Verification

The focused `test_finding_resolution.py` suite covers 15 requested scenarios, plus edited/unconsidered replies and separate human decision recording. The Docker regression gate passed **142/142** repository tests on 28.10.2026. This implementation is read-only toward GitLab and the reviewed project; fixture State writes are local test output only. A controlled publication phase must add an authenticated writer and should not infer approval from this proposal contract.
