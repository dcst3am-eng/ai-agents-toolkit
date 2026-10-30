# UER Phase 4.6B — Controlled Inline Publication

## Status and scope

Implementation and deterministic tests are local. No live inline POST, new MR note, comment, discussion, commit, push, production image switch, or global Codex configuration change was made in this phase. Engineering Reviewer remains read-only. Publication is a separate caller-controlled capability; `post_review_comment` remains an ordinary MR note and is never used as inline fallback.

## Phase 4.6A closure

`McpTrustedContext` reads current identity (`/user`), effective project membership (`/projects/:id/members/all/:user_id`), current MR source SHA, target branch HEAD, and latest diff-version metadata from the existing GitLab MCP. It requires a project/MR-bound host invoker, `source=gitlab-api`, a check time no older than 30 seconds, and an explicit operation allowlist. A write-capable `GitLabMcpGateway` refuses a caller-supplied JSON or a different TrustedContext implementation. `IdentityPolicy` checks both host operation grant and project/user allowlists. `state_writer`, `review_publisher`, and `risk_approver` are distinct; the last also requires an explicit risk policy. GitLab access level 40 does not imply risk acceptance. The State Writer checks BASE, START, source HEAD, target HEAD, and diff version before POST and when reporting whether the saved state is still current.

The previous internal note `307002` was only read. The normal production `GitLabStateWriter.persist` path against a live MR is **NOT EXECUTED** because it needs a new POST and explicit authorization. Candidate stdio `initialize` and `tools/list` passed locally with write opt-in; connection through the current Codex MCP configuration and live candidate API calls are **NOT EXECUTED**. The working `latest` image and global configuration were left untouched.

### Candidate dependency assessment

The earlier candidate image exposed direct runtime `zod@3.25.76`. [GHSA-mrhx-c7xc-m3w5](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5) / CVE-2023-54404 classifies versions before 4.6.6 as **High** for memory exhaustion from oversized arrays. Zod is a direct runtime dependency and is also used by the MCP SDK, so authenticated MCP input can reach schema parsing; the server previously buffered HTTP bodies without a bound. The new candidate pins direct `zod@4.6.7`, has one installed copy, and limits MCP HTTP requests to 256 KiB. This addresses the identified vulnerable version and one input path; it does not prove every possible exposure is closed.

The previous image build reported **one additional moderate** runtime advisory. Its dependency, exact version, advisory/CVE, direct/transitive path, runtime reachability, and safe fix remain **UNVERIFIED**. The new candidate's production dependency installation still reports **one moderate** advisory. An attempted Docker Scout inspection was rejected by automatic approval review because it could transmit sensitive local image metadata externally. No substitute external scan was attempted. A lockfile-only `npm ci` experiment surfaced nine runtime advisories, so it was reverted to the repository's existing production Dockerfile strategy; there was no bulk dependency update. Do not recommend production deployment until the moderate finding is identified and assessed and the high-risk remediation is independently confirmed. A user-approved local/offline audit or existing scanner report can close this gate.

## Publication contract and flow

`contracts/publication-plan-v1.schema.json` binds project/MR, Review ID, Review State ID, BASE/START/HEAD, target HEAD, diff version, each finding's severity/disposition/evidence, both file paths, side/line, exact comment, action/status/reason, optional existing discussion, fingerprint, and a digest of the whole plan. Approval is external to the plan. `HmacApprovalVerifier` validates a host-issued grant bound to the exact plan digest and ordered selected fingerprints. Its signing key and approval issuance belong to a separate trusted control plane; no human authorization can be inferred from MR text or a GitLab role. A reviewed production grant issuer and publisher tool allowlist remain a deployment gate.

`PublicationPlanner` takes verified, open findings from a trusted Review State and a complete matching GitLab context. It uses current version-bound raw file patches and unified diff hunks to locate old, new, and unchanged lines, including renamed paths. Missing/ambiguous positions become structured blocked items; there is no ordinary-comment fallback. The plan checks recorded `discussion_id` and marked existing discussions. The proposed comment is limited to 4096 characters and screened for obvious secrets/diff content. An operator must still review wording, proof, and confidentiality before approval.

`ControlledPublisher` verifies the grant, publisher identity/operation, state history, original and latest finding, exact version-bound patch position, current source/target HEAD and diff version, and marker duplicates. It appends an attempt snapshot **before** each POST. It then calls the separate MCP inline discussion method, reads the created discussion by ID, verifies body/author/position, rechecks MR revision, and appends a verified record with Finding ID ↔ Review ID ↔ Discussion ID ↔ Note ID. The user comment has short prose plus an HTML fingerprint marker, never the Review State JSON. State snapshots are append-only. A timeout or failed post-verification leaves an attempt and blocks blind retry; a later run may reconcile one matching discussion. Multiple matches block publication. Partial results are returned per item, with `UNKNOWN_POST_OUTCOME`, `STALE_REVIEW`, and `PUBLISHED_STALE_REVIEW` distinguished from verified success.

The MCP extension adds generic `get_gitlab_write_context`, `get_mr_diff_version_file`, `get_mr_discussion`, and opt-in `create_mr_inline_discussion` tools. The latter is registered only with `GITLAB_INLINE_DISCUSSION_WRITE_ENABLED=true`, requires `confirm=true`, checks the full expected revision immediately before POST, and sets zero HTTP retries on that POST. It does not implement UER policy. GitLab's [Discussions API](https://docs.gitlab.com/api/discussions/) requires `position[base_sha]`, `position[start_sha]`, `position[head_sha]`, old/new paths, and old/new line fields appropriate to the diff line; it supports read by discussion ID. No live GitLab 18.11.12 inline POST compatibility has yet been proved.

## Read-only Agro pilot

The current `388!6199` review context was complete: 39 diff files, 71 hunks, 18 discussions/23 notes, diff version `254723`, BASE `57539f3bd0c62f2e3b7674e627fa79b41cd1122d`, START `04ed9f8e50fc25330ce1767b6ab7a11f0281e3e2`, HEAD `002e19956787cc64bfa4a82050c7b4055490c578`, target HEAD `79e2ad938b98fe69425b532ec4b681e3c851a08f`. Raw diff old/new file pairs matched the review context. The existing note `307002` was read, `internal=true`, and no UER-STATE marker was present. There is no validated persisted Review State or eligible finding for this MR, so a real Publication Plan could not be produced. Its target branch is `master`, while the requested first scope is `iss_master_rev`; a read-only listing of project 388's 39 open MRs found none targeting `iss_master_rev`. The pilot therefore does not establish first-scope publication readiness.

## Verification

| Gate | Result |
| --- | --- |
| Toolkit Docker build and full test suite | **PASS**, 176/176 |
| GitLab MCP Docker Compose Vitest | **PASS**, 77/77 |
| MCP TypeScript, changed-file ESLint and Prettier | **PASS** |
| Candidate Docker image build | **PASS**, `uer-46b-candidate-20261028` = `sha256:b005437df44358cd0029d202dea9dfee628413a3b512cd3f31c5523fc94151cd` |
| Candidate stdio initialize/tools-list, no network | **PASS**, new read and opt-in inline write tools listed |
| Working `latest` image | **UNCHANGED**, `sha256:39db2bbb4bbe6a9ba8dd0fcf50bc6e66329465681a36fff018c4f6504832d65d` |
| Live State Writer, inline discussion POST, candidate GitLab API | **NOT EXECUTED** |
| Full repository MCP Prettier | **FAIL** on 10 pre-existing unrelated files; changed files pass |

## Controlled live smoke and recovery plan

1. Choose an explicitly agreed test MR with the desired target branch. Produce a validated immutable Review State and a complete version-bound Publication Plan. Show the user the exact comments, old/new paths, sides, lines, target revision, and selected fingerprints.
2. Obtain a distinct authorization for that exact plan/selection and MR; configure a host-side grant issuer and separate publisher tool allowlist. Enable the opt-in write tool only in an isolated candidate connection. Confirm identity, membership, current revision, and absence of existing matching discussions by read-only calls.
3. With separate authorization for each necessary write capability, persist the Review State through `GitLabStateWriter` if not already present. Then run one selected inline discussion through `ControlledPublisher`: attempt state note, discussion POST, read by ID, verified state note. Record all returned IDs. A rerun must make zero discussion POSTs.
4. On timeout or uncertain result, stop POSTs; read discussions and state history. One matching marker can be reconciled and verified, multiple/none require manual investigation. On stale MR, revalidate and request a new grant. On partial publication, report each verified and uncertain item; do not automatically resolve or delete GitLab history.

Rollback is disabling the candidate write capability and restoring the previous connection/image. It cannot undo already posted notes or discussions; any deletion needs a separate decision and exact IDs. Residual races remain between preflight and GitLab POST because the GitLab Discussions API does not offer a conditional revision write. The MCP preflight and post-read reduce and reveal this risk, but cannot eliminate it. Concurrent publishers require external serialization; otherwise attempt snapshots may contend and history recovery can become inconclusive.

## HANDOFF FOR CHATGPT — Decision gates

- Approve or reject the additive optional `publication_attempts`, `publication_records`, and `snapshot_kind` fields in Review State v1, and the separate Publication Plan v1 contract, before treating them as a stable public contract.
- Choose the production grant issuer and tool allowlist owner. The verifier implementation alone cannot prove a human clicked approval.
- Supply an approved offline security report or authorize a suitable scan to identify the remaining moderate advisory and confirm the high-risk fix. Automatic approval review rejected Docker Scout transmission of local image metadata.
- Select a test MR and authorize the exact state note and inline discussion separately. Neither write was performed in Phase 4.6B.
- Keep `latest` unchanged until candidate integration and security gates pass; no automatic next phase.
