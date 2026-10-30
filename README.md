# ai-agents-toolkit

Монорепозиторий переиспользуемых навыков и ролей для агентов. Небольшие навыки содержат собственные ресурсы; сложные подсистемы имеют отдельный компонент.

## Каталог

| Компонент | Назначение | Исходники |
| --- | --- | --- |
| `uer` | Ревью кода, Evidence Validation и контролируемый GitLab lifecycle | [Навык](.agents/skills/uer-review/SKILL.md), [руководство компонента](components/uer/README.md) |
| `git-change-management` | Выборочный staging, проверка issue-веток и сообщений, отдельная авторизация commit и push | [Навык](.agents/skills/git-change-management/SKILL.md) |

Методология UER находится в одном `SKILL.md`; независимая роль — в `.codex/agents/universal-reviewer.toml`. Инфраструктура Toolkit не определяет правила ревью.

## Структура

```text
.agents/skills/<name>/     # SKILL.md, references, scripts и тесты навыка
.codex/agents/             # Роли агентов
components/uer/           # Runtime, контракты, команды, тесты и документы UER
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
```

Можно повторить `--component NAME`, чтобы установить несколько компонентов, или передать `--all`. Прежний вызов только с `--target-home` сохраняется как установка всех компонентов.

Installer создаёт абсолютные ссылки. Компонент `uer` подключает навык `uer-review` и роль `universal-reviewer.toml`; `git-change-management` — только свой навык. Установка простого навыка не требует исходников UER, Python или его runtime. До записи проверяются все выбранные источники, целевые пути и родительские каталоги. Существующие файлы и чужие ссылки не заменяются; повторная установка тех же ссылок безопасна. Неизбранные компоненты не проверяются и не устанавливаются.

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
```

Образ содержит зависимости текущих компонентов; их версии принадлежат `components/uer/requirements.txt`. Сам runner использует стандартную библиотеку. Installer проверяется только во временных home; тестовые коммиты создаются во временных Git-репозиториях контейнера. AI evaluations и внешние интеграции выполняются отдельно от детерминированных тестов.

## Использование

Для UER напишите **«Проверь MR <IID>»** в чате проверяемого проекта после подготовки runtime и MCP. Поддерживаемые режимы, настройка, ограничения и эксплуатационные свидетельства описаны в [руководстве UER](components/uer/README.md).

Для применения Git Change Management во всех проектах добавьте в существующий пользовательский `AGENTS.md` правило применять навык к Git-backed implementation tasks, сохранять пользовательские изменения и staged content, требовать явное разрешение на commit и отдельное разрешение на push, соблюдать совместимые Git-конвенции проекта. Installer эти инструкции автоматически не меняет.

Read-only preflight из проверяемого Git-репозитория:

```bash
python3 "$HOME/.agents/skills/git-change-management/scripts/preflight.py" --message /absolute/path/to/message.txt
```

Preflight проверяет структурные Git-инварианты; авторизацию, смысл сообщения, принадлежность изменений задаче и отсутствие секретов проверяет агент. Правила `iss_<task_number>` и `refs #<task_number> BUGID: <task_number>` описаны в самом навыке. Подключение навыка через ссылку не доказывает его автоматический выбор моделью.
