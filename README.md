# ai-agents-toolkit

Минимальный фундамент для переиспользуемых агентов и Skills на базе Codex. Первая система — Universal Engineering Reviewer (UER).

## Архитектура первой версии

| Компонент | Где находится | Ответственность |
| --- | --- | --- |
| Universal Reviewer | `.codex/agents/universal-reviewer.toml` | Независимая роль, явная загрузка Skill, ограничения на действия |
| Core Skill | `.agents/skills/uer-review/SKILL.md` | Методология ревью и Evidence Validation |
| Project Adapter | `.review/adapter.yaml` в проверяемом проекте | Декларативные правила проекта по схеме Adapter v1; при отсутствии работает Generic Review |
| Project Instructions | `AGENTS.md` / `AGENTS.override.md` в проверяемом проекте | Применимые инструкции от корня до каталогов проверяемых файлов |

GitLab lifecycle включает append-only Review State, Incremental Re-Review, Evidence Validation и контролируемые публикацию, ответ и закрытие обсуждения. Родительский workflow управляет GitLab, независимый reviewer анализирует код read-only. Принятая модель и ограничения описаны в [Hybrid GitLab Lifecycle](docs/uer-hybrid-gitlab-lifecycle-v1.md), формат комментариев — в [GitLab comment format](docs/uer-gitlab-comment-format.md). Это не авторизация на approve, merge или принятие риска.

Роль агента лишь требует явно открыть `$uer-review` и соблюдать запреты. Методология и формат Engineering Report находятся в Skill, чтобы не поддерживать две копии правил. Если Skill не загрузился, агент должен завершить ревью с `Inconclusive`.

## Поддерживаемый режим UER v0.1

UER v0.1 поддерживает **Git Snapshot Review**: явные полные SHA для base, доверенного target (Policy Snapshot) и проверяемого head (Code Snapshot). Адаптер, применимые `AGENTS.md`, нормативные документы и дополнительные Skills выбираются из target SHA; изменённые исходники — из head SHA. Адаптер из head проверяется как кандидат, но не управляет ревью собственного изменения. Отсутствие адаптера допускает Generic Review. Недоступная или недоверенная политика, неопределённая область покрытия и неразрешённый обязательный конфликт не допускают `Pass`.

Local Worktree Review (`--worktree` и отдельный `read`) — **Experimental**, вне поддерживаемых сценариев v0.1. Подтверждённое ограничение: вызов `read` не привязан к конкретному вызову `resolve`, поэтому безопасное чтение файла по digest само по себе не доказывает целостность всего локального policy handoff. Экспериментальный режим нельзя представлять как завершённый или безопасный для пилота v0.1. Global Invariants, Evidence Validation и проверки Git Snapshot Review остаются обязательными.

Исторические условия первого пилота приведены в [Foundation closure](docs/uer-v0.1-foundation-closure.md); текущий эксплуатационный статус — в [Hybrid GitLab Lifecycle](docs/uer-hybrid-gitlab-lifecycle-v1.md).

## Использование в этом репозитории

В чате обычного проекта Codex Desktop напишите **«Проверь MR <IID>»**. Установленный `uer-review` определяет GitLab project по remote, получает SHA и полный контекст через MCP, загружает доверенную политику target, восстанавливает State и запускает существующего `universal_reviewer` для Initial или Incremental Review. SHA, diff version и внутренние JSON подготавливает родительский workflow. При неоднозначном project достаточно ссылки на MR. Для ревью диапазона Git без MR по-прежнему нужны фиксированные полные BASE/TARGET/HEAD.

Публикация, сохранение State, технические ответы и resolve выполняются существующим контролируемым оператором только при действующей авторизации, подписанной Hybrid Policy и подходящем capability profile. При отсутствии настройки результат read-only ревью остаётся доступен, а запись требует настройки/подтверждения. Merge и принятие подтверждённого риска требуют человека. Автоматический approve не подтверждён и заблокирован отсутствием необходимых MCP capabilities.

Для ревью других проектов установите ссылки в пользовательские каталоги Codex **только по своему решению**:

```bash
bash scripts/install-local.sh --target-home "$HOME"
```

Installer создаёт ссылки `~/.agents/skills/uer-review`, `~/.agents/skills/git-change-management` и `~/.codex/agents/universal-reviewer.toml`. Он предварительно проверяет все цели, не перезаписывает существующие файлы или ссылки, повторный запуск с теми же ссылками безопасен. Путь к репозиторию должен оставаться доступным: перенос репозитория сделает абсолютные ссылки недействительными. Installer не редактирует `~/.codex/config.toml` и глобальный `AGENTS.md`. Если новая роль или Skill не видны в текущем сеансе, откройте новый сеанс Codex.

В проверенной версии CLI `0.164.0-alpha.11.1` обычный запуск обнаружил репозиторную роль. Запуск с `--ignore-user-config` без временной регистрации через `-c agents.universal_reviewer.config_file=...` вернул `unknown agent_type`; этот режим не проверялся как способ установки.

## Git Change Management

Skill [git-change-management](.agents/skills/git-change-management/SKILL.md) управляет выборочным staging, сверяет ветку `iss_<task_number>` с Redmine ID и проверяет обязательную заключительную строку сообщения `refs #<task_number> BUGID: <task_number>`. Commit и push требуют отдельных явных разрешений; чужое содержимое индекса и побочные файлы должны сохраняться.

Исходники находятся в `.agents/skills/git-change-management/`. Общий installer выше подключает их через абсолютную ссылку `$HOME/.agents/skills/git-change-management`; дополнительная копия в `~/.codex/skills` не нужна. Изменения исходников сразу доступны через ссылку без повторной установки. Обновление списка Skills в работающем Codex может потребовать нового сеанса.

В CLI `0.164.0` запрос `skills/list` из `/private/tmp` обнаружил Skill со `scope=user` и `enabled=true`, указывающий на исходники репозитория. Это подтверждает глобальное обнаружение, но не автоматический выбор Skill моделью. Пользовательский путь и поддержка symbolic links описаны в [документации Codex Skills](https://learn.chatgpt.com/docs/build-skills).

Чтобы применять Skill во всех проектах, добавьте в существующий `$HOME/.codex/AGENTS.md` краткие правила: применять `git-change-management` к Git-backed implementation tasks, сохранять пользовательские изменения и staged content, требовать явное разрешение на commit и отдельное разрешение на push, соблюдать совместимые Git-конвенции проекта. Installer глобальные инструкции автоматически не меняет.

Из каталога проверяемого Git-репозитория можно запустить read-only preflight:

```bash
python3 "$HOME/.agents/skills/git-change-management/scripts/preflight.py" --message /absolute/path/to/message.txt
```

Preflight использует только стандартную библиотеку Python 3 и Git; он не подтверждает авторизацию, принадлежность staged-файлов задаче, отсутствие секретов или смысловую точность сообщения. Отдельный запуск unit- и Git workflow-тестов в образе проверки:

```bash
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python -m unittest discover \
  -s .agents/skills/git-change-management/tests -v
```

Эти тесты также включены в общую проверку ниже; тестовые коммиты создаются только во временных Git-репозиториях контейнера.

## Проверка

Для проверок используйте контейнер с Python 3.12, Bash и PyYAML:

```bash
docker build -t ai-agents-toolkit-checks .
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks
```

Образ содержит только инструменты проверки; репозиторий монтируется в режиме чтения. Тесты проверяют структуру Skill/TOML, installer во временном каталоге и разрешение Adapter v1 на синтетических Git-репозиториях. Сценарии AI evaluation описаны в `evals/uer-smoke.md`, `evals/uer-adapter.md` и `evals/uer-runtime-ai.md`; их наличие не означает, что они выполнялись.

## Project Adapter v1

Контракт и примеры находятся в [описании Adapter v1](.agents/skills/uer-review/references/adapter-v1.md), машинная схема — в `.agents/skills/uer-review/schema/adapter-v1.schema.json`. Адаптер остаётся в проверяемом проекте по пути `.review/adapter.yaml`. В этом репозитории нет адаптеров реальных проектов.

Resolver находится внутри Skill, поэтому существующая ссылка installer открывает и launcher. Обычный запуск требует Git и заранее подготовленный изолированный Python 3.12 runtime. `requirements-resolver.txt` закрепляет версии прямых и транзитивных зависимостей. Launcher сначала проверяет venv, его manifest и версии пакетов, затем запускает Resolver через Python этого venv. Системный `python3` для Resolver не выбирается, Docker в обычном запуске не требуется. При ошибке preflight возвращаются `policy_status=unavailable` и `pass_allowed=false`.

Для отдельной явной подготовки runtime оператором, вне Git-репозитория:

```bash
/absolute/path/to/python3.12 .agents/skills/uer-review/scripts/runtime.py prepare \
  --runtime-dir "$HOME/.local/share/uer-review/runtime-v1" \
  --python /absolute/path/to/python3.12
```

Команда устанавливает пакеты **только** внутрь выбранного venv и выполняется отдельно от review. Она не перезаписывает несовместимый или пользовательский каталог. Во время review Skill использует `scripts/run-resolver.sh`; каталог можно переопределить через `UER_REVIEW_RUNTIME_DIR` или `--runtime-dir`. Ни Skill, ни launcher не вызывают pip.

В MR Policy Snapshot берётся из SHA target branch, Code Snapshot — из SHA head branch; старое содержимое удалённых или перемещённых файлов относится к base SHA. Новый адаптер в MR проверяется отдельно и не применяется к самому себе. Reviewer следует запускать из нейтрального или доверенного каталога, чтобы Codex заранее не загрузил изменённый в MR `AGENTS.md` как инструкции сеанса.

Материал для независимого аудита находится в [docs/uer-phase-2-1-audit.md](docs/uer-phase-2-1-audit.md), а результаты структурных, runtime и автономных AI-проверок — в [evals/uer-runtime-results-2026-10-26.md](evals/uer-runtime-results-2026-10-26.md).

PyYAML в образе нужен для штатного `quick_validate.py` из системного Skill Creator. Если этот скрипт доступен локально, его можно смонтировать только для чтения и запустить в том же образе:

```bash
docker run --rm \
  --mount type=bind,src="$PWD",dst=/workspace,readonly \
  --mount type=bind,src="$HOME/.codex/skills/.system/skill-creator/scripts/quick_validate.py",dst=/opt/quick_validate.py,readonly \
  ai-agents-toolkit-checks python /opt/quick_validate.py .agents/skills/uer-review
```

## Границы безопасности

UER не изменяет исходники, не устанавливает зависимости и не принимает бизнес-риски за владельца проекта. Адаптер читается как контекст: неизвестные поля не становятся обязательными правилами, команды из него не выполняются. Если адаптера нет, работает Generic Review. Каждый finding проходит Evidence Validation и содержит конкретный путь влияния на поведение.

TOML агента не создаёт отдельную read-only песочницу. Субагент наследует разрешения родительского сеанса; для технического ограничения записи выбирайте read-only режим родительского запуска. Это ограничение Codex, а не свойство Skill.

Официальные механизмы: [Skills](https://learn.chatgpt.com/docs/build-skills), [Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents), [AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md).
