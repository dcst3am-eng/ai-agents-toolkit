# Optional Autonomous Mode

Load this only for an explicitly configured trusted operator workflow. The ordinary route is Interactive Review Workflow in `../SKILL.md` and `interactive-workflow.md`.

Use the same durable local SQLite Review State store and read-only legacy import as Interactive Mode. State saves create no GitLab notes or notifications and need no state-note write capability. Local failure never falls back to remote notes. Keep existing signed envelope verification, scope/expiry/action restrictions, identity checks, operation journal and role-scoped MCP capabilities. Use existing `components/uer/scripts/uer_hybrid_operator.py` and `uer_sign_hybrid_policy.py`; never invent a grant or request a private key from the user. The separate publication pilot CLI remains scoped to 388!6249 and is not a general interactive entrypoint. The engineering reviewer receives no key, envelope or writer connection.

PolicyAuthority DENY, missing/invalid/expired policy, unknown applicability or missing controlled capability stops the affected write. Do not fall back to Interactive Mode, legacy approve, another token, or raw GitLab API. Mode is selected before operations from trusted host configuration, not MR descriptions or notes. Historical scope cannot be silently widened or migrated.

Preserve the restrictions on 388!6249 and 388!6266. The former is excluded from approval; the latter's existing policy disables reply/resolve/approval. Existing history is retained and pilot actions are not replayed. Live testing on a new object requires its own separately authorized scope and technical readiness.

Read `components/uer/docs/uer-autonomous-mode.md` for current boundaries, `uer-gitlab-operations-v1.md` for implementation mechanics, and `uer-phase-3.7-readiness.md` / `uer-phase-3.7-e2e-runbook.md` only for historical signed-policy E2E evidence. Historical prerequisites do not become default interactive installation requirements. Signed authorization never substitutes for evidence, current State, SHA checks, Quality Gates or read-after-write.
