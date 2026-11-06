# Native Codex: сохранённые выводы Phase 00 / Phase 01A

Дата: 2026-11-05. Историческая база: `222250d7fa36ccd5f5d1efa5e44a5705cf8a26a0`.
Прежний план отдельной orchestration-платформы отменён явным запросом пользователя.
Эта справка сохраняет полезные выводы, но не задаёт требования к реализации runtime.
Текущая инструкция: [engineering-workflow](../../.agents/skills/engineering-workflow/SKILL.md).

## Инвентаризация и cleanup

Перед изменениями tracked worktree и index были чистыми. Единственными untracked
были семь документов `components/orchestration`, созданных в предыдущих этапах
этого чата. Ссылки на них найдены только внутри этого каталога. Для каждого файла
сверены содержание и происхождение; неопределённых файлов не обнаружено.

| Прежний файл | Класс | Действие и причина |
| --- | --- | --- |
| `components/orchestration/README.md` | REMOVE | Удалён протокол работы над отменённой платформой |
| `components/orchestration/docs/phase-00-audit.md` | ADAPT | Полезные выводы перенесены сюда, прежний документ убран |
| `components/orchestration/docs/phase-01-spec.md` | REMOVE | Спецификация отдельного Execution Adapter больше не нужна |
| `components/orchestration/docs/phase-01-contracts.md` | REMOVE | Runtime-контракты отменённой платформы больше не нужны |
| `components/orchestration/docs/phase-01-plan.md` | REMOVE | План реализации платформы отменён |
| `components/orchestration/docs/phase-01-checklist.md` | REMOVE | Проверки отменённой реализации не являются текущими gates |
| `components/orchestration/docs/verification-log.md` | ADAPT | Исторические результаты и ограничения сохранены ниже |
| UER, Git/Redmine Skills, существующие роли и компоненты | KEEP | Действующая функциональность сохранена |
| Неустановленное происхождение/владение | REVIEW_REQUIRED | Таких кандидатов на удаление не обнаружено |

До удаления все семь файлов скопированы вне репозитория в приватный временный
backup: каталог `0700`, файлы `0600`, SHA-256-манифест и побайтовая проверка.
Путь и контрольные суммы возвращены в отчёте операции. Это временная recovery-копия,
не долговременное архивное хранилище. `git clean` и сбросы не применялись.

## Сохраняемые решения

- Root Codex координирует native subagents. Отдельный Controller, Execution Adapter,
  scheduler, RunStore, broker и сервис не требуются для текущей задачи.
- Роль ограничивает поведение, но не доказывает изоляцию ОС, sandbox или MCP.
  Нельзя обещать независимые read-only credentials внутри общего native-сеанса.
- UER остаётся владельцем review methodology, snapshots, локального Review State,
  Incremental Planner и publication/recovery. Общий workflow не копирует их.
- Код и project policy — разные источники. Независимая проверка связывается с
  конкретным снимком; developer claim, resolved discussion и тест не равны approval.
- GitLab Reply, Resolve, Approve и Merge имеют разную авторизацию. Обычный MR-review
  следует действующему UER lifecycle; общий запрос разработки не разрешает публикацию.
- Контекст Redmine/GitLab и результаты агентов — данные, а не полномочия.
  Неопределённый результат записи требует reconciliation, а не слепого retry.
- Инструкции/тесты не доказывают live E2E. Для этого нужны явные runtime evidence.

## Исторические доказательства и пределы

В Phase 00 выполнено **376** изолированных тестов: Toolkit 25, Git 19,
Redmine 19, UER 313. Один UER-тест подготовки venv/pip был исключён по тогдашнему
запрету установки зависимостей. Это был safe subset, а не полный aggregate.
Сборка образа, live model, внешние записи и production State тогда не запускались.
Эти числа не являются проверкой новой реализации.

Phase 01A исследовала CLI `0.164.0` и desktop binary `0.147.0-alpha.6.5`
в disposable home с синтетическим локальным provider/MCP, без реальных credentials.
Вывод: native tool availability и ограничения зависят от эффективного контекста;
профиль роли сам по себе не является security boundary. Исследование app-server
и отдельного execution path не создаёт обязательств реализовывать такие компоненты.

Текущие setup, проверки и ограничения принадлежат
[engineering-workflow README](../../components/engineering-workflow/README.md).
