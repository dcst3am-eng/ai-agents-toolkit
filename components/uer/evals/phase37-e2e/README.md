# Isolated Phase 3.7 test MR proposal

These are inert input artifacts for a separately authorized GitLab E2E, not executable permissions. No MR, remote branch, signed policy or Review State is created by these files.

`mr-proposal.json` specifies project/branch/title/description. `source_head_sha` identifies the prepared local commit; `mr_iid` remains null until separately confirmed remote creation. Never guess the next IID or treat this JSON as a grant. The target SHA is cached context and must be refreshed.

`initial.patch` adds only `resources/agro/app/.review/e2e/phase37/{label.py,test_label.py}`. The isolated function intentionally reverses its documented loading/idle behavior; two focused contract tests expose it. The fixture is never imported by Agro. `fix.patch` repairs the same causal path. Independent Reviewer must establish the defect and later FIXED_VERIFIED from actual immutable code/test evidence; do not copy a synthetic finding or fabricate review state.

Apply the initial patch only in a new test worktree after confirmation. Review/publish the initial MR through signed scope, then apply the fix in the source branch, obtain the new HEAD and independently re-review. The ordinary Toolkit suite does not discover the deliberately failing initial fixture. Both patches contain no runtime application or deployment CI changes.

Verification uses the existing Python Docker checks image and an isolated directory: initial snapshot must fail both contract tests; fixed snapshot must pass 2/2. These observations establish the prepared fixture only, not GitLab writes or full E2E.

Follow `components/uer/docs/uer-phase-3.7-e2e-runbook.md`. No push, MR create, reply, resolve or approval is authorized by the artifact alone. Merge remains forbidden.
