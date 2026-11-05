# GitLab Review Operations v1 — Phase 3

> Current State persistence uses the [private local SQLite store](uer-review-state-v1.md). Review/publication snapshots stay outside MR; GitLab receives only validated findings and substantive technical replies, with no State notes or save notifications. Legacy pilot notes below remain read-only import evidence. Operation authorization, revision/discussion gates and Approval checks are unchanged.

> Architecture v2: основной сценарий — [Interactive Workflow](uer-interactive-workflow.md). Этот документ сохраняет предыдущий Signed Policy / operator workflow и исторические evidence для [Optional Autonomous Mode](uer-autonomous-mode.md); его криптографические prerequisites не обязательны в интерактивном режиме. Действующие signed contracts и запреты сохраняются.

> Текущие security remediation, точный CE provider и условия переключения приведены в [Phase 3.7 readiness](uer-phase-3.7-readiness.md). Ниже сохранены ранние результаты Phase 3; ограничение CE provider до доработки не является текущим source-backed capability contract.

Аудит и локальная реализация: 02.11.2026. Live-кейс: `388!6266`, только чтение и dry-run. Полный write E2E этой фазы **не выполнен**.

## Ответственность и путь исполнения

```mermaid
flowchart LR
  R[Independent Reviewer: read only] --> S[Validated append-only Review State]
  S --> P[PolicyAuthority: signature, scope, operation, expiry]
  P --> H[HybridExecutor: current technical and GitLab gates]
  H --> O[Parent operator: private profiles, journal, final policy reread]
  O --> M[Existing GitLab MCP: revision and actor checks]
  M --> A[GitLab API: sha-bound approve or discussion write]
  A --> V[Independent API reread and receipt]
```

Reviewer, Evidence Validation, Incremental Planner и State Store не заменены. `resolved` в Review State — технический результат; GitLab discussion `resolved=true` — отдельный операционный результат. Новый журнал не является второй моделью findings. Merge capability не добавлена.

Основные файлы: `src/uer_hybrid/{policy,service,operator_runner,operations}.py`, `src/uer_state/mcp_gateway.py`, `scripts/uer_hybrid_operator.py`, `scripts/uer_operator_publication.py`. Пути относительно `components/uer`.

## Подтверждённые проблемы до изменения

1. GitLab MCP на базе `c25f3bf68d4089b788f5f00e1f5ed0da2a6cdd47` содержит legacy `approve_mr`: POST без `sha`, текстовое сообщение об успехе без reread. Он доступен только в `legacy`, не в активном reviewer profile. Наличие этого tool не означает наличие controlled Approval.
2. Toolkit имел заготовку `HybridExecutor.approve_mr` и gateway-вызовы несуществующих `get_mr_approval_context` / `approve_mr_revision_checked`, но CLI и builder не предоставляли approved capability. Заготовка проверяла только ответ записи, повторяла Approval и доверяла составным флагам качества без реализованного API-контракта. Regression tests воспроизвели ошибочное принятие чужого actor, незавершённой синхронизации и неподтверждённого результата POST.
3. Draft и непустой successful CI были безусловными gate. Они теперь явно отделены от GitLab Merge settings; старые signed envelopes сохраняют прежние консервативные defaults.
4. Resolve/reply существовали в MCP profile `discussion_writer`, с revision checks, marker/idempotency и reread. Однако новый reply между первым чтением discussion и PUT не проверялся. Stateful tests воспроизвели гонку; добавлены повторное чтение и digest связи с оценёнными notes.
5. Старый `--preflight` подменял write invoker исключением после открытия writer profile. Теперь preflight открывает только read profile и возвращает `ALLOWED` либо явный отказ без GitLab записи.

## Signed policy и доверие

`PolicyAuthority` проверяет существующий JSON Schema v1, HMAC-SHA256 над canonical JSON, exact project/MR/target-branch scope, отдельный mode каждой операции, ограничения MR, approval exclusions и `expires_at`. `manual` не считается автоматическим разрешением. Merge automatic запрещён. Недействительная, отсутствующая или просроченная policy не разрешает запись.

Trust anchor — приватный HMAC key доверенного оператора, **не** project adapter, MR description или note. Текущая схема уже содержит отдельные `reply_to_discussion`, `resolve_discussion`, `approve_mr`. Новых разрешений для этих операций не требуется вводить в схему.

Единственное необязательное расширение формата — `approval_gates: {"allow_draft": boolean, "require_pipeline": boolean}`. Если его нет, действуют прежние `false/true`. Старые envelope и подписи не переписываются. Поля должны быть подписаны владельцем policy; добавление их Development Agent не разрешает. Старый verifier отвергнет новый envelope с полями; сначала обновляется verifier, затем владелец может выпустить новую policy. Сам формат старых документов остаётся принимаемым.

Оператор повторно читает исходный private envelope перед каждым вызовом write profile, проверяет подпись/expiry и равенство исходному envelope. Executor повторно проверяет решение перед записью. Удаление/замена файла, смена signature, scope или permissions блокирует текущий запуск; требуется новое чтение и оценка. Это локальный механизм отзыва путём замены/удаления активного envelope, не централизованный revocation service. Ключ закреплён на запуск; его смена требует перезапуска. Валидный старый envelope нельзя отозвать глобально во всех независимых копиях без нового доверенного источника.

HMAC verification технически позволяет обладателю key также подписывать policy. Файловые права и role separation не создают OS isolation между процессами одного пользователя. Development Agent в этой работе не подписывал policy и не расширял действующие grants. Для независимой криптографической границы нужны отдельный signer и публичный verification key либо внешний authorization service; это отдельное архитектурное решение, здесь оно не внедрялось.

## Resolve и reply

Используется существующий `prepare_follow_up_reply`, а не новое состояние `RESOLUTION_ELIGIBLE`. Gate проверяет актуальный trusted snapshot, техническое closure evidence, связь finding → publication record → исходные discussion/note/fingerprint и доверенного publisher, marker/body/actor ответа, отсутствие новых неоценённых replies, ревизии source/target/diff и разрешение policy.

Перед записью повторяются policy, State, revision, actor и discussion reads. Toolkit передаёт `expectedDiscussionSha256`: SHA-256 JSON-массива `[note ID, author ID, body, updated_at, system]` для каждой note, UTF-8 без ASCII escaping. MCP сверяет digest и повторно читает discussion после revision/identity read. API PUT выставляет только `resolved=true`; reopened/unresolve операции нет. Успех требует reread с фактическим resolved у всех resolvable notes на MCP boundary и reread в Toolkit. Повторное выполнение распознаёт точный доверенный reply или уже закрытую discussion. State не переписывается ради операционного receipt.

API не поддерживает атомарный conditional resolve по HEAD или digest: между последним GET и PUT остаётся короткое внешнее окно гонки. Внутри процесса MCP записи сериализуются, а один operator journal сериализует процессы на одном хосте. Это не распределённая блокировка всех GitLab clients. Новый reply после последней проверки может потребовать reconciliation; абсолютная атомарность не заявляется.

## Controlled Approval

Новые MCP tools: `get_mr_approval_context` (read) и `approve_mr_revision_checked` (write). Последний доступен только при `MCP_CAPABILITY_PROFILE=mr_approver` и `GITLAB_APPROVAL_WRITE_ENABLED=true`. Reviewer не получает этот profile. Legacy `approve_mr` никогда не используется как fallback.

Контекст содержит только GitLab facts: actor/membership, full revision, MR state/Draft, effective `user_can_approve`, approving user IDs, approval settings и rules, pipeline SHA/status, готовность commit processing. Он не утверждает, что ревьюер выполнил Evidence Validation или quality gates. Неполные settings/rules, hidden pending rules, неизвестные права и reauthentication block автоматический путь. Self-approval проверяется по effective author setting и фактическому actor; committer restriction учитывается по authoritative effective `user_can_approve`, идентификация по commit email не выполняется.

Toolkit требует актуальный уникальный State, `Pass`, подтверждённые coverage/evidence, отсутствие active Required Fix/P0/P1, закрытые связанные обязательные discussions и policy-required gates. Последние перечитываются перед записью. При обязательном pipeline нужны `status=success` и `pipeline.sha == reviewed HEAD`. Полный обязательный coverage не заменяется одной успешной CI job.

MCP проверяет collected diff, ненулевой `patch_id_sha`, согласие `diff_refs` и revision, отсутствие `checking`/`approvals_syncing`/`unchecked`/`preparing`, и повторяет identity/revision read после чтения constraints. POST `/approve` передаёт `{ "sha": reviewedHead }`, transport retries = 0. GitLab должен отклонить иной HEAD (`409`). SHA binding и ожидание обработки commit соответствуют [официальному API](https://docs.gitlab.com/api/merge_request_approvals/). Правила и возможности tier описаны в [GitLab Approvals](https://docs.gitlab.com/user/project/merge_requests/approvals/).

POST response не считается доказательством. MCP и Toolkit независимо перечитывают approval state, actor и revision. Потерянный ответ может быть reconciled, если approving actor фактически присутствует на том же HEAD; иначе `VERIFICATION_INCONCLUSIVE`. Повторный запуск читает GitLab и возвращает `ALREADY_APPLIED`. Approval не означает Merge readiness и не выполняет Merge.

## Journal и запуск

Для `reply`, `resolve`, `approve` CLI использует private JSONL journal (`--audit`, по умолчанию рядом с envelope). Каталог должен быть operator-owned `0700`, файл — `0600`. Append + fsync выполняется до записи и после результата; flock сериализует один journal. Потеря локального конечного receipt не приводит к слепому повтору: следующая операция восстанавливает facts из GitLab. Если audit недоступен до записи, write не выполняется. После remote success ошибка audit не превращается в успешный receipt.

Receipt фиксирует project/MR/action, actual actor, policy ID и digest, review snapshot, HEAD, stable idempotency identity, время, dry-run, policy evaluation, безопасную выжимку результата и reread status. Reply bodies, полный HTTP response, токены и key не пишутся. Отказ на старте CLI (missing/schema/signature policy failure) тоже сохраняется в private journal без открытия writer. Неподтверждённый snapshot обозначается `null`, запрошенный snapshot — отдельно; недоступная identity обозначается `null`, не подменяется configured actor.

Текущий entry point с подготовленным runtime:

```text
RUNTIME_PYTHON components/uer/scripts/uer_hybrid_operator.py approve \
  --envelope PRIVATE_ENVELOPE --key PRIVATE_KEY --mcp-config PRIVATE_CONFIG \
  --expected-state-id RECOVERED_SNAPSHOT_ID --audit PRIVATE_JOURNAL --preflight
```

`resolve` / `reply` также требуют `--finding-id` и `--reply-file`. `--preflight` запускает только reader; `ALLOWED` в этом режиме означает, что gates прошли на read actor, а не доказанную работоспособность writer credentials. В настоящем запуске нужен отдельный `mr_approver` или `discussion_writer` argv profile. Фактический writer token проверяется и привязывается к configured actor; writes другого profile запрещены по точному allowlist. Не передавайте key/config reviewer.

## Диагностика !6266

Подписанный envelope находится в private operator artifacts `/private/tmp/uer-e2e2-coordinator/hybrid-envelope.json`; конфигурация и key остаются рядом, вне Git. Локальный `authorization.md` описывает четырёхчасовой E2E grant только на state и Required Fix publication; криптографическая проверка подтверждает payload относительно имеющегося operator key, а не независимую личность создателя этого файла.

Проверено live 02.11.2026:

- GitLab `18.11.12`, revision `592c6ce238b`, `enterprise=false`.
- Actor `83`, effective membership `40`, MR author также `83`.
- MR открыт, Draft, HEAD `ffe41c7ab44337f34272f601a5bc6ccd4ae771b9`, diff version `256270`.
- Trusted history `READY`, 5 snapshots, duplicates отсутствуют. Latest: `UER-388-6266-256270-ffe41c7a-follow_up-state-v1`; `Pass`, F-0001 technical `resolved` с `FIXED_VERIFIED` evidence. Исходное ревью и его тесты не выполнялись заново в этой фазе.
- Policy `agro-clean-e2e2-388-6266-20261102`, HMAC проверен; `resolve_discussion=disabled`, `reply_to_discussion=disabled`, `approve_mr=disabled`, `excluded_approval_mrs=[6266]`. Два повторения каждого preflight: `DENIED_BY_POLICY`, причины — disabled resolve и explicit approval exclusion.
- Discussion `ea427366107f617172976b1bac437d6e35a11cd2` открыта. `/approvals`: `user_can_approve=true`, actor ещё не approved. Project approval settings и `/approval_state`: `404`; controlled context сообщает `constraints_verified=false`, поэтому `can_approve=false` в controlled contract.
- Pipeline/head_pipeline отсутствуют. Project `only_allow_merge_if_pipeline_succeeds=false` и `only_allow_merge_if_all_discussions_are_resolved=false`: это Merge settings, не разрешение на Approval. Старая Hybrid policy/runtime сохраняет обязательный pipeline default.
- 10 notes полностью совпали до/после четырёх preflight, normalized page SHA-256 `411c4a7d5f93b11112e1082759f3ab9b982972af05e7b87e374e1fffb066322f`. Новых notes, replies, resolution, approval, merge нет.

Read-only интеграционные artifacts: `/private/tmp/uer-phase3-audit/{final-diagnostic.json,operations.jsonl,live-dry-run.log}`. Candidate profile отдельный, рабочий image tag и global MCP configuration не переключались.

## Проверки и оставшиеся gates

Синтетические тесты покрывают missing/invalid/expired/out-of-scope policy, stale HEAD/State, actor/role, incomplete evidence/required fixes, discussion links/marker/duplicates/new replies, approval synchronization, self-approval/reauth constraints, API errors/readback, repeated operations и local-audit recovery. Тесты запускаются в Docker. Конкретные итоговые количества и результаты финального bounded review фиксируются в отчёте о завершении.

| Направление | Статус | Основание |
| --- | --- | --- |
| Аудит архитектуры и живого !6266 | PASS | Source + API observations |
| Controlled resolve/reply, локальная реализация | PASS | Behavioral/race/recovery tests |
| Controlled approval, локальная реализация | PASS | SHA binding, gate, reread, idempotency tests |
| Signed policy DENY на !6266 | PASS | Реальный повторный preflight, notes unchanged |
| Реальный Resolve новой реализации | NOT TESTED | Policy запрещает запись |
| Реальный Approval новой реализации | NOT TESTED | Policy exclusion; CE constraints API unavailable |
| Полный разрешённый write E2E | BLOCKED | Нет подходящего signed scope и подтверждённого test object |
| Автоматический Merge | NOT TESTED | Не входит в задачу, capability не добавлена |

## Готовность контрольного E2E

Из исследованных active grants !6266 — единственный scope текущей policy и одновременно запрещён для resolve/approval. Не выбирался произвольный рабочий MR и не искались кандидаты среди чужих рабочих MR.

Следующий безопасный объект — отдельный test Draft MR с явно согласованным no-merge scope, созданный после решения владельца policy. Нужны:

1. Точное test project/MR, source/target, actor, связанный finding/discussion и frozen HEAD.
2. Подписанное владельцем разрешение на reply/resolve/approve; при необходимости явно заданные Draft/pipeline gates. Development Agent не подписывает и не расширяет grant.
3. Поддерживаемый API фактических approval constraints. Для CE 18.11.12 требуется отдельно согласовать опору на authoritative effective `/approvals.user_can_approve` при отсутствии Premium settings/rules, либо предоставить доверенный источник этих ограничений. Текущее решение fail-closed, автоматического CE fallback нет.
4. Prepared read/discussion_writer/mr_approver profiles на проверенном candidate digest и все обязательные quality gates. Writer identity должна быть действительно eligible; текущий actor совпадает с автором !6266, что нельзя молча игнорировать.
5. Dry-run с конкретным объектом, policy identity, snapshot, SHA, operation list и ожидаемыми writes; предъявить его пользователю для подтверждения контрольного запуска.
6. После отдельного подтверждения: reply → resolve → reread → approve с sha → reread → повтор без новых writes → проверка `merged_at=null`.

Phase 3 нельзя считать полностью завершённой до этого фактического write E2E. Нужды в замене State Store, Reviewer или в отдельном MCP не выявлено.

## Итоговая локальная верификация 02.11.2026

- Toolkit: **286/286 PASS** в штатном Docker image: toolkit 16, UER 232, git-change-management 19, redmine-task-management 19. Installer использует только temporary homes.
- MCP: **115/115 PASS**, TypeScript typecheck, ESLint и Prettier PASS в Docker после применения patch в отдельный worktree.
- Обновлённый UER Skill: `quick_validate.py` PASS в Docker.
- Независимое bounded review выявило два P1 дефекта: подмена выбранного snapshot между загрузками и игнорирование изменённых ранее оценённых replies при Approval. Оба воспроизведены автором RED→GREEN и исправлены: snapshot закреплён во всех recovery/prewrite проверках, approval использует существующие reply ID/timestamp/hash bindings. Повторного независимого review после исправлений не было; автор выполнил полный Docker suite.
- Добавлен полный разрешённый **синтетический** lifecycle reply → resolve → approve → repeat с одним reply, одним resolve и одним approve; это не live write E2E.
- MCP patch применён в изолированном worktree `/private/tmp/uer-phase3-mcp-worktree`, branch `codex/uer-gitlab-operations`, base `c25f3bf68d4089b788f5f00e1f5ed0da2a6cdd47`. Исходное MCP worktree сохранено. Переносимый patch — `components/uer/patches/uer-phase-3-gitlab-operations.patch`.
- Ни коммит, ни push, ни переключение рабочего MCP image/config не выполнялись. Подписанный envelope и key не изменялись.

## Ошибка начальной диагностики

Первый отдельный read-only запрос version был ошибочно запущен без Self-Managed base URL: существующий GitLabClient использовал default `gitlab.com`, отправил туда token header и получил `401`. Ошибка обнаружена и явно сообщена пользователю; последующие live-запросы адресованы `gitlab.lwo.by`. Значение token не печаталось и не сохранялось в artifacts. Это фактическая отправка credential внешнему сервису; ротация/отзыв токена в этой работе не выполнялись.

Финальная повторная read-only проверка выполнена на candidate `sha256:f3fe412284b8b9d0048e71c763ef32b56c842ee02620542e8d791f302faac7d4` около 12:16 Europe/Minsk. Все восемь изменённых MCP source/test файлов побайтно совпадают между clean build context и worktree. Четыре preflight снова дали ожидаемый DENY; exact HEAD/target/diff version совпали с State; те же 10 notes и page hash остались неизменными.
