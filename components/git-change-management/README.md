# Git Change Management

Инструкции и правила авторизации находятся в [скилле](../../.agents/skills/git-change-management/SKILL.md) и его references. Компонент содержит read-only preflight и тесты; дополнительных Python-зависимостей нет.

## Установка

Из корня Toolkit, когда нужна установка в настоящий home:

```bash
bash scripts/install-local.sh --target-home "$HOME" --component git-change-management
```

Installer создаёт ссылку только на каталог инструкций. Скилл находит этот компонент через реальный путь установленной ссылки; для работы helper нужен полный checkout Toolkit. Ни UER, ни Redmine runtime не требуются.

## Preflight

Запускайте из Git-репозитория, изменения которого проверяются. Для коммита по задаче Redmine используйте:

```bash
python3 /absolute/path/to/ai-agents-toolkit/components/git-change-management/scripts/preflight.py \
  --message /absolute/path/to/message.txt
```

Для коммита без Redmine-задачи передайте `--branch <ветка>`, указав подтверждённую пользователем ветку. Preflight сверит её с текущей веткой и проверит сообщение без требования Redmine-ссылки.

Команда проверяет структурные Git-инварианты и сообщение. Авторизацию, принадлежность staged-изменений задаче, смысл сообщения и отсутствие секретов проверяет агент по правилам скилла. Успешный preflight не разрешает commit или push.

## Проверки

Из корня Toolkit:

```bash
docker build -t ai-agents-toolkit-checks .
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py git-change-management
```

Тестовые коммиты создаются только во временных репозиториях контейнера. Установка проверяется отдельно общей группой `toolkit` во временных home.
