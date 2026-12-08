# UER GitLab MR Review Context v1

Контракт: [`contracts/gitlab-review-context-v1.schema.json`](../contracts/gitlab-review-context-v1.schema.json). Это вход read-side интеграции для будущего Incremental Re-Review. Он не является Review State, Project Adapter или разрешением на публикацию.

## Разделение ревизий

- `diff_version.id`, `base_sha`, `target_sha`, `head_sha` описывают **одну сохранённую GitLab diff version**. `target_sha` соответствует GitLab `start_commit_sha`; `base_sha` — `base_commit_sha`.
- `current.mr_head_sha` и `current.target_head_sha` описывают состояние MR и его текущей целевой ветки во время чтения. Эти SHA могут отличаться от SHA выбранной версии, особенно у исторического или merged MR.
- `versions[]` сохраняет историю push/diff versions. `commits[]` — текущий список commits MR; он не выдаётся за commits исторической версии. Для восстановления истории после rebase или force-push сопоставлять эти списки недостаточно: нужны отдельная проверка Git-объектов и новый Review State в следующих этапах.
- `retrieval` фиксирует источник и интервал чтения. Несколько GitLab API запросов не образуют атомарную транзакцию. Перед решением по текущему MR и перед будущей публикацией HEAD обеих веток нужно прочитать повторно.

## Полнота и ошибки

`diff.complete=false` при `overflow`, `collapsed`, `too_large`, неготовой версии, неизвестных флагах или несовпадении `real_size` с количеством файлов. `reasons[]` поясняет причину. Если обязательный API-запрос завершился ошибкой, отсутствует версия или полный SHA, MCP возвращает `isError=true` без частичного Review Context. По контракту нельзя превращать такой результат в `Pass` или подтверждённое полное покрытие.

`get_mr_review_context` использует пагинацию GitLab для versions, commits и discussions. Discussion содержит стабильный `id`, каждая note сохраняет `id`, автора, время и `resolved`. Ответ ограничен 200 000 символов. MCP передаёт `MR_CONTEXT_TOO_LARGE` как `isError` с фиксированным текстом о превышении лимита. Для такого ответа gateway читает пять секций через `get_mr_review_context_page`. Для продолжения операции нужны все секции одной diff version с совпадающими source и target SHA, непрерывными UTF-16 offsets и согласованной сводкой. Последняя diff version должна совпадать с наблюдаемым source HEAD. Gateway перечитывает контекст по запросу executor и Controlled Publisher перед записью и при проверке её результата. Поля `retrieval` для постраничного чтения отражают интервал чтения в gateway.

## Проверка корпоративного GitLab 28.10.2026

Read-only вызовы через существующий `GitLabClient` в Docker подтвердили GitLab **18.11.12** и доступность `/version`, MR `/versions`, `/versions/:id`, `/commits`, `/discussions`, target branch, `/diffs` и `/changes` для проекта `388` (`smirnov_u/boxib`). Открытого MR с target `iss_master_rev` не было. Для проверки использован merged Agro MR `!6236` с этой целевой веткой: 1 версия, 1 commit, 2 discussions, `diff.complete=true`. Дополнительно MR `!6199`: 4 версии, 11 commits, 17 discussions с 22 notes; `diff.complete=true`. У обоих текущий HEAD target отличался от SHA сохранённой версии diff — контракт сохранил обе величины.

Новый MCP метод проверен live из **временного Docker-контейнера**, собранного из локальных исходников. Развёрнутый корпоративный MCP-сервис этим действием не обновлялся. Read-only проверка не доказывает доступность всех endpoints для всех проектов и ролей. Сценарии force-push, rebase, недоступных объектов, усечённого diff и ошибок доступа проверяются синтетическими тестами; на живом MR их не воспроизводили.

## Граница Phase 4.2

UER v0.1, `.review/adapter.yaml`, Adapter Schema v1 и исходники Agro не меняются. Review State Store, Incremental Re-Review и Publisher не входят в этот контракт. Перед Phase 4.3 требуется решить, нужен ли постраничный публичный интерфейс для MR, чей Review Context превышает лимит ответа MCP, и проверить развёртывание новой версии MCP отдельно.
