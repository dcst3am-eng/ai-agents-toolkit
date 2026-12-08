# Native engineering workflow

Root Codex остаётся Orchestrator. Компонент содержит проверки и эксплуатационную
документацию; собственного runtime, scheduler или execution adapter нет.
Каноническая инструкция — [Skill](../../.agents/skills/engineering-workflow/SKILL.md).

| Native роль | Назначение | Исходник |
| --- | --- | --- |
| `task_analyst` | Read-only исследование и Task Brief, вопросы возвращаются root | [profile](../../.codex/agents/task-analyst.toml) |
| `solution_architect` | Минимальный план по принятому brief, контракты и риски | [profile](../../.codex/agents/solution-architect.toml) |
| `development_agent` | Изменения в назначенной области, тесты и implementation handoff | [profile](../../.codex/agents/development-agent.toml) |
| `test_engineer` | Независимая проверка снимка, правки назначенных тестов, Test Report | [profile](../../.codex/agents/test-engineer.toml) |
| `universal_reviewer` | Существующий UER, без новой методологии или review engine | [UER](../uer/README.md) |

## Активация

Из корня checkout можно проверить установку без изменения настоящего home:

```bash
toolkit_test_home=$(mktemp -d)
bash scripts/install-local.sh --target-home "$toolkit_test_home" --all
```

Это проверяет installer; временный home сам по себе не содержит авторизации Codex.
Для глобального использования оператор явно выполняет:

```bash
bash scripts/install-local.sh --target-home "$HOME" \
  --component engineering-workflow --component uer
```

Git/Redmine Skills подключаются прежними компонентами либо через `--all`.
Новый компонент не устанавливает их или UER неявно. Старый вызов без component
сохраняет прежний набор из трёх. Installer создаёт absolute Skill links и четыре
обычных TOML с индивидуальными baseline receipts; конфликты останавливают весь
выбранный набор до записи. `AGENTS.md`, config и MCP он не редактирует.
Настоящий home в рамках разработки этого компонента не устанавливался.

Откройте свежий сеанс Codex и явно вызовите `$engineering-workflow`, например:
«Исправь подтверждённый баг пагинации; критерии и воспроизводящий тест — …».
Root должен увидеть четыре custom roles; при отсутствии конкретной роли нельзя
утверждать, что она запускалась. Проверьте версию клиента и его native discovery.
Профили используют минимальные поля `name`, `description`, `developer_instructions`,
без model/effort overrides. [Официальный native механизм](https://learn.chatgpt.com/docs/agent-configuration/subagents)
описывает discovery из `.codex/agents` проекта и `~/.codex/agents` пользователя.

Первый пилот: небольшой подтверждённый Laravel/Vue-баг с существующим тестом и
понятным ожидаемым поведением. Назначить Developer конкретные файлы, Test Engineer —
независимую проверку итогового снимка; UER использовать по риску. Не начинать с
платёжной миграции или автоматического изменения MR/Redmine.

## Журнал решений по задаче Redmine

Root ведёт журнал с первого существенного уточнения, в том числе при работе без
субагентов. Из другого чата его можно открыть командой `Открой журнал решений
по задаче #12345`. При подготовке комментария о выполненной работе или передаче
на тест root сверяет записи с итоговыми изменениями и включает сценарии для QA.
Файл удаляется после проверки опубликованного комментария и, при передаче,
запрошенных полей задачи. Черновик и частичная запись оставляют журнал на месте.

Путь по умолчанию — `${XDG_STATE_HOME:-$HOME/.local/state}/ai-agents-toolkit/redmine/default/12345.md`.
Если этот каталог недоступен на запись из рабочих чатов, задайте общий приватный
каталог вне Git через `ENGINEERING_WORKFLOW_STATE_DIR` (абсолютный путь). Всем
чатам на этой машине нужен доступ к одному каталогу. При нескольких подключениях
Redmine используйте свой стабильный `ENGINEERING_WORKFLOW_REDMINE_INSTANCE` для
каждого. [Правила работы с журналом](../../.agents/skills/engineering-workflow/SKILL.md#redmine-task-decision-log)

## Проверки и пределы

```bash
docker build -t ai-agents-toolkit-checks .
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py engineering-workflow
```

Configuration suite проверяет TOML, уникальность имён, Skill metadata и наличие
evaluation fixtures. Installer suite проверяет реальные filesystem effects в
temporary homes. Это не доказывает выбор ролей моделью.
[Сценарии](evals/scenarios.json) содержат входные данные и рубрики для
независимой semantic evaluation; runner не подменяет модель Python-маршрутизатором.
Evaluator должен получать входы без ожидаемых ответов. Фактические результаты —
в [validation report](docs/validation.md).

UER подключается напрямую: его Skill владеет snapshots, Evidence Validation,
Review State, incremental review и publication. Общая разработка не разрешает
внешние записи. Явный MR-review сохраняет действующую UER-авторизацию обычного
запроса и read-only override. Reply, Resolve, Approve и Merge не смешиваются.

Роли — поведенческие контракты, инструменты/MCP/sandbox могут наследоваться от root.
Здесь нет технической read-only изоляции по ролям, forced routing, гарантии выбора
Skill моделью или автоматического enforcement correction counter. Root соблюдает
эти правила в native-сеансе. Неизвестные результаты и недостаточные доказательства
остаются INCONCLUSIVE; проверки не заменяют авторизацию commit/push/deployment.
