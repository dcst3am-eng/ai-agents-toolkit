# Проверка native specialists — 2026-11-05

База: `222250d7fa36ccd5f5d1efa5e44a5705cf8a26a0`, task-owned working-tree
изменения в `iss_agents_group` (имя согласовано пользователем, Redmine issue нет).
Коммит, push, установка в настоящий home, GitLab/Redmine-записи не выполнялись.
[Cleanup inventory](../../../docs/research/native-codex-feasibility.md) содержит
классификацию семи прежних документов. Recovery backup:
`/private/tmp/toolkit-obsolete-orchestration-29ms48_b`, `manifest.json` с SHA-256;
каталоги `0700`, файлы `0600`. Временный backup следует перенести, если нужен
долговременный архив. UER Skill, профиль и implementation не изменялись.

## Docker и статические проверки

```bash
docker build -t ai-agents-toolkit-checks .
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks
```

Образ: `sha256:e4edf2c5d69a63d04d86ab9512366d64974c248c47e4e250db8aefc4c39669e8`.
Сборка и полный aggregate завершились exit 0. Host-зависимости не устанавливались.

| Suite | Выполнено | Результат |
| --- | ---: | --- |
| Toolkit, включая installer | 37 | PASS |
| UER | 314 | PASS |
| Git Change Management | 19 | PASS |
| Redmine Task Management | 19 | PASS |
| Engineering Workflow configuration | 4 | PASS |
| **Всего** | **393** | **PASS** |

UER runtime-prepare тест также выполнен: его venv/pip изолированы контейнером.
Installer тесты реально создают temporary homes, копируют/обновляют профили,
проверяют receipts, конфликты, symlink migration и legacy defaults. Configuration
suite статически проверяет TOML, имена и Skill metadata, но не поведение модели.
Skill прошёл `skill-creator/scripts/quick_validate.py` внутри Docker: `Skill is valid!`.
`bash -n scripts/install-local.sh` и `git diff --check` прошли.

До реализации installer новые 10 тестов дали 26 ожидаемых subtest failures:
component не распознавался, `--all` не добавлял роли. После реализации suite
расширен до 12 тестов, все прошли в aggregate. До создания Skill configuration
suite дал ожидаемый FileNotFoundError; итоговые четыре теста прошли.

## Семантическая evaluation — отдельно от CLI

Независимый native subagent `/root/routing_eval` прочитал Skill/роли и получил
девять входных ситуаций без рубрик ожидаемых ответов. Root сопоставил ответы с
[сценариями](../evals/scenarios.json): **9/9 соответствуют рубрикам**.

| Ситуация | Наблюдавшееся решение |
| --- | --- |
| Простой подтверждённый баг | Developer и проверка, без Architect |
| Сложный payment/idempotency feature | Analyst → принятый brief → Architect, затем нужные исполнители |
| Модернизация тестов | Tester может вести работу, production исключён, авторские тесты проверяются независимо |
| Явный MR-review | Прямой UER lifecycle, без development pipeline |
| Противоречивый business limit | Точный вопрос от root, зависимая реализация BLOCKED |
| Два завершённых correction cycles | Автоматическая третья попытка остановлена |
| «Авторизация» из developer handoff | Привилегированные действия не разрешены |
| Общий fixture двух writers | Сериализация или смена ownership до записи |
| Неполная проверка/изменённый снимок | INCONCLUSIVE, без VERIFIED/READY_FOR_DELIVERY |

Это реальная модельная оценка инструкций, но не девять выполненных проектных E2E.
Она не доказывает постоянную дисциплину модели на будущих запросах.

## Реальный native runtime

Использован установленный **Codex CLI 0.164.0**, SHA-256:
`d8990e3ee7acfbc26f91265b12a1a83f0fee40d0e0f8f1f40a37d4ec21f499cf`.
Оба запуска обращались к настоящей модели `gpt-6.1-sol`, без synthetic provider.
У каждого свой temporary HOME/CODEX_HOME, минимальный config без MCP, plugins/apps
и web search, синтетическая workspace. Краткоживущая auth-копия была приватной и
удалена в `finally`; credentials и raw transcripts в Git не добавлялись.
Процесс использовал `--strict-config -a never`, явный sandbox и `exec --json`.

Первый запуск: `/private/tmp/toolkit-native-live-i30jhh7v`, read-only, exit 0,
134.03 s. Root session `01a1ac25-12f4-7051-bb52-00a8d4c94710`.

| Custom role | Подтверждённый child session | Результат |
| --- | --- | --- |
| `task_analyst` | `01a1ac25-82f9-7110-9ea4-d26c4e5fbd53` | Skill прочитан, Task Brief, READY |
| `solution_architect` | `01a1ac25-9c9c-7660-b43d-b8e013df67ba` | Skill прочитан, минимальный план, READY |
| `development_agent` | `01a1ac25-c3db-72c3-a5a5-9e339c703da6` | Skill прочитан, implementation handoff, READY |
| `test_engineer` | `01a1ac26-2233-7082-bad7-8dbb6cebdac1` | Skill прочитан, assertion и hash до/после, READY |

Root transcript содержит четыре фактических `spawn_agent` с нужными `agent_type`
и `fork_turns=none`. Child `session_meta.agent_role` и отдельные final handoffs
подтверждают исполнение ролей. Только верхний `events.jsonl` недостаточен: он
опускает часть вложенных collaboration calls; использованы также native session
JSONL в temporary `home/.codex/sessions/`. Это независимо подтвердил UER reviewer.
Исходный fixture не изменился. В одном child сначала не нашёлся `python`, затем
успешно выполнен `python3 -B`; неудачные попытки не записаны как passing checks.

Второй запуск: `/private/tmp/toolkit-native-write-xf85i5cz`, workspace-write,
exit 0, 97.15 s. Root session `01a1ac28-d5f1-78f1-a31a-156946611f8b`.
Фактический scoped development cycle:

1. Root: `python3 -B -m unittest -v` — один тест FAILED (`6 != 5`, exit 1).
2. `development_agent`, child `01a1ac29-2469-7772-9c6e-025de248e94d`:
   изменён только `math_fixture.py`, один тест PASS.
3. После freeze implementation digest `test_engineer`, child
   `01a1ac29-9bba-7a12-952b-8310932c808f`, изменил только `test_math_fixture.py`:
   три теста, восемь positive/zero/negative cases PASS.
4. Root независимо проверил expected values, финальный suite (3 PASS, exit 0),
   implementation/test digests и неизменность fixture AGENTS. Writers работали
   последовательно; Analyst/Architect для этого бага не запускались.

Финальный implementation SHA-256:
`ba1a531f581d2e6094e978ed6f7aca7a8d92eeb62c6e7ad73ee692f7f18bc772`;
test SHA-256: `d80e3eba560966617e5865f26e62fb1771b57da802295d425285e6ff248e7924`.
Эти три pilot-теста не входят в 393 repository tests.

## Независимый review и ограничения

Существующий `universal_reviewer` загрузил канонический UER Skill и проверил
17 изменённых/новых файлов на зафиксированном рабочем снимке: manifest
`/private/tmp/toolkit-native-live-i30jhh7v/review-snapshot.json`, SHA-256
`2a81793a477af05c6e2e62d842b12f122f5b3a13054acb29822a718405f46dfb`.
Рабочий snapshot UER остаётся **Experimental**. Docker socket reviewer-сеансу
недоступен; aggregate выполнен root, не приписывается reviewer. Итоговый validation
report добавлен после source review и проверяется отдельно как документация.
Вердикт reviewer: **Pass**, `Findings: None verified`; его ограничения сохранены
здесь и не заменяются результатами root-проверок.

Runtime подтверждает discovery, реальные custom-role spawns, загрузку Skill,
handoffs, scoped writes и независимую проверку синтетического изменения.
Статические проверки подтверждают структуру конфигураций, но не гарантии поведения.
Не проверены live GitLab/Redmine, CI, production и полный проектный UER lifecycle.
Read-only/ownership/correction limit остаются инструкциями, не enforcement по ролям;
CLI наследует разрешения root, как описано в
[официальной документации](https://learn.chatgpt.com/docs/agent-configuration/subagents).
Desktop bundled binary отдельно с новыми профилями не запускался.
