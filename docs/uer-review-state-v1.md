# UER Review State v1 — Phase 4.3

## Назначение и граница

`contracts/review-state-v1.schema.json` задаёт полный снимок одной итерации инженерного ревью. Он не содержит Merge Readiness, решений владельца риска, исходного кода или полного diff. `universal_reviewer` и Core Skill остаются read-only. Снимок для сохранения передаётся отдельному `ReviewStateRepository`; существующий reviewer не импортирует writer. Phase 4.3 не подключает GitLab, не меняет Adapter v1 или resolver и не реализует Incremental Re-Review.

## Компоненты

- `uer_state/model.py`: объект `ReviewState` и ошибка домена.
- `uer_state/validation.py`: JSON Schema Draft 2020-12, семантические ограничения, лимит **128 KiB канонического UTF-8 payload** и блокировка типовых секретов/diff. Правило обнаружения секретов ограничено шаблонами; перед внешней публикацией требуется отдельная проверка содержимого.
- `uer_state/codec.py`: отсортированный компактный JSON, SHA-256 от его байтов, base64url в note с маркером `UER-STATE/v1`. Декодер принимает нормализацию переводов строк и пробелов вокруг payload, сверяет digest, схему и каноническую сериализацию. Digest выявляет повреждение, но не аутентифицирует автора: пользователь с правом редактирования note способен пересчитать его.
- `uer_state/storage.py`: интерфейс `NoteBackend`, fixture `MemoryNoteBackend` и файловый fixture `FileNoteBackend`. Последний создаёт отдельный файл на note с атомарным rename и служит проверке восстановления между независимыми процессами. Это тестовое хранилище, не production DB и не GitLab adapter.
- `uer_state/recovery.py`: восстановление полной цепочки по `parent_snapshot_id` и `iteration`, независимо от порядка/timestamp notes.
- `uer_state/repository.py`: `validate_snapshot`, `save_snapshot`, `load_latest`, `load_by_id`, `list_history`. Запись доступна вызывающему Publisher/State Writer, но не reviewer.

## Инварианты восстановления

Один root имеет `iteration=1`, `parent_snapshot_id=null`. Каждая следующая запись ссылается на непосредственный предыдущий `snapshot_id` и увеличивает `iteration` на 1. `review_id` уникален для итерации; `snapshot_id` идентифицирует конкретный payload. Одинаковые копии одного snapshot схлопываются с перечислением note ID в `duplicate_note_ids`, а одинаковый ID с разным содержимым, развилка, пропуск, лишний root, malformed/unsupported/foreign/public state note или ошибка чтения дают `INCONCLUSIVE` с диагностикой. Обычные notes без маркера игнорируются. `EMPTY` означает отсутствие UER notes. `READY` означает единственную полную цепочку. При передаче актуальных `current_head` и `current_target_head` несовпадение с последней ревизией даёт `INCONCLUSIVE`; историческая цепочка остаётся доступной в `history`, но `latest` не выдаётся как текущий результат.

`save_snapshot` до записи восстанавливает историю, отвергает несовместимый parent/iteration, повторно сохраняемый `review_id` и конфликтующий `snapshot_id`. Идентичный snapshot возвращается без новой note. После записи выполняется read-after-write. При неизвестном исходе записи repository снова читает историю: подтверждённый идентичный snapshot возвращается; иначе `UnknownWriteOutcome` передаётся вызывающему. Автоматического повторного POST нет. Эта схема не даёт атомарной блокировки двух независимых writer: concurrent writes могут создать развилку, которая будет обнаружена как `INCONCLUSIVE`; production Publisher должен сериализовать записи на MR или обеспечить внешний compare-and-swap.

## GitLab integration readiness

Предпочтительный storage adapter — MR Internal Notes. Для него понадобятся **полное постраничное** `GET /projects/:id/merge_requests/:iid/notes` с полями `id`, `body`, `internal`, `updated_at` и признаком завершения списка; `GET .../notes/:note_id` для проверки конкретной записи; отдельный контролируемый `POST .../notes` с явным `internal=true`. [GitLab Notes API](https://docs.gitlab.com/api/notes/) описывает эти операции, лимит body 1 000 000 символов и нормализацию CR/trailing whitespace. Права на создание/чтение internal note нужно проверить на корпоративном GitLab 18.11 и токене Publisher; текущий read-side тест видел лишь `internal=false`. Нынешний `post_review_comment` создаёт публичную note, поэтому непригоден. Нынешний `get_mr_notes` возвращает усечённый для LLM JSON и не доказывает полноту истории; его нельзя подключать к этому repository как storage reader. Поле `internal` должно сохраняться, notes должны читаться до конца, а пропущенная страница/ошибка должны давать `INCONCLUSIVE`.

Отдельный Publisher получает разрешение пользователя и проверяет роль токена, MR identity, текущие SHA обеих веток и полную историю; затем пишет один непубличный snapshot. После POST он получает note по ID, проверяет `internal=true`, digest/payload и повторно восстанавливает полную историю. При timeout/неизвестном исходе сначала сверяет историю по `snapshot_id`; повторный POST допустим только после достоверного подтверждения отсутствия snapshot. Первый live тест следует выполнять на согласованном тестовом MR с несекретным payload, проверить видимость и затем согласованно удалить тестовую note. Запись в реальные MR в Phase 4.3 не выполнялась.

## Ограничения Phase 4.3 и следующий этап

На 28.10.2026 в доступном Codex GitLab MCP только 10 старых методов: обновлённые `get_mr_review_context` и `get_mr_review_context_page` не развёрнуты. Локальный patch Phase 4.2.1 и его тесты не закрывают live размер/полноту контекста. Отсутствует проверенный полный notes reader и Publisher с подтверждёнными правами. Поэтому State Store готов к fixture-восстановлению, но интеграционный тест и production storage не выполнены. Phase 4.4 Incremental Re-Review блокируют также непроверенная полнота discussions, неатомарность GitLab read context и недоступность исторического полного diff для усечённых версий; сам State Store этих проблем не решает.
