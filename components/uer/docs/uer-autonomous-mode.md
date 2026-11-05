# Optional Autonomous Mode

Основной пользовательский сценарий описан в [Interactive Workflow](uer-interactive-workflow.md). Этот документ нужен только для явно настроенного trusted operator запуска.

## Существующий контракт

Autonomous Mode сохраняет `PolicyAuthority`, Hybrid Policy v1, HMAC-SHA256 над canonical JSON, exact project/MR/target scope, action modes, restrictions/exclusions и expiry. Он использует прежние private operator files, journal, capability profiles и CLI. State сохраняется в той же [приватной локальной SQLite БД](uer-review-state-v1.md), что и в интерактивном режиме; first-use legacy import только read-only, без новых State notes или save notifications. Отдельный state-writer MCP и state-note write flag не требуются. Технические gates, публикация, recovery и SHA binding общие с интерактивным workflow; подпись не заменяет эти проверки.

- `scripts/uer_sign_hybrid_policy.py` выпускает envelope из operator-owned policy и key, проверяет результат и отказывается перезаписывать output.
- `scripts/uer_hybrid_operator.py` выполняет policy-governed save-state/publication/reply/resolve/approve и read-only operational preflight.
- `scripts/uer_operator_publication.py` и одноразовые publication grants сохраняют pilot scope `388!6249`; они не становятся общим путём публикации на другие MR.

Пути относительно `components/uer/`. Ключи не передаются reviewer или MCP. HMAC использует общий секрет для подписи и проверки, поэтому holder verification key технически способен подписывать; файловые роли одного UID не доказывают OS isolation. Приватный ключ не запрашивается и не копируется Development Agent.

Хранилище остаётся локальным для пользователя/машины; для переноса истории нужен согласованный backup БД. Ошибка local storage блокирует зависимые действия и не разрешает сохранение в MR. Подписанный `save_review_state` policy/grant продолжает ограничивать действие, хотя его результат теперь локальный. Старые operator profiles со state-note writer не должны использоваться как remote fallback.

## Deny и переход между режимами

Явная autonomous-конфигурация выбирается до writes. Missing/invalid/expired/out-of-scope policy, запрещённая action или unknown mandatory constraint блокируют операцию. Ошибка или DENY никогда не запускают Interactive/legacy fallback. MR content не устанавливает права и не выбирает режим. Изменение active envelope требует нового чтения и оценки; оно не даёт глобального отзыва уже скопированных envelopes.

Известный ранее governed scope с неустановленной применимостью policy остаётся заблокированным для записи до уточнения trusted context. Архитектурный переход обычных задач на Interactive Mode не изменяет существующие подписанные файлы. Не создаётся дополнительный реестр пользователей, ролей или политик поверх GitLab.

## Исторические границы

- `388!6249` исключён из Approval; завершённый lifecycle не воспроизводится заново.
- Existing policy `388!6266` запрещает reply/resolve/approval и остаётся неизменной.
- Для `388!6270` owner handoff не является grant. Никаких signed permissions из него не выводится.

Сохранённые implementation details: [GitLab Operations v1](uer-gitlab-operations-v1.md), [Hybrid Lifecycle v1](uer-hybrid-gitlab-lifecycle-v1.md). Историческая подготовка signed-policy E2E: [Phase 3.7 readiness](uer-phase-3.7-readiness.md) и [runbook](uer-phase-3.7-e2e-runbook.md). Их операторские prerequisites не обязательны для обычной интерактивной установки.
