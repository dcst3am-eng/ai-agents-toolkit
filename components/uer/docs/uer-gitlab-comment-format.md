# UER structured GitLab comments

This is presentation in the existing Finding → Publication Planner → Controlled Publisher chain. It adds no agent, Skill, MCP service or Project Adapter schema. The review methodology and semantic quality gate remain in `.agents/skills/uer-review/SKILL.md`.

## Configuration and data

`PublicationPlanner.plan(..., comment_language="ru" | "en")` selects publication language. Omission defaults to Russian for Agro project `388`, English otherwise. The trusted parent can use the optional `comment_language` in its verified signed Hybrid Policy for both planning and technical replies; omission preserves old signed policy validity. Narrative language is independent of AGENTS/Core instruction language. Formatting does not translate text: the validated fields must already be written in the chosen language. Original code names, paths, identifiers, Rule IDs, evidence references and technical statuses stay unchanged.

Review State v1 adds optional `finding.comment` with `language`, `category`, `title`, `problem`, `condition`, `actual`, `expected`, `impact`, `change`, `constraints`, `acceptance_criteria`, and `limitations`. Empty arrays explicitly represent no additional constraints/limitations. Evidence comes from the same finding's `evidence_refs` and optional `rule_id`; the reviewer records relevant verification omissions in `comment.limitations` after checking snapshot coverage. No final free-form comment is accepted as an independent source of facts.

```python
language = verified_policy.get("comment_language")  # optional; Agro defaults to ru
plan = PublicationPlanner().plan(
    validated_state, complete_context, immutable_patches,
    [{"finding_id": "F-0001", "side": "new", "line": 39,
      "old_path": path, "new_path": path}],
    comment_language=language,
)
```

The caller must first validate the structured fields together with the technical finding and persist a new snapshot under existing authorization. Existing unpublished legacy findings need that new snapshot before a new plan; historical snapshots must not be patched. A caller still passing `body` must pass the exact rendered value. Arbitrary legacy proposal bodies are intentionally rejected for **new** plans; this does not invalidate retained plans.

## Comment standard and quality gate

The Markdown contains a stable Finding ID, short title, severity, disposition, evidence level and category, followed by Problem/location/condition, Actual, Expected, Impact, Required change or Suggested improvement, Evidence, Acceptance criteria / Re-Review and available verification limits. Short field values keep simple comments concise; related explanation shares a section. Recommendations and opportunities retain advisory labels.

The semantic pre-planning gate, category-specific evidence requirements and security disclosure rules are owned by the Core Skill's **GitLab comment preparation** section. This document describes the formatter's data and compatibility contract.

The deterministic gate checks schema, required fields, verified evidence, empty/generic text, exact duplicate sections, a bounded language sanity check (code in backticks is exempt), sensitive-token patterns and the existing 4096-character body budget. Lists deduplicate identical entries. It cannot establish technical truth, reliable translation, correct severity or safe exploit disclosure: those remain Evidence Validation responsibilities. Missing verification is displayed, never converted into a claimed test result. Oversized content is rejected rather than truncated; prepare concise validated facts and safe references in a new snapshot.

## Resolution replies

`TechnicalAssessment.requirements_verified` optionally records independently checked acceptance outcomes; it is included in the existing resolution content ID and Review State validation. A new reply contains Finding ID, full reviewed HEAD, technical result, verified requirements, checks actually performed, evidence, limitations and proposed Finding status. Historical records without individual criteria say so explicitly. The reply does not claim a full CI/browser pass from a focused assessment, repeat the initial finding, or treat a developer's fix claim as proof.

```markdown
### F-0001 · Re-Review

**Проверенный commit:** `<full checked HEAD>`

**Результат:** Исправление подтверждено (`fixed_verified`).

**Проверенные требования**

- <independently verified acceptance outcome>

**Проверки**

- <actually performed check and its result>

**Доказательства**

- <current code/test reference>

**Ограничения:** <remaining limits; no invented verification>

**Технический статус:** `fixed_verified`; предлагаемый статус Finding: `resolved`.

<!-- UER-RES/v1:<existing resolution content ID> -->
```

This template illustrates the format; it is not a new technical verdict on MR !6249. Existing reply/closure evidence, authorization, source-version and author checks remain in force. Formatter support does not add reply/resolve MCP capabilities; actual sending still requires a supported revision-checked profile.

## History and idempotency

- The Publication Plan v1 contract, canonical fingerprint/digest algorithms and `UER-PUB/v1` marker are unchanged. New rendered text changes the corresponding new fingerprint and plan digest normally. The Controlled Publisher checks structured bodies against the source Finding and refuses later changes to its structured fields.
- Old plans are validated and consumed as immutable artifacts; no re-rendering, migration, fingerprint rewriting or note editing occurs. Linked historical findings are skip-only even without new presentation fields. Their new skip-plan items may contain a description for local diagnostics; they cannot cause a POST.
- Review State linkage, attempt-before-POST recovery, source/revision gates and Finding ↔ Discussion ↔ Note mapping remain unchanged. Existing publication retry/recovery and one-use grant tests run against the new bodies.
- Technical replies retain `UER-RES/v1:<resolution ID>`. Exact legacy and current ru/en renderings are recognized only with trusted writer identity. A locale change returns `ALREADY_REPLIED`; a marker alone cannot establish a trusted reply.
- The retained pilot plan fixture still validates with fingerprint `80dd4332883b66c61001182fed83342290313de37ecc025d099e1a6a756ee366` and digest `c2f675317a3598a337ac74c07f791c58f93e0cfd6431fe3c4c1350cd597fbd3a`.

Backward compatibility means the updated reader accepts historical v1 snapshots, plans and replies. Deploy the formatter, executor and extended schemas together before writing new structured snapshots: an older reader with `additionalProperties: false` cannot consume the new optional fields. No installed runtime, signed operator policy or external state is modified by this change.

## F-0001 Russian example

The example below is generated by the actual formatter from the retained **initial** F-0001 evidence fixture. Its original evidence strings are retained; relevant initial-snapshot limitations are stated in Russian. Unrelated state-storage coverage is not repeated in the finding. These are historical test results, not checks rerun on Agro during this task, and not a statement about the MR's current condition. The publisher would append a newly computed `UER-PUB/v1` marker only under separate publication authorization. Existing note `307142` is unchanged.

```markdown
### F-0001 · Некорректный `aria-expanded` на мобильном устройстве

P2 · Required Fix · Evidence: verified · Accessibility

**Проблема** — `resources/agro/app/src/shared/ui/AppDisclosure/AppDisclosure.vue:39`

Триггер сообщает о закрытом содержимом при открытом диалоге. При `mobile=true` и `open=true`.

**Фактически:** `aria-expanded=false`, хотя управляемое содержимое присутствует.

**Ожидается:** `aria-expanded` отражает открытое управляемое содержимое.

**Последствия:** DOM передаёт противоречивое состояние доступности.

**Обязательное исправление:** Синхронизировать `aria-expanded` с управляемым содержимым.

- Сохранить поведение desktop и открытие bottom-sheet.

**Доказательства**

- HEAD:623041869d5314e906dc1e26e32a0b92dcda6b7d:AppDisclosure.vue blob 533d3f9c9f22507491f70dedeb3a0f8e4ca07b0e
- Vitest focused reproduction: Uer6249Head.spec.ts, 2/2 passed, exit 0, 2026-10-29T07:29:43Z; mobile open dialog and aria-controls target exist while aria-expanded is false; desktop open state is true
- Existing AppDisclosure.spec.ts focused run: 2/2 passed, exit 0; mobile test omits aria-expanded assertion
- BASE:42041b8c5543ff72bf61919fe5618d698947089a line 37 binds aria-expanded to open; HEAD line 39 binds open && !mobile

**Критерии приёмки / Re-Review**

- Проверить `aria-expanded` для mobile open/closed и desktop.

**Ограничения проверки**

- Вывод screen reader не проверялся.
- Полный Vitest, verify:ci и browser E2E не запускались в исходной проверке.
```
