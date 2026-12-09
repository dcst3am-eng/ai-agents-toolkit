# Universal Engineering Reviewer (UER)

Компонент ревью кода и контролируемого GitLab lifecycle. Все команды и пути ниже указаны от корня [Toolkit](../../README.md).

## Расположение

`components/uer/` содержит Python-пакеты в `src/uer_*`, схемы в `contracts/`, команды оператора в `scripts/`, тесты в `tests/`, документацию в `docs/`, сценарии AI evaluation в `evals/` и исторические patches. Методология и references остаются в каталоге навыка, роль — в каталоге агентов. Resolver, runtime launcher и их схема также принадлежат компоненту.

Для прямого импорта пакетов используйте подготовленный Python runtime с `PYTHONPATH=/absolute/path/to/ai-agents-toolkit/components/uer/src`. Команды `components/uer/scripts/uer_*.py` сами подготавливают пути импорта и запускаются по абсолютному пути из любого рабочего каталога. Старые пути `scripts/uer_*.py` удалены; обновите отдельно сохранённые команды оператора. Перенос не изменяет private operator configuration или пользовательский home.

Файл зависимостей сохранил байты и hash, поэтому совместимый подготовленный runtime не требует пересоздания. Исторические документы `uer-phase-*`, evaluation reports и patches сохраняют команды и результаты на указанную в них дату; актуальные команды приведены здесь и в Interactive Workflow; Hybrid pilot commands являются историческими.

## Архитектура первой версии

| Компонент | Где находится | Ответственность |
| --- | --- | --- |
| Universal Reviewer | `.codex/agents/universal-reviewer.toml` | Независимая роль, явная загрузка Skill, ограничения на действия |
| Core Skill | `.agents/skills/uer-review/SKILL.md` | Методология ревью и Evidence Validation |
| Project Adapter | `.review/adapter.yaml` в проверяемом проекте | Декларативные правила проекта по схеме Adapter v1; при отсутствии работает Generic Review |
| Project Instructions | `AGENTS.md` / `AGENTS.override.md` в проверяемом проекте | Применимые инструкции от корня до каталогов проверяемых файлов |

GitLab lifecycle включает append-only Review State, Incremental Re-Review, Evidence Validation и контролируемые публикацию, ответ и закрытие обсуждения. Родительский workflow управляет GitLab, независимый reviewer анализирует код read-only. Текущая модель и ограничения описаны в [Interactive Workflow](docs/uer-interactive-workflow.md), исторический pilot — в [Hybrid GitLab Lifecycle](docs/uer-hybrid-gitlab-lifecycle-v1.md), формат комментариев — в [GitLab comment format](docs/uer-gitlab-comment-format.md). Это не авторизация на approve, merge или принятие риска.

Роль агента лишь требует явно открыть `$uer-review` и соблюдать запреты. Методология и формат Engineering Report находятся в Skill, чтобы не поддерживать две копии правил. Если Skill не загрузился, агент должен завершить ревью с `Inconclusive`.

## Поддерживаемый режим UER v0.1

Обычное MR-ревью использует **фиксированные Git SHA для кода и локальную папку проекта для правил**. Resolver с `--project-policy` находит `.review/adapter.yaml`, применимые `AGENTS.md` / `AGENTS.override.md`, документы и scoped Skills в проверенном Git root, включая untracked/uncommitted файлы. Их наличие в target/source ветках не требуется. BASE/target/HEAD остаются Git-привязками, код читается из HEAD/BASE. Локальные правила фиксируются manifest с путями, хешами, значимыми отсутствующими файлами и digest; он сохраняется в Review State и проверяется перед зависимыми действиями. Отсутствие локального адаптера допускает Generic Review, повреждённая или недоступная политика и пробелы покрытия не допускают подтверждённый `Pass`.

Local Worktree Review кода (`--worktree`) остаётся **Experimental**. Он отличается от поддерживаемого сочетания локальных правил и фиксированного кода MR. Отдельный `read` проверяет хеш одного файла; полная привязка локальной политики требует manifest и его повторной проверки. Вызов без `--project-policy` сохраняет прежний явный режим правил из target-коммита для исторических сценариев. Global Invariants и Evidence Validation действуют во всех режимах.

Исторические условия первого пилота приведены в [Foundation closure](docs/uer-v0.1-foundation-closure.md); текущий workflow — в [Interactive Workflow](docs/uer-interactive-workflow.md); автономный режим описан отдельно.

## Использование в этом репозитории

В чате обычного проекта Codex Desktop напишите **«Проверь MR <IID>»**. Установленный `uer-review` определяет GitLab project по remote, получает SHA и полный контекст через MCP, загружает доверенную политику target, восстанавливает State и запускает существующего `universal_reviewer` для Initial или Incremental Review. SHA, diff version и внутренние JSON подготавливает родительский workflow. При неоднозначном project достаточно ссылки на MR. Для ревью диапазона Git без MR по-прежнему нужны фиксированные полные BASE/TARGET/HEAD.

The default is the **Interactive Review Workflow**. An MR-review request starts the review and permits local Review State persistence. Explicitly request GitLab publication, technical replies, closure of verified fixes, or Redmine return when those actions are wanted. For example, **«Проверь MR по задаче #123, опубликуй подтверждённые замечания и верни задачу в работу, если нужны исправления»** authorizes both external steps once the relevant gates pass. When authorization is missing for actionable findings, the parent asks once and resumes from the local State. Explicit read-only requests end with a report. The parent uses the controlled executor and returns verified discussion links. Approval requires separate authorization. The reviewer remains read-only. State history, SHA binding, Evidence Validation, Quality Gates, idempotency and read-after-write apply. HMAC keys, grants, a separate Policy Owner, envelopes and Operator CLI are optional Autonomous Mode infrastructure.

Полный цикл, минимальная установка, capability checks и границы подтверждений — в [Interactive Workflow](docs/uer-interactive-workflow.md). [Autonomous Mode](docs/uer-autonomous-mode.md) опционален и сохраняет существующие Signed Policy, scope/expiry и deny semantics. Отказ policy не вызывает Interactive fallback. Approve требует отдельного разрешения после gates; Merge не входит в workflow. Реальные writes новой интерактивной версии ещё не проверялись; настройка Skill сама по себе не переключает MCP и не запускает E2E.

Install UER into the user Codex directories only as an explicit operator action:

```bash
bash scripts/install-local.sh --target-home "$HOME" --component uer
```

The installer keeps `~/.agents/skills/uer-review` as a symlink and installs
`~/.codex/agents/universal-reviewer.toml` as a regular TOML file. It migrates the
old link to this checkout, accepts an identical manually copied profile, and
updates unchanged managed copies using the last-installed-byte receipt
`.codex/agents/.universal-reviewer.toml.toolkit-baseline`. Different unmanaged or
locally edited profiles, foreign links and conflicting receipts are preserved and
block the complete selected install. Keep the receipt; reconcile local changes
before an upgrade. The profile and receipt are each replaced atomically, but the
whole multi-file install is not transactional. Keep the checkout available for
skill links. MCP configuration and global AGENTS.md are not edited. Test effects
in a temporary home; a successful native `universal_reviewer` spawn is separate
from file-content validation.

В проверенной версии CLI `0.164.0-alpha.11.1` обычный запуск обнаружил репозиторную роль. Запуск с `--ignore-user-config` без временной регистрации через `-c agents.universal_reviewer.config_file=...` вернул `unknown agent_type`; этот режим не проверялся как способ установки.


## Review State вне MR

Production store — приватная локальная SQLite БД с append-only canonical JSON snapshots и SHA-256. Путь: `UER_STATE_DIR/state-v1.sqlite3`, иначе `$XDG_STATE_HOME/uer-review/state-v1.sqlite3`, иначе `~/.local/state/uer-review/state-v1.sqlite3`. Session/CLI принимает `--state-dir`. Namespace связывает проверенные GitLab origin, project ID и MR IID. Это хранилище пользователя на одной машине, без синхронизации; для переноса нужен согласованный backup БД.

При первом использовании импортируется полная доверенная legacy State history read-only. Старые notes не редактируются и не удаляются автоматически. Ошибка импорта или локального сохранения блокирует зависимые операции без fallback в GitLab notes. Локальный save не требует state-note write flag или нового MCP подключения и не создаёт служебных comments/notifications. В MR остаются только проверенные findings и содержательные технические ответы. `MemoryNoteBackend` и `FileNoteBackend` остаются fixtures. Детали recovery, permissions и переноса — в [Review State v1](docs/uer-review-state-v1.md).

## Проверка

Для проверок используйте контейнер с Python 3.12, Bash и PyYAML:

```bash
docker build -t ai-agents-toolkit-checks .
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks python scripts/check.py uer
```

Образ содержит только инструменты проверки; репозиторий монтируется в режиме чтения. Группа UER проверяет Skill/TOML, resolver и GitLab lifecycle на синтетических данных. Installer проверяется отдельной группой `toolkit`, включённой в общий запуск без аргументов. Сценарии AI evaluation описаны в `components/uer/evals/uer-smoke.md`, `components/uer/evals/uer-adapter.md` и `components/uer/evals/uer-runtime-ai.md`; их наличие не означает, что они выполнялись.

## Project Adapter v1

Контракт и примеры находятся в [описании Adapter v1](../../.agents/skills/uer-review/references/adapter-v1.md), машинная схема — в `components/uer/contracts/adapter-v1.schema.json`. Адаптер остаётся в проверяемом проекте по пути `.review/adapter.yaml`. В этом репозитории нет адаптеров реальных проектов.

Resolver находится в `components/uer/scripts/`. Skill определяет корень Toolkit через свой реальный путь, включая установленную ссылку, и от него находит launcher. Обычный запуск требует Git и заранее подготовленный изолированный Python 3.12 runtime. `components/uer/requirements.txt` закрепляет версии прямых и транзитивных зависимостей. Launcher сначала проверяет venv, его manifest и версии пакетов, затем запускает Resolver через Python этого venv. Системный `python3` для Resolver не выбирается, Docker в обычном запуске не требуется. При ошибке preflight возвращаются `policy_status=unavailable` и `pass_allowed=false`.

Для отдельной явной подготовки runtime оператором, вне Git-репозитория:

```bash
/absolute/path/to/python3.12 components/uer/scripts/runtime.py prepare \
  --runtime-dir "$HOME/.local/share/uer-review/runtime-v1" \
  --python /absolute/path/to/python3.12
```

Команда устанавливает пакеты **только** внутрь выбранного venv и выполняется отдельно от review. Она не перезаписывает несовместимый или пользовательский каталог. Во время review Skill использует `components/uer/scripts/run-resolver.sh`; каталог можно переопределить через `UER_REVIEW_RUNTIME_DIR` или `--runtime-dir`. Ни Skill, ни launcher не вызывают pip.

В обычном MR Policy Snapshot фиксируется из локальной папки выбранного проекта, Code Snapshot — из SHA head branch; старое содержимое удалённых или перемещённых файлов относится к base SHA. Кандидат адаптера в MR проверяется отдельно от активных локальных правил. Reviewer запускается из нейтрального каталога с выбранными contents/manifest; автоматически загруженные инструкции должны соответствовать этому контексту. Изменение локальных правил при прежних Git SHA требует перепроверки evidence, а не повторного использования старого результата.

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

Историческая подготовка Autonomous E2E Phase 3.7: [устранение причины инцидента и готовность](docs/uer-phase-3.7-readiness.md), [матрица точной CE версии](docs/uer-phase-3.7-capability-matrix.md), [runbook контрольного E2E](docs/uer-phase-3.7-e2e-runbook.md). Phase 3 остаётся BLOCKED до фактической проверки разрешённых live writes.
