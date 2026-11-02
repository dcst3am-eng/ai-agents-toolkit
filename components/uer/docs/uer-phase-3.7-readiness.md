# UER Phase 3.7 — Security remediation, CE compatibility and E2E readiness

> Architecture v2: основной сценарий — [Interactive Workflow](uer-interactive-workflow.md). Этот документ сохраняет предыдущий Signed Policy / operator workflow и исторические evidence для [Optional Autonomous Mode](uer-autonomous-mode.md); его криптографические prerequisites не обязательны в интерактивном режиме. Действующие signed contracts и запреты сохраняются.

Дата: 02.11.2026. **Общий Phase 3: BLOCKED**, пока разрешённый live write E2E не выполнен и не подтверждён. Новые remote writes и переключение active MCP этим отчётом не разрешаются.

## Инцидент и устранение причины

Предыдущий helper создал GitLabClient без Self-Managed base URL. Клиент выбрал fallback `gitlab.com` и отправил туда credential header. Владелец подтвердил отзыв старого токена и установку нового. Во время первого hardened read-only smoke получен 401: владелец уточнил, что в приоритетном `.secrets/gitlab_token` ещё лежал старый токен, и заменил его. Старый токен не отправлялся внешним серверам для проверки инвалидирования; подтверждение отзыва принадлежит владельцу.

Source-to-sink аудит охватил `request`, `fetchAll`, `fetchPage`, pagination absolute URLs, прямые callers, Compose, raw-diff fallback и logs. Добавлен общий `GitLabDestination`:

- API base и independent allowed origin обязательны; fallback отсутствует и в конструкторе, и в Compose.
- Canonical scheme/host/effective port, userinfo, query/fragment, controls/backslashes и API prefix проверяются до загрузки credentials и перед каждой страницей.
- `redirect=error` задаётся после caller options, поэтому caller не может разрешить пересылку credential через Location.
- HTTPS по умолчанию. Для существующего корпоративного HTTP нужен явный opt-in. Пользователь отдельно разрешил только read-only smoke по `http://gitlab.lwo.by`; HTTP по-прежнему не шифрует credential.
- Arbitrary response body/statusText, request URL и network Error.message исключены из диагностических ошибок/logs. Удалён также успешный raw non-diff body sample из `get_mr_diff`.

Код исправлен и synthetic regression proof пройден. Active MCP пока не переключён: нельзя объявлять, что старые процессы приобрели эту защиту. Новые проверки выполняются только через отдельный hardened candidate. Приоритет secret-файла над `.env` сохранён и документирован; credentials не угадываются и не перебираются.

## CE capabilities и authorization

[Capability Matrix](uer-phase-3.7-capability-matrix.md) привязана к официальной CE revision `592c6ce238b6ade2469aaf1bb7e6adb9921aba95`, версии `18.11.12`. Independent audit подтвердил: API entity и CE ApprovalService используют один predicate effective eligibility. CE-specific provider основан на свежем API `/version` и actual actor `user_can_approve`; отсутствующие EE author/committer/reauth/rules обозначаются `not_applicable_ce`, а не вымышленными settings.

Неизвестные edition/revision и неполные ответы остаются fail-closed. EE provider требует реальные settings/rules. 401, 403, 404 и неизвестная недоступность классифицируются отдельно. Чужой approval и глобальный `approved` не заменяют actual actor в `approved_by`. Signature, project/MR scope, expiry, selected State/HEAD, evidence, Quality Gates и discussion bindings остаются обязательными.

Signed policy и её key не изменялись; новый grant не создавался и не подписывался. Дополнительная неподписанная administrator allowlist не вводилась. Existing !6266 exclusion сохраняется.

## Проверки и независимый audit

- Toolkit: **286/286 PASS** в штатном Docker image: toolkit 16, UER 232, git-change-management 19, redmine-task-management 19. Installer использует temporary homes; host dependencies не устанавливались.
- MCP final tree: **159/159 PASS**, typecheck, ESLint, Prettier PASS в Docker с `--network none`, без real credentials.
- Security boundary: **33/33 synthetic tests** — wrong/missing hosts, scheme/port, parser encodings, all three methods, caller redirect override, real local redirect без перехода к другому origin, reflected errors и successful raw-body echo.
- Первый отдельный MCP operations/CE commit дополнительно проверен из exact index snapshot: **126/126 PASS**, typecheck PASS. Финальный security commit проверен общим 159-test suite.
- Independent read-only audit Toolkit/MCP не использовал credentials или live GitLab. Найден один P2: debug log raw-success body. Автор воспроизвёл его RED→GREEN и удалил содержимое из log. Других подтверждённых P1/P2 audit не выявил. Повторный независимый review после исправления не запускался; итоговые проверки выполнены автором.
- Reviewer целевые проверки: MCP 158/158 до P2 regression, Toolkit operations/audit/CLI/policy 37/37. Его ограниченный full-UER запуск имел два environment failures из-за неполных mounts и network-disabled runtime preparation; авторский штатный aggregate run 286/286 прошёл.
- Secret checks не выводят значения. В staged/working diff не обнаружен фактический credential; 14 PAT-shaped совпадений — существующие `glpat-xxxx…` placeholders в документации. Реальные `.env`, `.secrets`, keys и private configs не включаются в commits.
- Подготовленный E2E fixture: initial snapshot ожидаемо RED по двум контрактам, fix snapshot PASS 2/2. Это специальный тестовый объект вне обычного Toolkit suite, не runtime Agro и не завершённый GitLab E2E.

## Зафиксированные source commits и рабочие деревья

| Компонент | Commit | Назначение |
| --- | --- | --- |
| Toolkit | `1bc6b91` | Controlled operations, selected snapshot binding, audit/recovery, SHA/readback/idempotency |
| MCP | `2404130` | Controlled tools/profiles и source-backed CE provider |
| MCP | `fa4d4f7958ce3559609c97924d2733c14fc7e612` | Origin boundary, redirects, sanitization, regression tests и migration docs |
| Test MR fixture | `4f93f3864f45379c0112dd7b42cee97a10abb9d9` | Только два изолированных fixture-файла; source branch `codex/uer-operations-e2e-3-7` |

Локальные commits явно разрешены пользователем, технические `codex` branches без Redmine согласованы отдельно. Push не выполнялся. Подготовка/runbook/artifacts фиксируются отдельным Toolkit commit после включения итоговых smoke evidence.

MCP worktree: `/private/tmp/uer-phase3-mcp-worktree`, base `c25f3bf68d4089b788f5f00e1f5ed0da2a6cdd47`. Основной checkout по прежнему пути остаётся на своей `main`; агент его не переключал и не изменял. Переносимый `components/uer/patches/uer-phase-3-gitlab-operations.patch` обновлён до полного диапазона `c25f3bf..fa4d4f7` и проверен на восстановленном exact base. Не применять этот диапазон к другому началу истории без отдельной проверки.

Test worktree: `/private/tmp/uer-phase37-e2e-worktree`, parent `42041b8c5543ff72bf61919fe5618d698947089a`. Исходный Agro checkout и его unrelated untracked files сохранены.

## MCP deployment readiness

Проверенный source commit: `fa4d4f7958ce3559609c97924d2733c14fc7e612`.

Immutable candidate image: `sha256:97c37ae111a09723800c5fbf7f1778e778c92013c9ca13e7c40df05384d4c2a4`.

53 файла clean build context извлечены из exact commit и побайтно сверены с протестированным worktree. Только Dockerfile, package pins, tsconfig, check config и `src` попадали в context. Credentials, `.env`, `.secrets`, private operator artifacts и host `node_modules` не копировались. OCI label `org.opencontainers.image.revision` совпадает с commit.

Offline stdio/protocol `2025-03-26` smoke без сети и без credentials:

| Profile | Tools/list | Результат |
| --- | --- | --- |
| reviewer | 15, write tools отсутствуют | PASS |
| state_writer | 16, только internal-note write | PASS |
| review_publisher | 16, только inline discussion write | PASS |
| discussion_writer | 17, reply + resolve | PASS |
| mr_approver | 16, только revision-checked approve | PASS |

Legacy `approve_mr` отсутствует во всех этих профилях. Smoke проверяет совместимость parent MCP client/protocol и capability exposure, не реальное исполнение writers и не весь Codex UI. Global configuration и рабочие Docker tags не переключались.

### Reviewable переключение после отдельного разрешения

1. Зафиксировать текущий relevant Codex server entry и прежний image digest; не перезаписывать весь config и другие MCP.
2. В существующем `gitlab-uer-candidate` заменить только image на exact candidate digest и добавить `GITLAB_ALLOWED_ORIGIN`, explicit API base, transport opt-in только в согласованной области. Сохранить read-only secret mount; не передавать PAT через argv и не расширять tool allowlist.
3. Default connection — `MCP_CAPABILITY_PROFILE=reviewer`, write-enable flags отсутствуют. Private writer profiles готовятся отдельно только на signed exact test scope. Старые legacy routes не используются как fallback.
4. Пересоздать только согласованное соединение, проверить tools/list и разрешённые GET, затем сравнить actual actor/project/version/SHA с предъявленным объектом. На mismatch или unknown — остановиться.
5. Безопасный rollback: остановить новый connection и все write profiles, сохранить receipts. Прежний image/config сохранён, но возвращение к известному уязвимому client с новым токеном не является безопасным автоматическим rollback. Восстановление старого authenticated workflow требует отдельного решения владельца; writes до новой верификации запрещены.

Switch readiness определяется отдельно от E2E authorization. Ни этот план, ни успешный read-only smoke не разрешают production writes.

## Отдельный тестовый MR и необходимые разрешения

Concrete creation proposal: [mr-proposal.json](../evals/phase37-e2e/mr-proposal.json). Source branch/HEAD подготовлены локально, diff — только `resources/agro/app/.review/e2e/phase37/{label.py,test_label.py}`. Target — `iss_master_rev`, project `388`. Draft title содержит NO MERGE. MR пока не создавался, IID не назначен.

Перед remote writes необходимо предъявить и отдельно подтвердить:

1. Push ровно source commit `4f93f3864f45379c0112dd7b42cee97a10abb9d9` в новый branch без overwrite и создание одного Draft MR указанного проекта/target. Получить свежие actor/target/project facts; любой branch collision — STOP.
2. После назначения IID — signed grant владельца policy на exact project/MR/target, срок и отдельные state/publication/reply/resolve/approve actions. Никакого wildcard, самоподписи или изменения !6266 policy.
3. Явные Draft/pipeline conditions: default pipeline gate не ослабляется. Для этого изолированного test fixture owner должен либо обеспечить допустимый pipeline, либо отдельно подписать соответствующий bounded gate policy.
4. После актуального independent review/fix/FIXED_VERIFIED — показать exact snapshot/HEAD/discussion/actor/policy identity, dry-run и private writer capabilities, затем получить требуемое подтверждение контрольного запуска. До этого source fixture не считается технически исправленным, approval не разрешён.

Полная последовательность, safe refusals, reconciliation и idempotency: [Controlled E2E Runbook](uer-phase-3.7-e2e-runbook.md).

## Итоговый live read-only smoke и dry-run

После исправления secret-файла hardened candidate успешно выполнил разрешённые GET по corporate origin. Новые credentials не использовались до подтверждения отзыва старых и готовности исправленного client. Никаких external credential probes, повторов неизменённого 401, production switch или remote writes не выполнялось.

Подтверждено свежими API reads:

- Instance: `18.11.12`, revision `592c6ce238b`, `enterprise=false`.
- Actual actor `83`, active membership level `40`, project `388`, `smirnov_u/boxib`, merge requests enabled.
- Provider `gitlab-ce-18.11.12`, `constraints_verified=true`, effective `user_can_approve=true`, `approved_by=[]`. Это upstream eligibility, не grant на операцию.
- !6266: same HEAD `ffe41c7ab44337f34272f601a5bc6ccd4ae771b9`, 5 recovered snapshots, актуальный FIXED_VERIFIED record.
- Actual `approve --preflight`: `DENIED_BY_POLICY / MR approval is explicitly excluded`; `resolve --preflight`: `DENIED_BY_POLICY / disabled`. Signed envelope byte hash до/после одинаковый.
- 10 notes до/после совпадают, исходная discussion открыта. Writer profiles при preflight не запускались. Remote writes = 0.
- Target `iss_master_rev` = `42041b8c5543ff72bf61919fe5618d698947089a`.
- Предлагаемый source branch `codex/uer-operations-e2e-3-7` отсутствует. Вывод основан на корректном branch API при успешно прочитанных project и target, не на произвольном 404.
- Project Merge gates pipeline/discussions = false; отсутствие pipeline не превращено в разрешение собственного policy gate.

Creation preflight для нового MR подтверждает локальные source content/HEAD, свежие project/target/actor и отсутствие branch collision. GitLab create-MR dry-run endpoint не вызывался и успешный POST не имитировался. Operations dry-run нового MR пока **BLOCKED**: IID и signed grant ещё отсутствуют. Ожидаемый DENY на !6266 не подменяет этот отсутствующий положительный E2E.

Локальные verification artifacts: `/private/tmp/uer-phase37/{build-manifest.json,offline-smoke.json,read-smoke.json,mcp-final.log,toolkit-final.log,credential-final.log}`. Они не содержат секретов и не заменяют source commits. Private env/config/journal остаются вне Git. Actual old/new credential values не включены в вывод или отчёт.

| Направление | Статус |
| --- | --- |
| Отзыв старого token | OWNER-CONFIRMED |
| Source credential-boundary fix + regressions | PASS |
| Точная CE compatibility и fresh read verification | PASS |
| Toolkit/MCP tests, lint/typecheck/format | PASS |
| Independent audit findings | P2 исправлен RED→GREEN; других подтверждённых P1/P2 нет |
| Exact-commit build, protocol/tools и read-only smoke | PASS |
| !6266 policy denial и unchanged notes | PASS |
| Local isolated test branch/commit + fix patch | PASS |
| Active MCP switch | NOT PERFORMED — требует отдельного подтверждения |
| Новый remote MR | NOT CREATED — требует разрешения push/create |
| Resolve/Approve новой реализации live | NOT TESTED |
| Полный Phase 3 write E2E | BLOCKED |

Оставшиеся blockers: отдельное подтверждение source branch push/create Draft MR и transport scope для writes; exact signed grant от владельца после назначения IID; разрешённые Draft/pipeline conditions; актуальные independent review/fix/State; предъявленный successful operational dry-run и подтверждение контрольного запуска. Merge запрещён.
