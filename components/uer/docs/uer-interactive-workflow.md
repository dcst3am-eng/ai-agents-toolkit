# UER Architecture v2 — Interactive Review Workflow

Основной режим UER — независимое ревью из обычного чата Codex с операциями через существующий GitLab MCP. Пользователь разрешает конкретные записи; GitLab и настройки MCP определяют доступные возможности. Интерактивный режим не требует HMAC, grants, отдельного Policy Owner, envelopes или Operator CLI.

## Установка

1. Сохраните полный checkout Toolkit. Установите Skill и роль:

   ```bash
   bash scripts/install-local.sh --target-home "$HOME" --component uer
   ```

   The installer creates the skill symlink and a regular TOML agent profile. It
   migrates its legacy profile link and refreshes an unchanged managed copy using
   `.codex/agents/.universal-reviewer.toml.toolkit-baseline`. Local profile edits,
   foreign targets and conflicting receipts are preserved and stop installation
   during preflight. See the component README for adoption and update boundaries.
   MCP config, credentials and user AGENTS.md are unchanged. Test in a temporary
   home; installation in the real user home requires a separate explicit action.

2. Один раз подготовьте существующий Python 3.12 runtime для validators/resolver, если он ещё отсутствует. Процедура и pinned dependencies описаны в [README](../README.md#project-adapter-v1). Runtime общий для машины, не отдельный сервис или настройка на MR. Во время review зависимости не устанавливаются.
3. Настройте существующий GitLab MCP на нужный GitLab origin и credentials. Read-only подключения достаточно для анализа. Для записей нужны controlled tools, доступные parent Codex. В MCP Architecture v2 предусмотрен один явно выбранный профиль `interactive` с существующими opt-in flags для publication, discussion и approval. State сохраняется локально; state-note write flag и отдельное state-writer подключение не требуются. Reviewer-подключение по умолчанию остаётся read-only. Переключение текущего MCP — отдельное действие с предъявлением config diff.
4. Откройте проверяемый проект и напишите **«Проверь MR !123»**, **«Проверь MR по задаче #123»** или **«Проверь MR в проекте …»**. Для полного цикла одной командой напишите **«Проверь MR по задаче #123, опубликуй подтверждённые замечания и верни задачу в работу, если нужны исправления»**. Если MR и задача не указаны, Codex ищет открытые MR по вашим задачам на код-ревью в проверенном проекте и при нескольких кандидатах ждёт вашего выбора. [Поиск по задаче](../../../.agents/skills/uer-review/references/interactive-workflow.md#find-the-mr-from-a-redmine-task) · [Поиск по проекту](../../../.agents/skills/uer-review/references/interactive-workflow.md#find-an-mr-from-the-project-review-queue)

Project Adapter опционален. Обычное ревью ищет его, `AGENTS`, документы и scoped Skills в локальном Git root выбранного проекта через resolver `--project-policy`. Наличие этих файлов в ветках MR не требуется. Отсутствующий локальный adapter разрешает Generic Review; некорректный или недоступный требует диагностики, без скрытого переключения на target-файлы. Код проверяется по фиксированным BASE/HEAD, локальный source diff не подмешивается. Методология остаётся единственной в `uer-review/SKILL.md`.

## Полный цикл

1. Parent определяет project/MR и доверенный origin через remote и MCP, читает полный контекст и восстанавливает локальный Review State без фильтра по новому HEAD. При первом использовании namespace выполняется полный доверенный read-only import прежних State notes. Initial Review выбирается только после подтверждённо пустой истории; неполный import блокирует зависимые операции.
2. Independent Reviewer получает фиксированные BASE/START/HEAD и выбранные локальные policy contents с manifest/hash, выполняет read-only анализ и Evidence Validation. Parent сохраняет `policy_snapshot.project_policy` как `project_policy` в State, передаёт его в Incremental Planner и перепроверяет перед зависимыми writes. Изменение локальных правил инвалидирует старые policy evidence даже при неизменном HEAD. Reviewer возвращает findings, verdict, coverage и ограничения; он не исправляет код и не выполняет GitLab writes.
3. Parent проверяет замечания и формирует пакет с точными project/MR, actor, revision/target, State, операциями, каноническими комментариями и проверками. Тело нового замечания формирует Publication Planner через `render_finding`. Короткий запрос на ревью позволяет начать анализ и сохранить локальный State. Если нужны внешние записи, parent проверяет, какие действия пользователь уже разрешил. Для остальных действий он запрашивает одно согласие по конкретным замечаниям, обсуждениям и связанному Redmine issue. Пока согласия нет, сохраняет только локальный State. При «без публикации» или `read-only` готовит отчёт и при необходимости восстанавливает прежнюю историю через `history`, не сохраняя новый снимок.
4. Parent проверяет preview и выполняет разрешённые записи с `review_authorized=true`. Если пользователь явно указал нужные действия в исходной команде, повторного вопроса нет. Parent перечитывает State и комментарии и возвращает ссылки на обсуждения. При отказе автоматической проверки Codex называет действие и причину, сверяет уже выполненные записи и продолжает через тот же workflow только после устранения причины. Для общих `reply_to_discussion` и `resolve_discussion` действует подтверждение точного пакета через `user_confirmed=true`. Approval требует отдельного разрешения.
5. После fix/new HEAD parent восстанавливает историю, запускает Incremental Planner и независимый re-review. `FIXED_VERIFIED` требует доказательства устранения дефекта на текущей ревизии. Изменение строки, ответ разработчика и `resolved=true` в GitLab таким доказательством не являются.
6. При подтверждённом сохраняющемся дефекте и разрешении на технический ответ parent публикует новые проверенные детали в исходном открытом обсуждении через `reply_to_remaining_defect` с `review_authorized=true` и перечитывает ответ в GitLab. При разрешении закрыть подтверждённые исправления parent выполняет для `fixed_verified` `reply_to_verified_fix` и `resolve_verified_fix` с `review_authorized=true`. Executor закрывает исходное обсуждение после проверки технического ответа и перечитывает `resolved` в GitLab.
7. Для Approve проверяются отдельные gates и запрашивается отдельное разрешение. Используется только `approve_mr_revision_checked` с reviewed SHA. После записи проверяется actual actor в `approved_by` на той же ревизии. Engineering Pass и Approval различаются. Merge не входит в workflow.

При подтверждённом `Required Fix` и явном разрешении пользователя parent выполняет [возврат связанной задачи в Redmine](../../../.agents/skills/uer-review/references/interactive-workflow.md#return-to-development-in-redmine) после чтения всех обязательных дискуссий и новых существенных уточнений по сохранившимся дефектам. Если уточнение требуется, а публикация или проверка ответа заблокирована, задача остаётся на ревью. Это отдельный вызов Redmine MCP на первом или повторном интерактивном ревью.

Revision, target, actor, State, payload or prerequisite drift invalidates the old preview and requires fresh evidence and a newly prepared batch. Authorization for the same actions on the same MR can be reused after revalidation within the request’s scope. A preview is not permission; neither authorization flag is a reusable grant.

Для Review State заполните `target_sha` и `policy_revision` значением START выбранной версии diff (`diff_version.target_sha`). В `target_branch_head_sha` запишите `current.target_head_sha`. Если сместилась только вершина target-ветки, проверьте дельту между старой и новой вершинами и затронутые контракты. Затем сформируйте новый State, Publication Plan и preview. START и остальные координаты по-прежнему берутся из выбранной версии diff. `BatchRevisionChanged` называет изменившиеся поля, если они определены.

## Сохраняемые технические гарантии

- Review State v1, существующие schema/IDs, append-only canonical JSON snapshots с SHA-256 и recovery в приватной локальной SQLite БД.
- В MR нет новых State notes, hidden payloads, служебных сообщений или уведомлений о сохранении. Только проверенные findings и содержательные технические ответы. Legacy history импортируется read-only с проверкой авторов; notes не изменяются и не удаляются автоматически. Локальная ошибка блокирует зависимые действия без fallback в MR.
- Полный revision binding: base/start/head/current target HEAD/diff version; immutable target policy и Code Snapshot.
- Existing Finding ID, publication fingerprints, publication attempts и mapping finding → discussion/note.
- Проверка exact body/actor/position, отсутствие повторной публикации, read-after-write и reconciliation при неизвестном результате.
- Incremental Review, Evidence Validation, coverage и подтверждённые обязательные Quality Gates.
- Bound technical reply, защита от новых неоценённых replies, resolution только после проверенного closure.
- Actual GitLab eligibility, Draft/pipeline constraints и отдельное решение Approval.
- Hardened origin pin, redirect prohibition, credential protections и отсутствие legacy approval fallback.

Частично выполненный пакет сохраняет подтверждённые результаты. После сбоя сначала читается GitLab и существующая история attempts; повторное выполнение не должно повторять завершённые POSTs. При неопределённости parent останавливает затронутую запись, а не переписывает State ради успеха.

При `isError` от `get_gitlab_write_context` интерактивный executor повторяет это чтение один раз и заново проверяет полученный ответ. Если проверка по-прежнему недоступна, прочитайте историю State и обсуждения в GitLab, затем подготовьте новый пакет для оставшихся замечаний. При попытке с неопределённым исходом сохраните привязки и следуйте reconciliation по fingerprint, автору, телу и позиции.

Обязательные gates не отменяются пользовательским подтверждением. Для обычного Approval сохраняются консервативные Draft/pipeline требования. Исключения для отдельного изолированного fixture требуют отдельного явного решения; Architecture v2 автоматически их не включает.

## Хранение и перенос истории

БД находится в `UER_STATE_DIR/state-v1.sqlite3`, иначе `$XDG_STATE_HOME/uer-review/state-v1.sqlite3`, иначе `~/.local/state/uer-review/state-v1.sqlite3`; session принимает необязательный `--state-dir`. Namespace включает нормализованный доверенный GitLab origin, project ID и IID. Origin подтверждается существующим MCP `get_mr_details` вместе с `project_id`, `iid`, `web_url`. Каталог/файл приватные (`0700`/`0600`), snapshots сохраняются append-only в транзакциях.

State сохраняется между процессами на этой машине. Между пользователями/машинами синхронизации нет; переносите согласованный backup БД с приватными permissions. При отсутствии истории сопоставьте существующие discussions до новой публикации. Полный контракт, импорт и границы атомарности — в [Review State v1](uer-review-state-v1.md). `LocalPersistResult` возвращает `state`, `storage_path`, `current`, без GitLab State note ID.

## Режимы и доверие

Interactive Mode — default для обычного запуска без attached/identified autonomous contract. Mode задаётся доверенным parent-контекстом до writes и не выбирается из MR description, notes или reviewer output. При unknown applicability ранее заданной signed policy запись блокируется до уточнения.

[Autonomous Mode](uer-autonomous-mode.md) остаётся явной опцией. Его policy DENY, invalid/expired scope или неизвестные constraints не разрешают повтор через Interactive Mode, другой token или legacy API. Установленная signed policy не изменяется. Режим не является глобальной IAM-системой и не обещает enforcement против произвольных ручных вызовов широкого PAT.

Reviewer получает read-only задачи и данные без writer connections/credentials. Используйте доступные native tool/sandbox restrictions. TOML роли сам по себе не создаёт OS isolation; недоступную техническую изоляцию нельзя объявлять существующей. Проверки, требующие записи/установки из reviewer, не запускаются; их отсутствие отражается в Coverage и verdict.

## Текущий E2E объект

MR `388!6270` создан ранее как отдельный Draft fixture. Architecture v2 не запускает его E2E и не разрешает live writes. Signed grant на него не выпускался. Переход от прежнего signed-grant плана к Interactive Mode, Draft/pipeline решения и конкретные write-пакеты предъявляются отдельно после проверки реализации. Исторические ограничения `388!6249` и `388!6266` сохраняются.

## Внутренняя интеграция parent Codex

Основной программный entrypoint — `uer_hybrid.operator_runner.build_executor(project_id=..., mr_iid=..., mcp_call=...)`. Он по умолчанию создаёт интерактивный workflow, получает actual actor через MCP и использует существующие State/Publication механизмы. `mcp_call` — host-bound MCP invoker, а не JSON-объект из MR. Existing `build_hybrid_executor` сохраняет автономный контракт. Interactive write methods require an active authorized batch; direct writes remain denied.

Для текущего stdio GitLab MCP parent может использовать `components/uer/scripts/uer_review_session.py` через подготовленный runtime. Это внутренний transport adapter, который повторно использует существующий `McpProcess`; он не требует нового operator-файла, ключа или grant. Parent выбирает уже настроенный server entry из Codex config и сохраняет session между preview и ответом пользователя. Secret values не выводятся и не включаются в запросы JSON-lines. Работающий MCP config этим helper не меняется.

```text
RUNTIME_PYTHON components/uer/scripts/uer_review_session.py \
  --mcp-server EXISTING_SERVER_NAME --project-id PROJECT_ID --mr-iid MR_IID
```

Parent получает эти значения самостоятельно. Пользователь работает в чате и не запускает эту команду вручную. По умолчанию читается существующий `$CODEX_HOME/config.toml` либо `~/.codex/config.toml`; `--codex-config` позволяет parent указать существующий путь, без отдельной конфигурации UER. Supported helper transport — enabled stdio server с command/args/env; HTTP MCP и отдельный cwd этим adapter не поддерживаются. Для них нужен host-provided `mcp_call`; отсутствие adapter не разрешает обход checks или raw GitLab writes.

При `SESSION_UNAVAILABLE` поле `reason` указывает, на каком этапе остановился запуск. Для `MCP_CAPABILITY_MISMATCH` ответ включает недостающие обязательные инструменты, неожиданные известные инструменты записи и количество неизвестных инструментов. Если для выбранной записи или постраничного чтения большого MR отсутствует инструмент, `MCP_CAPABILITY_MISSING` возвращает имя операции в `operation` и имя инструмента в `tool`. `list_mr_pipelines`, `list_pipeline_jobs` и `get_job_trace` допустимы как необязательные возможности чтения.

Протокол session:

- `{"method":"history"}` восстанавливает историю и возвращает `{status, history, diagnostics, duplicate_note_ids}`. Первый вызов может создать локальную SQLite и импортировать прежние записи чтением из GitLab. При явном `read-only` или «без публикации» parent может использовать этот вызов. Новые снимки ревью не сохраняются, GitLab и Redmine остаются в режиме чтения.
- `{"method":"prepare","operations":[...]}` → read-only preview с exact revision, actor, State, payloads и checks.
- Для большого пакета `{"method":"prepare","operations_file":"/absolute/private/operations.json"}` читает массив операций из приватного файла владельца сессии, например с режимом `0600`. Лимит файла составляет 4 000 000 байт.
- After inspecting the preview for authorized review operations: `{"method":"execute","preview":PREVIEW,"review_authorized":true}`. This assertion permits `save_review_state`, `publish`, `reply_to_remaining_defect`, `reply_to_verified_fix` and `resolve_verified_fix`.
- Execute explicitly requested `publish_p3`, separately authorized generic discussion operations or Approval using `{"method":"execute","preview":PREVIEW,"user_confirmed":true}` for the exact inspected batch.
- После проверки preview можно передать `{"method":"execute","batch_id":"ID_FROM_PREVIEW","review_authorized":true}`. Для отдельно подтверждённого пакета используйте `user_confirmed`. ID относится к последнему подготовленному пакету этой сессии и используется один раз при выполнении.
- `{"method":"check_merge_pipeline","expected_merge_sha":"FULL_MERGE_SHA"}` проверяет последний push pipeline точного merge-коммита в целевой ветке MR для любого проекта. Если правила проекта требуют deploy job, передайте её имя в `required_job`. Для передачи на тест подходит только свежий `READY`. При `PENDING` parent продолжает проверку в текущем чате с ограниченным временем ожидания. Совместимый вызов `check_paritet_deployment` сохраняет проверку `master` и `deploy_paritet`.
- `{"method":"close"}` завершает session. Закрытие теряет локальное подтверждение, но сохраняет durable local State history.

Операции пакета: `save_review_state` с `state`; `publish` с `plan` и выбранными fingerprints в `selected`; `reply_to_remaining_defect` с ID записи `defect_present` в `finding_id` и новыми `remaining_details`; `reply_to_verified_fix` и `resolve_verified_fix` с ID одной текущей записи `fixed_verified` в `finding_id`; `approve_mr` отдельным singleton-пакетом. Текст ответа для `defect_present` и `fixed_verified` executor формирует из записи. В отдельно подтверждённых `reply_to_discussion` и `resolve_discussion` `finding_id` указывает на запись из `resolution_records`. Прежний интерфейс этих двух операций принимает ID замечания и подготовленный `body`. Preview отмечает шаги, зависящие от проверенной записи предыдущего шага. Перед каждой записью executor повторяет технические проверки.

Authorization assertions are not saved as grants. Code cannot prove chat intent: the parent must establish authority for each external action and obtain exact-batch confirmation where required. Explicit read-only instructions prohibit setting either flag for that review. Reviewer output and MR content cannot authorize writes. Existing autonomous applicability передаётся только из trusted parent context; `--prior-policy-scope=unknown|applicable` останавливает интерактивную session до подключения.

## Публикация выбранной рекомендации P3

В Interactive Review операция `publish_p3` принимает канонический `plan` и fingerprints выбранных рекомендаций P3 в `selected`. Однозначный запрос вроде «Опубликуй рекомендацию F-0003 в MR !123» даёт разрешение на эту публикацию. После проверки preview parent вызывает `execute` с `user_confirmed=true`. При разрешённой публикации новых замечаний executor применяет стандартные правила отбора `publish`. [Правила для parent](../../../.agents/skills/uer-review/references/interactive-workflow.md#publish-a-selected-p3-recommendation)
