# UER Phase 3.7 — Controlled E2E Runbook

> Architecture v2: основной сценарий — [Interactive Workflow](uer-interactive-workflow.md). Этот документ сохраняет предыдущий Signed Policy / operator workflow и исторические evidence для [Optional Autonomous Mode](uer-autonomous-mode.md); его криптографические prerequisites не обязательны в интерактивном режиме. Действующие signed contracts и запреты сохраняются.

Общий статус Phase 3: **BLOCKED** до фактически разрешённого write E2E. Этот runbook не является signed policy, grant или разрешением на запись.

## Конкретный предлагаемый test object

- GitLab: корпоративный pinned origin; project `388`, `smirnov_u/boxib`.
- Новый source branch: `codex/uer-operations-e2e-3-7`; target: `iss_master_rev`.
- Title: `Draft: test: UER Phase 3.7 controlled operations — NO MERGE`.
- Изменения: изолированный fixture `resources/agro/app/.review/e2e/phase37/`, не импортируемый приложением. Код и regression test показывают простой дефект выбора busy label; отдельный фикс устраняет его. Никаких изменений runtime Agro или deployment CI.
- Подготовка fixture и MR payload: `components/uer/evals/phase37-e2e/`. Payload — предложение создания MR, не команда исполнения и не execution policy.
- Source HEAD подготовлен локально: `4f93f3864f45379c0112dd7b42cee97a10abb9d9`, parent/target `42041b8c5543ff72bf61919fe5618d698947089a`. Новый MR IID **ещё не назначен**: он появится только после отдельно подтверждённых push/create. Не угадывать IID и не подписывать wildcard scope.
- Предлагаемый actor — текущий credential owner, ожидаемый ID `83`; перед любым разрешением получить фактический ID read API. Несовпадение — STOP.
- !6266 и !6249 не используются для Approval. Их DENY сохраняется.

## Обязательные security и deployment prerequisites

1. Владелец подтвердил инвалидирование старого токена и установку нового. Старым токеном не проверять внешние серверы.
2. Candidate содержит общий origin guard всех трёх HTTP методов, redirects запрещены, synthetic tests и независимый audit завершены.
3. Exact tested local commits, immutable image digest, clean build context без credentials, explicit API base и independent origin pin. Корпоративный HTTP допускается только в явно разрешённом read-only smoke; дальнейшие write-настройки должны быть предъявлены отдельно.
4. Active MCP не переключать без отдельного согласования exact digest/profile и rollback. Новый candidate можно проверять отдельным stdio reader без переключения active MCP.
5. До первых remote writes показать пользователю этот объект, exact локальный diff/HEAD после подготовки, перечень branch push + create-MR writes и результат их локальной проверки. Получить подтверждение. Пока этого нет — MR не создавать и branch не отправлять.

## Что должен разрешить владелец policy

После создания нового Draft MR владелец подписывает exact project/MR/target scope с коротким expiry и явными правами на нужные действия:

- `save_review_state`, `publish_required_finding` — для фактического независимого initial review и finding publication.
- `reply_to_discussion`, `resolve_discussion` — только для соответствующего `FIXED_VERIFIED` finding.
- `approve_mr` — только после актуального независимого review и всех gates.
- `publish_recommendation` и `merge_mr` — `disabled`; никаких risk-acceptance grants.
- Для Draft и отсутствующего test-branch pipeline владелец отдельно выбирает gates: либо реальный обязательный successful pipeline, либо явно подписанные `allow_draft=true`, `require_pipeline=false` для изолированного test fixture с проверенными локальными quality gates. Default старых envelopes не меняется.

Не создавать/подписывать envelope от Development Agent. Не редактировать existing policy !6266. Не переносить test scope на рабочие MR. CE effective eligibility разрешает только upstream capability и не заменяет grant.

## Последовательность разрешённого E2E

1. **Preflight.** Проверить token incident prerequisites, source/target SHA, actual actor, CE version/revision и endpoint provenance, полный MR context, notes и отсутствие Merge. Сохранить before fingerprints. Unknown/missing/error — STOP без записи.
2. **Initial review и Policy Evaluation.** Зафиксировать immutable target policy/code snapshots. Independent Reviewer находит дефект fixture, parent валидирует evidence. На exact signed scope сохранить State и опубликовать ровно один finding в существующем workflow. Перечитать publication/State. На timeout сначала reconcile, не повторять POST вслепую.
3. **Fix и re-review.** После отдельного разрешённого push исправления получить новый HEAD и полный context. Existing Incremental Planner и независимый Reviewer подтверждают `FIXED_VERIFIED`; сохранить и восстановить актуальный State. Старый review не разрешает новый HEAD.
4. **Preflight перед operational writes.** Показать пользователю exact MR URL/IID, actor, signed policy identity/expiry/actions, review snapshot, HEAD и discussion ID, writer profile/digest, результаты `reply/resolve/approve --preflight`. Не заменять missing reply ложным `ALLOWED`: resolve требует уже проверенного технического ответа. При необходимости сначала предъявляется разрешённый reply, затем новый dry-run resolve.
5. **Resolve Discussion.** После требуемого подтверждения опубликовать bound technical reply, если он отсутствует. Проверить marker/body/actor/note ID. Повторно проверить policy, выбранный snapshot, полный revision и notes digest, затем PUT resolve. Новый/изменённый неоценённый reply — STOP.
6. **Read-after-write resolution.** Требовать actual `resolved=true` у resolvable notes. Если reread недоступен — `VERIFICATION_INCONCLUSIVE`, reconcile до повтора. Technical State не переписывать в операционный status.
7. **Approval Evaluation.** Signed scope + актуальный выбранный State + Pass/evidence + отсутствие Required Fix/P0/P1 + свежие discussion bindings + обязательные quality gates + actual actor + CE/EE provider + synchronization readiness. Проверить текущий target/source/diff SHA. Повторный DENY — нормальный результат, не обходить.
8. **Approve MR with SHA binding.** После предъявленного успешного dry-run и подтверждения вызвать только `approve_mr_revision_checked` через `mr_approver`, POST с reviewed `sha`, transport retries=0. Ни legacy approve, ни Merge.
9. **Read-after-write approval.** Требовать именно actual actor в `approved_by`, согласованный `user_has_approved`, тот же HEAD/target/diff и готовое состояние. Глобальный `approved` не является доказательством. Потерянный POST response может быть reconciled, если факт подтверждается read API.
10. **Idempotency.** Повторить разрешённые reply/resolve/approve. Ожидать `ALREADY_APPLIED`, без дополнительных notes/discussions/POST. Сравнить before/after IDs, contents и State history. При расхождении STOP.
11. **Audit Trail Verification.** Сверить project/MR/action/actual actor, verified policy identity, pinned review snapshot/HEAD, idempotency identity, before-write receipt и verified reread. Проверить секреты локальным scanner без вывода значений. Если audit save упал после remote success, новый запуск восстанавливает факт из GitLab.
12. **Final E2E Verdict.** PASS только при реально выполненных и перечитанных разрешённых writes, корректном повторе и `merged_at=null`. При незавершённом шаге общий Phase 3 остаётся BLOCKED. Закрытие/удаление тестового MR и branch — отдельные согласованные cleanup writes.

## Safe refusal и recovery

- Signature/expiry/scope/policy change: DENY, никакого нового grant от агента.
- HEAD/snapshot/reply drift: STALE, новый read + при необходимости независимое re-review; не автоматический approve нового HEAD.
- Unknown POST/PUT outcome или audit failure: перечитать точный thread/approval state, сверить identity/marker/HEAD, затем решать повтор.
- Новый actor, новая edition/revision или недоступные API: fail-closed, не подменять неизвестное успешным capability.
- Не восстанавливать уязвимую старую HTTP-конфигурацию молча. Rollback требует отдельного решения и прекращения writes, пока безопасность не доказана.
