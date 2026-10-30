# UER Phase 4.3.1 — GitLab MCP activation

Дата: 28.10.2026. Исходники: `/Users/deniskravcenko/Projects/Docker/MCP/GitLab`.

## Причина старого набора инструментов

Codex запускает `docker run -i --rm ... gitlab-mr-review-mcp node dist/server.js --stdio` из `mcp_servers.gitlab-reviewer` в пользовательском `config.toml`. До переключения тег `gitlab-mr-review-mcp:latest` указывал на `sha256:91ef01ed28d255eabfbd423151bd5ef195d5ddc58a97c11392636c89c7a7c3bf` от 21.10.2026; его `tools/list` содержал 10 прежних методов. Текущий `src/server.ts` регистрирует 12 методов, но старый локальный `dist/server.js` также содержал только 10. Dockerfile собирает `dist` из `src` во время `docker build`, поэтому исходный код сам по себе не обновлял image. Уже открытые stdio-соединения остаются привязанными к ранее созданным контейнерам.

## Сборка и исправление

Образ собирался из очищенного временного контекста, содержащего только `Dockerfile`, `package.json`, `tsconfig.json` и `src/`: в каталоге MCP отсутствует `.dockerignore`, а рядом лежат локальные секреты. Временный контекст не меняет исходники и исключает передачу секретов в Docker build context.

Воспроизводимая команда из каталога GitLab MCP после применения patch:

```bash
build_context=$(mktemp -d /private/tmp/uer-gitlab-431.XXXXXX)
cp Dockerfile package.json tsconfig.json "$build_context"/
cp -R src "$build_context"/
docker build --label uer.phase=4.3.1 --label uer.fix=selector-cursor \
  -t gitlab-mr-review-mcp:uer-431-fixed-candidate-20261028 "$build_context"
```

Первый candidate `sha256:70e8fcf907002b66470d7a2f78236c40f49bdb276c715c499a7a46b5b99066fd` прошёл 68/68 тестов и live-чтение, но continuation отдельной discussion с `discussionId` возвращал `MR_CURSOR_INVALID`. Причина: при создании `next_cursor` не сохранялись `discussionId` и `filePath`, хотя продолжение сравнивает их с аргументами. После обнаружения тег `latest` был возвращён на старый image; rollback проверен через ID и `tools/list` (10 методов).

Исправление в [patch](../patches/uer-phase-4.3.1-selector-cursor.patch) добавляет только оба селектора в cursor и регрессионный тест с длинной discussion и reply. Patch применён к двум файлам исходного GitLab MCP; копии прежних версий сохранены в `/private/tmp/uer-gitlab-431-before-fix.VF4rLL/`. Временный проверенный build-контекст побайтно совпадал с применёнными исходниками.

Рабочий `gitlab-mr-review-mcp:latest` теперь указывает на исправленный `sha256:39db2bbb4bbe6a9ba8dd0fcf50bc6e66329465681a36fff018c4f6504832d65d` (`uer-431-fixed-candidate-20261028`). Старый образ сохранён как `gitlab-mr-review-mcp:pre-uer-431-20261028`. Конфигурация Codex, токены и другие MCP не менялись.

## Проверки

| Проверка | Результат |
| --- | --- |
| Docker test-stage: полный Vitest | PASS — 69/69 |
| `ai-agents-toolkit` в собственном Docker image | PASS — 85/85 |
| TypeScript typecheck и build | PASS |
| ESLint в каноническом Docker dev-контейнере | PASS |
| Prettier изменённых файлов | FAIL, но обе сохранённые версии файлов также не проходили; существовавшее отклонение не менялось |
| `tools/list` нового stdio-подключения через `latest` | PASS — 12 методов, 10 прежних + `get_mr_review_context`, `get_mr_review_context_page` |
| Старый `get_mr_details` через новый image | PASS |
| Live `get_mr_review_context` и `get_mr_review_context_page` через новый image | PASS |
| Выборочная discussion: continuation до `section_complete` | PASS — 2 страницы, без потери данных |
| Вызов новых методов после переподключения Codex | PASS — сессия объявляет 12 методов; штатно вызваны `get_mr_review_context` и `get_mr_review_context_page` |
| Image ID двух новых stdio-контейнеров Codex | PASS — `sha256:39db2bbb4bbe6a9ba8dd0fcf50bc6e66329465681a36fff018c4f6504832d65d` |
| Пагинация discussions через штатный инструмент Codex | PASS — 6 страниц при `maxChars=4000`, 17 discussions, 22 notes/replies, непрерывные offsets, без превышения лимита |

Live target: Agro Vue 3 MR `388!6199`, diff version `254723`. `base_sha=57539f3bd0c62f2e3b7674e627fa79b41cd1122d`, `start_sha=04ed9f8e50fc25330ce1767b6ab7a11f0281e3e2`, `head_sha=002e19956787cc64bfa4a82050c7b4055490c578`. Текущий HEAD target branch после переподключения Codex — `79e2ad938b98fe69425b532ec4b681e3c851a08f`; до переподключения он был `890a4a31deb1152b94d3cc827065db64726cc7b7`. Оба новых метода согласованно показали новое значение, а сохранённая diff version и SHA MR не изменились. Старый `get_mr_details` независимо подтвердил `diff_refs` и source SHA. Прочитаны 4 versions, 11 commits, 17 discussions, 22 notes/replies (5 threads с replies), 39 diff files. `diff.complete=true`, `source_reasons=[]`, `snapshot_status=consistent`.

В установленном image секция `discussions` собрана из 15 страниц при `maxChars=2000`; проверены непрерывные offsets, `fragment_total_chars`, лимит каждого ответа и равенство полного результата с v1-контекстом. Остальные секции также совпали с v1. Unit fixture проверяет контекст больше 200 000 символов и 250 discussions/750 notes. Все внешние вызовы при live-проверке были read-only; повторный `get_mr_details` показал прежние SHA, `updated_at` и число notes.

## Оставшиеся границы и rollback

`get_mr_review_context_page` повторно читает весь v1-контекст для каждого фрагмента; большие MR могут упереться во время ответа или память. Полнота GitLab API зависит от `X-Next-Page`; отсутствующий заголовок не доказывает отсутствие следующей страницы. Исторический diff при `overflow`, `collapsed` или `too_large` остаётся явно неполным. Dockerfile использует `npm install` без lockfile внутри image; production build сообщил об одной high и одной moderate npm vulnerability. Эти зависимости в этой фазе не менялись.

Для rollback: `docker image tag gitlab-mr-review-mcp:pre-uer-431-20261028 gitlab-mr-review-mcp:latest`, затем пересоздать только подключение GitLab MCP и проверить 10 методов. Резервный тег и его `tools/list` проверены; текущий фиксированный image не удалять до завершения Codex-проверки.

Phase 4.3.1 закрыта по критериям activation. Phase 4.4 в этой задаче не начиналась. Перед автоматическим Incremental Re-Review на больших MR требуется отдельно решить границы API-level полноты и повторного чтения всего контекста на каждой MCP-странице.
