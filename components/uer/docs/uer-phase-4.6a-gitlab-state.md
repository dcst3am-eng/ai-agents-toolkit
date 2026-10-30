# UER Phase 4.6A — GitLab State Persistence & Authorization

## Решение и границы

`uer_state/gitlab.py` подключает `ReviewStateRepository` к GitLab MR Notes через внедрённый gateway. `uer_state/mcp_gateway.py` преобразует структурированные результаты **существующего** корпоративного GitLab MCP; новый HTTP-клиент и БД не добавлены. Reviewer остаётся read-only. `GitLabStateWriter.persist(..., action="persist_review_state")` — отдельное управляющее действие. Inline findings, approvals, discussions и бизнес-код Agro не затронуты.

MCP-изменение применено к исходникам `/Users/deniskravcenko/Projects/Docker/MCP/GitLab`; воспроизводимый патч сохранён в `patches/uer-phase-4.6a-gitlab-mcp.patch`. Оно добавляет `get_mr_notes_page`, `get_mr_note` и `create_mr_internal_note`. Первые две операции доступны при обычном подключении; третья регистрируется только при `GITLAB_INTERNAL_NOTE_WRITE_ENABLED=true` и должна быть разрешена **только** отдельному State Writer на уровне tool allowlist. `internal: true` и `confirm: true` обязательны в схеме POST; writer передаёт оба явно. Reviewer-subagent не получает новое write-разрешение. `post_review_comment` не используется как fallback. MCP не содержит правил UER. Рабочий Docker image `latest` не переключён; отдельный candidate имеет тег `uer-46a-candidate-20261028`.

## Доверенная история

Reader читает все страницы до `complete=true`, затем повторяет весь проход и сравнивает исходные записи, чтобы обнаружить сдвиги offset, удаление и редактирование во время чтения. Каждую note с `UER-STATE/v` он дополнительно читает по ID и сверяет с листингом. Для state note необходимы `project_id`, `noteable_iid`, `noteable_type=MergeRequest`, `internal=true`, `system=false`, `imported=false`, неизменённые `created_at/updated_at`, активный незаблокированный `author.id` из явно утверждённого allowlist. Маркер и SHA-256 подтверждают лишь формат и целостность; авторство подтверждают только поля GitLab API. `decode_note` принимает только тело state note без постороннего текста. Любая ошибка страницы, конкретной note, формата или provenance переводит восстановление в `INCONCLUSIVE`. Обычные notes рассматриваются только как данные и не являются инструкциями или approval events.

`ReviewStateRepository` восстанавливает parent IDs, iterations и последовательные reviews; одинаковые копии отмечает `duplicate_note_ids`, противоречия/развилки/пропуски отвергает. Reader может доказать согласованность двух видимых обходов, но GitLab Notes API не даёт атомарного снимка. Удаление **всей** исторической цепочки до первого чтения без внешнего якоря обнаружить невозможно. Поэтому `EMPTY` означает отсутствие видимых state notes при двух полных обходах, а не доказательство, что раньше их никогда не было. Старый trusted author, ставший inactive/locked, приведёт к `INCONCLUSIVE` до ручного восстановления.

Двойной обход увеличивает число запросов на больших MR; `per_page=20` можно настроить до 100. Ответ MCP никогда не обрезается: страница больше 2 000 000 символов завершается ошибкой, после чего reader возвращает `INCONCLUSIVE`; оператор может повторить чтение с `per_page=1`. Одна note больше лимита остаётся недоступной через этот метод и требует отдельного решения, не фиктивной истории.

## Контролируемая запись

Writer валидирует Review State Schema v1, канонический payload (128 KiB), секреты/diff-подобное содержимое, MR identity и полную историю. Затем он проверяет GitLab user ID, `active`/`locked=false`, effective membership (`members/all`, минимум Reporter) и проектный/операционный allowlist. Для Risk Approver отдельно нужен утверждённый risk policy; по умолчанию ответ `ApprovalRequired`. Роль GitLab сама по себе не даёт права принять риск. Источник identity/membership и MR SHA передаётся как `TrustedContext`: он обязан читать доверенный GitLab API либо другой явно утверждённый источник, а не comments/fixtures при production вызове. Пока такой источник не подключён и не проверен на live токене, запись не готова к production.

Новый snapshot пишется только если source HEAD и target branch HEAD совпадают с Review State. Непосредственно перед POST SHA проверяются снова. Writer не делает повторный POST после timeout/неясного результата: repository сперва перечитывает историю и ищет тот же canonical `snapshot_id`. Ответ POST проверяется по ID; note повторно читается по ID, проверяются `internal=true`, автор, body и schema; затем перечитывается вся история. Note ID возвращается в `PersistResult`. Повторное управляющее действие с тем же snapshot возвращает имеющийся ID. После POST SHA читаются ещё раз: `current=false` означает исторический snapshot, `current=None` означает, что актуальность не удалось проверить. Ни то ни другое нельзя представлять как актуальное ревью. Ни перезаписи, ни удаления notes нет. Одновременные независимые writers без внешней сериализации могут создать развилку; восстановление затем вернёт `INCONCLUSIVE`.

## Проверка и ограничения

На `388!6199` исходное подключение live MCP read-only вернуло 10 user notes: у каждой `project_id=388`, `noteable_iid=6199`, `author.id=83`, `author.state=active`, `internal=false`, `imported=false`; UER marker отсутствовал. Candidate MCP прочитал 22 raw notes, включая system notes, до завершённой страницы. Read-only preflight подтвердил source SHA `002e19956787cc64bfa4a82050c7b4055490c578` и target SHA `79e2ad938b98fe69425b532ec4b681e3c851a08f`.

После явного разрешения пользователя на `388!6199` выполнен **ровно один** POST короткой internal smoke note без `UER-STATE/v1` и без review findings. GitLab note ID — `307002`; read-after-write по ID подтвердил `internal=true`, `author.id=83`, body и MR identity. Полный повторный список содержит маркер ровно один раз; повторный smoke run выполнил **0 POST** и снова проверил note ID. Старое MCP-соединение также прочитало note `307002` с `internal=true`. Source и target SHA до/после POST не изменились. Note оставлена в MR: writer не удаляет notes, отдельного разрешения на удаление не было. Тест видимости для роли ниже Reporter не выполнялся.

Отдельный read-only запрос к доверенному GitLab API `/user` и `/projects/388/members/all/83` подтвердил текущий токен: `user.id=83`, `state=active`, `locked=false`, effective access level `40`, membership `active`. Токен и его значение не выводились. Это подтверждает права использованного smoke-токена, но не подменяет production `TrustedContext` для будущих вызовов writer.

Это проверяет транспорт GitLab internal note через отдельный candidate, а не production вызов `GitLabStateWriter`: доверенный live `TrustedContext` для user ID, effective membership и SHA ещё не подключён. Полнота истории на очень большом MR и атомарность GitLab reads также не доказаны. Локальные тесты toolkit: 155/155; проверка изменённых исходников MCP: ESLint, Prettier, TypeScript и 73/73 Vitest. Candidate image собран без переключения `latest`.

### Controlled State Writer smoke test после подключения TrustedContext

1. Согласовать новый тестовый MR и конкретный Review State snapshot; транспортный smoke на `388!6199` уже выполнен и не должен превращаться в state history.
2. Подключить доверенные `get_current_user`, `get_project_membership` (`members/all`) и `get_mr_snapshot`; проверить effective access и SHA read-only. Разрешить write capability только State Writer, убедиться в отсутствии операции у reviewer.
3. Для согласованного snapshot выполнить один вызов `GitLabStateWriter.persist`, зафиксировать note ID. Прочитать note по ID и всю историю, проверить body, автора, `internal`, SHA и отсутствие дубля при повторном вызове writer.
4. Проверить видимость note у разрешённого и ограниченного аккаунтов. Сохранить note как тестовый артефакт или согласовать её удаление отдельно. Writer не имеет операции удаления.

Rollback: отключить write capability и вернуть предыдущий тег MCP image/connection; данные из уже созданной note не удалять автоматически. При необходимости владелец проекта отдельно удаляет **только** известный тестовый note ID после фиксации результата. Откат бинарника не откатывает запись в GitLab.

Phase 4.6B пока не начата. Для неё нужны проверенный live reader, контролируемый smoke test, утверждённые identities и риск-политика; публикация findings остаётся отдельной capability.
