# ai-agents-toolkit

Монорепозиторий переиспользуемых навыков и ролей для агентов. Инструкции находятся в каталогах навыков, технические ресурсы каждого навыка — в его компоненте.

## Каталог

| Компонент | Назначение | Исходники |
| --- | --- | --- |
| `uer` | Ревью кода, Evidence Validation и контролируемый GitLab lifecycle | [Навык](.agents/skills/uer-review/SKILL.md), [руководство компонента](components/uer/README.md) |
| `git-change-management` | Выборочный staging, проверка issue-веток и сообщений, отдельная авторизация commit и push | [Навык](.agents/skills/git-change-management/SKILL.md), [руководство компонента](components/git-change-management/README.md) |
| `redmine-task-management` | Работа с Redmine через MCP и персональные YAML-сценарии создания и передачи задач | [Навык](.agents/skills/redmine-task-management/SKILL.md), [настройка и команды](components/redmine-task-management/README.md) |
| `engineering-workflow` | Root Codex выбирает native-специалистов для анализа, разработки и проверки | [Навык](.agents/skills/engineering-workflow/SKILL.md), [активация и проверки](components/engineering-workflow/README.md) |

Методология UER находится в одном `SKILL.md`; независимая роль — в `.codex/agents/universal-reviewer.toml`. Инфраструктура Toolkit не определяет правила ревью.

## Структура

```text
.agents/skills/<name>/     # Только SKILL.md и references для агента
.codex/agents/             # Роли агентов
components/<name>/        # Код, скрипты, схемы, тесты, зависимости и документация
scripts/                  # Установка и общий запуск проверок
tests/                    # Проверки инфраструктуры Toolkit
docs/                     # Общие правила устройства и расширения Toolkit
```

Правила владения и добавления навыков: [структура репозитория](docs/repository-layout.md). UER-специфичные схемы, зависимости, evaluations и patches находятся внутри компонента.

## Установка

Все команды выполняются от корня репозитория. Установка в настоящий home — отдельное осознанное действие оператора:

```bash
bash scripts/install-local.sh --target-home "$HOME" --component git-change-management
bash scripts/install-local.sh --target-home "$HOME" --component uer
bash scripts/install-local.sh --target-home "$HOME" --component redmine-task-management
bash scripts/install-local.sh --target-home "$HOME" --component engineering-workflow --component uer
```

Можно повторить `--component NAME`, чтобы установить несколько компонентов. `--all` устанавливает все четыре. Прежний вызов только с `--target-home` сохраняет прежние три компонента; engineering-workflow подключается явно.

The installer creates absolute skill symlinks. Component `uer` also installs
`~/.codex/agents/universal-reviewer.toml` as a regular file for native agent
registration; `engineering-workflow` installs its skill and four specialist profiles,
without implicitly selecting UER. The other components install only their skills. Profile upgrades migrate
an existing symlink to this checkout and adopt a regular profile identical to the
current source. A hidden `.<profile-filename>.toolkit-baseline` beside each
profile records the last installed bytes, allowing subsequent source updates only
when the installed copy is unchanged. Locally modified or unmanaged differing
profiles, foreign links and conflicting receipts stop the complete selection
before installation. Copying uses temporary files and per-file atomic replacement;
this is not a transaction across every filesystem operation. Do not remove the
receipt to force an update: reconcile local changes first. Selected sources,
parents and targets are checked; unselected components are untouched. Skill-only
installation requires neither UER sources nor Python. Redmine personal templates
are not created or moved.

Installer не редактирует глобальные `AGENTS.md` и `~/.codex/config.toml`. Перемещение репозитория нарушит абсолютные ссылки. Если новая роль или навык не видны в текущем сеансе Codex, откройте новый сеанс.

## Проверки

Проверки запускаются в Docker; тестовые зависимости на host не устанавливаются:

```bash
docker build -t ai-agents-toolkit-checks .
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks
```

Общий runner запускает каждую группу в отдельном Python-процессе и возвращает ошибку при сбое любой группы. Для независимой проверки добавьте команду:

```bash
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py toolkit
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py uer
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py git-change-management
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py redmine-task-management
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py engineering-workflow
```

Образ содержит зависимости текущих компонентов; их версии принадлежат `components/uer/requirements.txt` и `components/redmine-task-management/requirements-dev.txt`. Сам runner использует стандартную библиотеку. Installer проверяется только во временных home; тестовые коммиты создаются во временных Git-репозиториях контейнера. Redmine-тесты используют синтетические маршруты и отдельные временные конфигурации пользователей. AI evaluations и внешние интеграции выполняются отдельно от детерминированных тестов.

## Использование

Для разработки явно вызовите **`$engineering-workflow`** и опишите задачу.
Root выбирает нужные роли; простой баг не требует Architect, MR-review идёт прямо
в UER. Проверки, ограничение двух correction cycles и независимая оценка описаны
в Skill. Native-роли наследуют доступные root инструменты: их read-only инструкции
не являются технической изоляцией. [Прежние архитектурные выводы](docs/research/native-codex-feasibility.md)
сохранены как историческая справка, без плана отдельной платформы.

Для UER напишите **«Проверь MR <IID>»** в чате проверяемого проекта после однократной подготовки runtime и MCP. Для публикации и возврата одной командой напишите **«Проверь MR по задаче #123, опубликуй подтверждённые замечания и верни задачу в работу, если нужны исправления»**. Интерактивный режим использует независимое ревью и проверяет результат разрешённых MCP-записей. Настройка описана в [руководстве UER](components/uer/README.md).

Для применения Git Change Management во всех проектах добавьте в существующий пользовательский `AGENTS.md` правило применять навык к Git-backed implementation tasks, сохранять пользовательские изменения и staged content, требовать явное разрешение на commit и отдельное разрешение на push, соблюдать совместимые Git-конвенции проекта. Installer эти инструкции автоматически не меняет.

Read-only preflight из проверяемого Git-репозитория:

```bash
python3 /absolute/path/to/ai-agents-toolkit/components/git-change-management/scripts/preflight.py --message /absolute/path/to/message.txt
```

Preflight проверяет структурные Git-инварианты; авторизацию, смысл сообщения, принадлежность изменений задаче и отсутствие секретов проверяет агент. Правила `iss_<task_number>` и `refs #<task_number> BUGID: <task_number>` описаны в самом навыке. Подключение навыка через ссылку не доказывает его автоматический выбор моделью.

Для Redmine нужен уже подключённый MCP-сервер. Скилл поддерживает анализ задач, явно запрошенные изменения и персональные сценарии создания/передачи. Шаблоны у каждого пользователя свои и находятся вне Git: по умолчанию `${XDG_CONFIG_HOME:-$HOME/.config}/ai-agents-toolkit/redmine-task-management/templates/`. Можно задать `REDMINE_TASK_TEMPLATES_DIR` или явно выбрать каталог в текущем чате; скрипты принимают `--templates-dir`. Формат существующих YAML версии 1 сохраняется. Перенос шаблонов, Docker-проверки и переход со старой установленной копии описаны в [руководстве компонента](components/redmine-task-management/README.md).
