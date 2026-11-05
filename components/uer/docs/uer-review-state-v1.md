# UER Review State v1 — local storage

## Назначение и граница

`contracts/review-state-v1.schema.json` задаёт полный снимок одной итерации инженерного ревью. Схема, IDs, связи snapshots, Incremental Planner, publication fingerprints и mapping finding → discussion/note сохраняются. Состояние не содержит исходного кода или полного diff. Независимый reviewer возвращает evidence; сохранением управляет parent через контролируемый workflow.

Review State, publication attempts/results и recovery хранятся вне MR. В комментариях GitLab публикуются только проверенные замечания по коду и содержательные технические ответы. Сохранение State не создаёт notes, скрытых payloads, служебных сообщений или уведомлений GitLab. Прежний `GitLabStateWriter` не является допустимым путём записи; при локальной ошибке fallback в MR запрещён.

## Каталог и область хранения

Production store — stdlib SQLite, файл `state-v1.sqlite3`. Каталог выбирается в следующем порядке:

1. `UER_STATE_DIR`.
2. `$XDG_STATE_HOME/uer-review`.
3. `~/.local/state/uer-review`.

Session/CLI может явно выбрать каталог через `--state-dir`. Это durable пользовательское хранилище вне checkout и временного session directory. Каталог приватный (`0700`), файл БД — `0600`; небезопасное расположение или ошибка доступа блокируют сохранение. Новая зависимость или отдельный сервис не требуются.

Namespace состоит из нормализованного доверенного GitLab origin, project ID и MR IID. Одинаковые project/IID на разных origin не объединяются. Live composition проверяет `get_mr_details` через существующий MCP: project ID, IID и `web_url` должны соответствовать ожидаемому MR; origin не извлекается из comments или reviewer output.

БД доступна процессам этого пользователя на этой машине и переживает перезапуск session. Она не синхронизируется с другими машинами или пользователями. Для переноса истории нужен согласованный backup SQLite, сделанный при остановленных writers либо средствами SQLite backup; сохраните приватные permissions и тот же проверенный origin. Не копируйте открытый файл БД как произвольный файл во время записи. Если нужного backup нет, восстановите и сопоставьте существующие discussions до новой публикации: отсутствие локальных publication records не доказывает, что findings ещё не опубликованы.

## Компоненты

- `uer_state/model.py`, `validation.py`: `ReviewState`, Schema v1, семантические ограничения, максимум **128 KiB канонического UTF-8 payload**, проверки типовых секретов/diff. Pattern checks не заменяют проверку содержимого перед публикацией.
- `uer_state/local.py`: production SQLite backend и `LocalStateWriter`. В БД сохраняются canonical JSON и SHA-256, а не base64 comments. Транзакция сериализует read/check/append в пределах этой БД.
- `uer_state/storage.py`: совместимый `NoteBackend` facade и fixtures `MemoryNoteBackend` / `FileNoteBackend`. Fixtures остаются тестовыми; они не являются production SQLite store. Исторические имена интерфейса не означают запись notes в GitLab.
- `uer_state/codec.py`, `gitlab.py`: legacy note decoding и доверенный read-only reader для импорта прежней истории. Digest проверяет целостность; GitLab provenance и allowlisted author проверяются отдельно.
- `uer_state/recovery.py`: полная цепочка по `parent_snapshot_id` / `iteration`, независимо от порядка записей.
- `uer_state/repository.py`: существующие `validate_snapshot`, `save_snapshot`, `load_latest`, `load_by_id`, `list_history`; локальный backend выполняет сохранение в атомарной транзакции.

`LocalPersistResult` содержит `state`, `storage_path`, `current`. Поля GitLab State `note_id` в нём нет. `current=false` означает исторический snapshot; `current=None` означает неподтверждённую актуальность. Ни один из этих результатов нельзя выдавать за актуальное ревью. Finding discussion/note IDs по-прежнему хранятся как внешние publication links.

## Первый запуск и legacy import

Для обычного ревью MR State также сохраняет `project_policy`: источник `project_directory`, абсолютный Git root, digest и отсортированный список относительных policy paths с SHA-256 или `null` для отсутствующих кандидатов. Это отдельная идентичность правил; `git_snapshot.policy_revision` остаётся target SHA-привязкой. Старые snapshots без `project_policy` сохраняют прежние target-policy semantics. Изменение содержимого или наличия локальных инструкций требует нового resolver snapshot и проверки evidence; зависимые writes по устаревшему manifest блокируются.

Перед первым использованием namespace store читает **полную** прежнюю историю через доверенный GitLab State reader. Он сохраняет проверки author, MR identity, internal/system/imported metadata, неизменности notes, checksum/schema и согласованности полного пагинированного чтения. Legacy plain State notes поддерживаются. Чтение произвольного усечённого списка comments не является импортом.

Валидная цепочка импортируется локально с прежними snapshot/review IDs, iterations, findings, fingerprints и discussion links. Завершение импорта сохраняется транзакционно один раз на namespace, включая подтверждённую пустую историю. Неполное чтение, недоверенный автор, повреждение, конфликт или ошибка хранения блокируют зависимые операции; нельзя начать новую цепочку и обойти recovery. После успешного импорта используется локальная история.

Старые notes не редактируются и не удаляются. Автоматическая очистка не выполняется; отдельное удаление потребовало бы явного разрешения пользователя. Ни импорт, ни последующие State saves не вызывают remote mutations. Read-only профиль MCP достаточен для сохранения локального State при доступных trusted reads; state-note write flag или отдельный state-writer MCP не нужен.

При создании каждого нового backend/session полный набор UER publication/reply markers из notes сверяется с локальной историей, даже если import уже выполнен. Сама цепочка повторно не импортируется. Неизвестные markers блокируют recovery: потерянная БД не превращается в пустое Initial Review, а устаревший backup не скрывает новые опубликованные замечания. Сначала нужно восстановить актуальный backup и согласовать историю с existing discussions, чтобы новый review ID не породил дубли.

## Инварианты и recovery

Один root имеет `iteration=1`, `parent_snapshot_id=null`. Следующая запись ссылается на непосредственный предыдущий `snapshot_id` и увеличивает `iteration` на 1. `review_id` уникален для итерации; `snapshot_id` идентифицирует конкретный payload. Одинаковый snapshot сохраняется идемпотентно. Конфликт ID, ветвление, пропуск, лишний root, неверный checksum или ошибка чтения запрещают использование неопределённой истории.

`EMPTY` означает подтверждённую пустую историю namespace после legacy import. `READY` — единственную полную валидную цепочку. Recovery сохраняет прежний интерфейс diagnostics и `duplicate_note_ids`; после импорта локальные записи идентифицируются snapshot ID, а не GitLab note ID. Для follow-up загружайте историю **без** `current_head` / `current_target_head`: изменившаяся ревизия является входом Incremental Planner. При явной проверке текущих SHA несовпадение делает текущий результат `INCONCLUSIVE`, сохраняя историческую цепочку.

`LocalStateWriter` сохраняет проверки actual GitLab actor/permissions, MR identity, полной истории и source/target SHA до/после сохранения. SQLite сериализует локальную цепочку, но не делает GitLab read/write атомарными и не координирует независимые БД на разных машинах. Publication по-прежнему сохраняет attempt до remote POST, сверяет actual body/actor/position и восстанавливает неизвестный результат по полным discussions перед retry. Ошибка local attempt save запрещает dependent publication.

Parent session предоставляет `{"method":"history"}` → `{status, history, diagnostics, duplicate_note_ids}`; `history` содержит значения State. Закрытие session теряет привязанное разрешение batch, но сохраняет БД. Авторизация публикации, технического ответа, resolution и Approval остаётся в [Interactive Workflow](uer-interactive-workflow.md) / [Autonomous Mode](uer-autonomous-mode.md).

## Исторические материалы

Phase 4.3 использовала memory/file fixtures; Phase 4.6A и Hybrid pilot сохраняли State в MR internal notes. Их результаты относятся к указанной в них дате и не являются инструкцией для новых записей. Исторические notes служат только read-only import source. Наличие локального store само по себе не доказывает live E2E новой версии, полноту CI/browser checks или готовность Approval.
