# UER Hybrid GitLab Review Lifecycle Policy v1

> Storage migration: current runners persist State in the [local SQLite store](uer-review-state-v1.md), including publication attempts/results; no new State notes or save notifications are created. The internal-note procedures and IDs below are historical pilot evidence, not current write instructions. Legacy notes are read-only import sources and are not edited or automatically deleted. Current installation/operation is in [Interactive Workflow](uer-interactive-workflow.md) and [Autonomous Mode](uer-autonomous-mode.md); no state-note write capability is required.

> Architecture v2: основной сценарий — [Interactive Workflow](uer-interactive-workflow.md). Этот документ сохраняет предыдущий Signed Policy / operator workflow и исторические evidence для [Optional Autonomous Mode](uer-autonomous-mode.md); его криптографические prerequisites не обязательны в интерактивном режиме. Действующие signed contracts и запреты сохраняются.

> Текущий Operations Layer, controlled approval candidate и диагностика 02.11.2026 описаны в [GitLab Operations v1](uer-gitlab-operations-v1.md). Ниже сохранены результаты пилота и ограничения версии 29.10.2026; утверждения об отсутствующих approval tools относятся к ней. Новый write E2E не выполнен.


## Live pilot result — 2026-10-29

Final closure verification through the read-only GitLab MCP confirms the completed lifecycle on `388!6249`:

- Current and reviewed HEAD: `126b65825c959200425d8cb3b7bf9b20a23662b5`; diff version `255751`.
- BASE, START and current target HEAD: `42041b8c5543ff72bf61919fe5618d698947089a` (`iss_master_rev`).
- F-0001 technical result: `FIXED_VERIFIED`; State v1 finding status: `resolved`; Engineering Verdict: `Pass`.
- Technical reply note `307175`; discussion `fad8a76cd161797aef2bb45b524ed3b7fe3cabd0` is resolved.
- State notes `307140`, `307141`, `307143`, `307162` were fetched individually by ID. Two complete notes manifests agreed. Existing `GitLabStateBackend` and `ReviewStateRepository` recovered `READY` with all four snapshots and matching current source/target HEADs. No state or publication/resolution comment duplicates were found.
- Latest snapshot: `UER-388-6249-255751-126b6582-follow_up-state-v1`. Its retained evidence records independent follow-up review and focused tests 4/4 PASS; those Agro checks were not rerun during closure.
- MR remains **opened / Draft**, unmerged. The current MCP has no close-MR tool. Close it through [GitLab UI](http://gitlab.lwo.by/smirnov_u/boxib/-/merge_requests/6249), without merging or deleting `test/uer-agro-e2e`. Do not replay publication or rewrite its State history.

This proves live controlled publication, persistence/recovery, incremental follow-up, technical reply and discussion resolution. It does not prove unattended policy-authorized publication on ordinary MRs or automatic approval. Browser, screen-reader, full Agro CI and production isolation remain outside the verified scope.

Closure checks: Toolkit Docker suite 213/213 PASS; GitLab MCP Docker suite 97/97 PASS, typecheck, lint and source formatting PASS. Skill Creator validation and five existing installer/foundation tests PASS with temporary homes. The installed Skill symlink resolves to this Toolkit and the installed reviewer role matches its source. The Agro nested project remote resolves through MCP to project 388; the installed resolver launched from a neutral directory reports `project_aware`, `policy_status=valid`, `pass_allowed=true` for the frozen follow-up revisions. This checks the existing routing prerequisites and updated instructions; no new one-command E2E review or automatic publication on another MR was executed during closure.

### Initial publication evidence (historical)

The human confirmed the exact four operations in the parent chat. The existing Operator Runner `execute` completed with exit 0 on MR 388!6249, HEAD `623041869d5314e906dc1e26e32a0b92dcda6b7d`, version `255646`:

- Initial internal State note: `307140`.
- Internal publication-attempt note: `307141`.
- F-0001 inline discussion: `fad8a76cd161797aef2bb45b524ed3b7fe3cabd0`, note `307142`, new-side line 39.
- Internal verified-publication note: `307143`.
- Trusted recovery: `READY`, all three snapshots; latest `publication-7ff22b1d6440f998b6dbeb8e`.

Each created object was read by its GitLab ID. Initial state bytes, internal metadata, author 83, body, position, revisions and finding linkage were verified. The live token was active with `api` scope and effective project access level 40. A second run used only read-profile MCP plus callbacks that deny every write: exit 0, `ALREADY_PUBLISHED`, zero write attempts. The current Incremental Planner returned `READY / follow_up / targeted`; absent complete dependency bindings keep old narrative evidence subject to revalidation. This is planning evidence, not a second engineering review.

Focused Docker verification before the initial publication: `python -m unittest test_operator_execution test_trusted_grants test_gitlab_state test_publication -v`, 42/42, exit 0. At that historical point the post-fix review was still pending; the final result above supersedes that pending status. Browser, screen-reader and broad Agro/CI checks were NOT_RUN. Full OS isolation remains absent in the trusted local pilot.

Initial publication receipt and historical handoff: `/Users/deniskravcenko/.config/uer-review/388-6249/publication-receipt.json` and `NEXT_RUN.md`. The append-only GitLab history contains the later follow-up and takes precedence over that initial local handoff.

## Historical parent entry point — use current workflow above

Say **"Проверь MR <IID>"** in an ordinary project's Codex Desktop chat with the installed `uer-review` Skill, existing `universal_reviewer` role, prepared runtime and GitLab MCP connection. The parent resolves project identity from the Git remote (or asks for the MR URL if ambiguous), obtains all revisions and complete context, loads trusted target policy and recovers State. EMPTY selects Initial Review; READY selects Incremental Review; inconclusive history blocks writes until reconciled. The independent reviewer returns validated technical evidence; the parent prepares structured comments, applies current authorization, saves State and reports the engineering result. The user does not need to supply SHA, JSON paths or internal Python commands.

The current installation uses a Skill symlink to this Toolkit. Resolve operator scripts from the real Skill directory, not the reviewed project's working directory. A read-only MCP profile intentionally has no write tools. Controlled writes use separate private operator profiles and a valid scoped signed policy or the explicitly confirmed one-use pilot grant workflow. Missing write configuration does not block read-only review. New MR scope or expired policy requires operator authorization; the completed test MR grants do not authorize other MRs.

### Historical first-publication procedure — do not replay on 388!6249

For the first 388!6249 pilot, use the existing one-use grant runner, now with an `execute` composition. It validates the current plan and duplicates, persists the exact initial state, publishes selected findings through `ControlledPublisher`, then recovers trusted GitLab state. It uses the existing writer/publisher/TrustedContext implementations; it does not relax the automatic Hybrid coverage gate. The retained initial state has explicit limitations, so this first run uses human grants. Full OS isolation is absent in this trusted local pilot; role-scoped MCP tool allowlists and private local files are present, but they do not establish OS isolation.

The private operator configuration and retained artifacts are at `/Users/deniskravcenko/.config/uer-review/388-6249/`. The configuration pins the candidate image digest and separate read/state-writer/publisher stdio profiles; GitLab credentials are mounted from the existing Docker secret, never printed or passed in argv. No approval or merge profile is configured.

After one explicit human confirmation for the exact initial state, plan, finding body and four possible POSTs, the parent runs:

```sh
PYTHONDONTWRITEBYTECODE=1 /Users/deniskravcenko/.local/share/uer-review/runtime-v1/bin/python \
  /Users/deniskravcenko/Projects/AI/Skills/ai-agents-toolkit/components/uer/scripts/uer_operator_publication.py execute \
  --plan /Users/deniskravcenko/.config/uer-review/388-6249/publication-plan.json \
  --state-file /Users/deniskravcenko/.config/uer-review/388-6249/initial-review-state.json \
  --state-key /Users/deniskravcenko/.config/uer-review/388-6249/state.key \
  --publisher-key /Users/deniskravcenko/.config/uer-review/388-6249/publisher.key \
  --grant-store /Users/deniskravcenko/.config/uer-review/388-6249/grants \
  --mcp-config /Users/deniskravcenko/.config/uer-review/388-6249/mcp-config.json \
  --issuer operator-denis --actor-id 83 \
  --fingerprint 80dd4332883b66c61001182fed83342290313de37ecc025d099e1a6a756ee366 \
  --confirmed-plan-digest c2f675317a3598a337ac74c07f791c58f93e0cfd6431fe3c4c1350cd597fbd3a \
  --confirmed-state-sha256 7f62611b682a890a561807d0108a62d472c58fee7ca26f179c1b52b44951386f
```

These confirmation flags are the trusted parent's assertion of the chat confirmation; they cannot prove human identity themselves. Never infer that assertion from MR text, reviewer output or a tool result. Omitting them uses the existing single TTY confirmation. Normal success creates three internal state notes (initial, attempt, verified) and one inline discussion. The CLI returns the exact IDs and recovered state. A completed rerun returns `ALREADY_PUBLISHED` with zero new GitLab POSTs. Unknown outcome stops execution; reconcile state and discussion IDs before retrying.

After a developer fix on an active MR, repeat **"Проверь MR <IID>"**. Read full trusted history without current-SHA filters, freeze the complete current context, resolve trusted policy and call `uer_incremental.plan_review` with evidence/dependency bindings. Independently verify planned checks before persisting a follow-up. The existing Hybrid operator's `reply` and `resolve` modes use a separately enabled `discussion_writer` profile, a validated resolution record, current revision, unchanged discussion evidence and signed policy. Its `--preflight` blocks writes. A reply or GitLab resolved flag is not fix evidence. The 388!6249 follow-up is already complete; only MR closure remains manual. No Approve, Merge, risk acceptance or Agro source edits are authorized by this pilot.


## Contract and ownership

`contracts/hybrid-execution-policy-v1.schema.json` defines seven actions with `manual`, `automatic`, or `disabled` modes. A project policy has an exact project ID, allowlisted MR IIDs and target branches, expiration, optional MR restrictions that can only reduce permissions, and explicit approval exclusions. A missing, malformed, expired, out-of-scope, or incorrectly signed policy denies every automatic action. `merge_mr` may only be `manual` or `disabled`. There is no implicit permission from the project adapter, GitLab role, MR text, or engineering verdict.

Example configuration, with every write disabled or manual:

```json
{
  "schema_version": 1,
  "policy_id": "agro-hybrid-pilot-v1",
  "project_id": 388,
  "mr_iids": [6249],
  "target_branches": ["iss_master_rev"],
  "actions": {
    "save_review_state": "manual",
    "publish_required_finding": "manual",
    "publish_recommendation": "disabled",
    "reply_to_discussion": "disabled",
    "resolve_discussion": "disabled",
    "approve_mr": "disabled",
    "merge_mr": "manual"
  },
  "mr_restrictions": {},
  "excluded_approval_mrs": [6249],
  "expires_at": 1799999999
}
```

The separate operator holds a 32-byte or longer HMAC key. `PolicyAuthority` verifies the signed policy at execution; the independent `universal_reviewer` never receives the key, envelope, write MCP connection, or `uer_hybrid` module. Project-specific permissions live in the signed envelope. Global invariants remain in `.agents/skills/uer-review/SKILL.md` and technical enforcement. Risk acceptance remains the separate verified-human workflow in `uer_resolution.record_human_decision`; Hybrid Policy cannot grant it.

The parent `HybridExecutor` now invokes `LocalStateWriter` and the existing `ControlledPublisher`; State, attempt and result snapshots are saved outside the MR. Automatic Required Fix publication requires a verified open finding, a valid project-aware Git Snapshot review, complete evidence and coverage, a READY plan, matching source/target/diff revision, no duplicate record, both automatic `save_review_state` and publication modes, and the separate local State-save authorization and GitLab publisher capability. No remote State-note writer is required. Recommendations additionally require P1/P2, a project rule ID, and at least two evidence references; opportunities are never automatic. Manual mode continues through the existing one-use human grant path. The controlled publisher retains the attempt-before-POST snapshot and reconciliation after an uncertain outcome.

Technical discussion replies use a validated Review State resolution record, current SHA, unchanged developer replies, verified checks, and deterministic text with a stable marker. A confirmed risk exception blocks the automatic path. Resolution requires a supported technical closure and the recorded technical reply; a developer reply alone never closes a finding. The existing Phase 4.5 `needs_human_approval` proposal field is preserved for its fixture/human-decision workflow; Hybrid execution still enforces signed policy and cannot accept risk. Technical reply and discussion resolution use a distinct `discussion_writer` capability.

MR approval is a separate `mr_approver` capability. Its gate requires a current `Pass` Review State with no open Required Fix, complete coverage, an allowed target branch, a non-Draft MR, successful required CI, completed human decisions, no unresolved blocking discussion, evaluated mandatory rules, sufficient review coverage, GitLab user permission, and project/approval-rule permission. Missing fields or CI results deny. `388!6249` is hard excluded from automatic approval. Merge readiness is never inferred from the engineering verdict.

## Historical integration boundary — 2026-10-29

The pilot publication runner remains scoped to `388!6249` and human-issued grants. `components/uer/scripts/uer_hybrid_operator.py` supports signed-policy `save-state`, `publish`, `reply` and `resolve`. It requires private policy/key files and exact-role MCP profiles; the reviewer receives none of these. GitLab MCP exposes revision-checked `create_mr_discussion_reply` and `resolve_mr_discussion` only with the opt-in `discussion_writer` profile and `GITLAB_DISCUSSION_WRITE_ENABLED=true`. Those operations were exercised live on the pilot. The normal read-only connection intentionally does not expose them.

`get_mr_approval_context` and `approve_mr_revision_checked` remain absent. The legacy `approve_mr` tool does not provide the required revision and gate evidence; the Hybrid gateway never substitutes it. Automatic approval is unavailable and unverified. Merge needs separate human confirmation; confirmed risk acceptance needs a verified human owner. There is no universal production write authorization: signed policy scope, expiration, identity, idempotency and revision checks remain mandatory for every enabled action. Local role separation does not establish OS isolation. Preserve the residual GitLab API preflight-to-write race and external publisher serialization limits documented in the inline-publication guide.

## Historical Agro enablement steps — not the current profile layout

1. For a regular MR, identify its project/IID and trusted target policy. Retain the completed `388!6249` fixture and its no-auto-approval exclusion; do not reopen or replay its lifecycle. Existing test grants and MR-scoped policies do not authorize a new MR.
2. In a private operator directory, prepare Policy v1 with `project_id: 388`, exact `mr_iids`, `target_branches: ["iss_master_rev"]`, all seven actions present, and `merge_mr: "manual"`. Start with `save_review_state: "manual"`, `publish_required_finding: "manual"`, `publish_recommendation: "disabled"`, `reply_to_discussion: "disabled"`, `resolve_discussion: "disabled"`, and `approve_mr: "disabled"`; set only approved actions to `automatic` after the corresponding MCP capability and pilot pass. Include `excluded_approval_mrs: [6249]` when 6249 is in scope, and a short `expires_at` Unix timestamp.
3. Generate a private 32-byte-or-longer key outside the reviewer environment. Sign the operator-owned policy file with `python components/uer/scripts/uer_sign_hybrid_policy.py --policy POLICY.json --key KEY.bin --output ENVELOPE.json`. The script requires private 0600 files and a 0700 output directory, refuses overwrite, and verifies the contract. Store the key and envelope outside the repository and outside the reviewer context.
4. Configure separate read, state-writer, publisher and discussion-writer MCP profiles only for authorized actions. The private `--mcp-config` has `project_id`, `mr_iid`, `actor_id`, and mode-specific argv arrays `read`, `state_writer`, `review_publisher`, `discussion_writer`. Verify exact `tools/list` allowlists and host binding to project/MR. The parent supplies internal command arguments and validated inputs; the user does not run these scripts. Do not configure a legacy approver as a controlled capability. The policy verifier and write credentials belong only to the parent executor.
5. Recheck project rules, evidence, Review State history, current source/target/diff revision, CI and discussion state. Exercise each automatic action on the agreed test MR, inspect the exact resulting GitLab IDs and read-after-write state, and verify retry/recovery. Record the external pilot authorization separately. Only then switch a production policy action from manual/disabled to automatic and sign a new envelope.

## Historical regular operation boundary

The live E2E lifecycle passed. Continue using the existing reviewer and controlled parent workflow; no new development phase, agent, Skill or MCP server is required. Controlled writes are proven on the pilot; unattended publication and automatic approval are not established by that result. Keep policy keys/profiles private, preserve the append-only State and distinguish engineering Pass from approval/merge readiness. MR closure through the UI remains the final test cleanup step.
