# Commit message and approval policy

## Required structure

```text
<Semantic summary of the user-visible capability or technical intent>

<Optional explanation of major implemented changes and important side effects>
<Optional explanation of tests, dependencies, migration or other affected layers>

refs #12312312 BUGID: 12312312
```

For a known Redmine task, the final line is mandatory and must match the numeric task ID in the exact branch name `iss_<number>`. Use precisely one occurrence of this footer. Do not append a different trailer after it. For a commit without a known Redmine task, use the subject and optional body according to the repository's conventions and omit the Redmine footer.

Write a short subject (preferably up to 100 characters). Prefer verbs describing the outcome, such as `Реализовано`, `Добавлено`, `Исправлено`, `Доработано`, `Оптимизировано`, `Актуализированы`. Avoid subjects like `Changed files`, `Update`, `Fix`, `misc`, and raw file lists. Do not claim outcomes that were not implemented or tests that were not run/added.

## Example — report feature

For a task that **actually implemented** report generation, filters, tests, an npm dependency update, and redirect logic:

```text
Реализовано формирование отчёта «Анализ»

Добавлена фильтрация данных и формирование отчёта по выбранным параметрам.
Добавлены тесты и обновлены npm-зависимости, необходимые для реализации.
Доработано перенаправление после выполнения операции.

refs #12312312 BUGID: 12312312
```

Omit any sentence if the corresponding change did not occur. Name actual filter semantics or other behavior only when verified.

## Example — focused bug fix

```text
Исправлено перенаправление после завершения авторизации

Устранён повторный переход на страницу входа при восстановленной сессии.
Добавлен регрессионный тест для этого сценария.

refs #98765 BUGID: 98765
```

## Scope and grouping

- One task does not always mean one giant commit. Separate **logically independent** changes when that improves reviewability, but never create extra commits beyond the user's explicitly approved count/scope.
- Distinct, unrelated changes discovered during implementation must not be smuggled into a task commit. Propose a separate task/commit or leave them unstaged.
- Functional layers involved in the same cohesive change (implementation, tests, fixtures, UI, schema, configuration, intended dependencies) can appear together and be accurately summarized in the body.
- Distinguish `tests added` from `tests executed`, `dependencies updated` from `lockfile changed unintentionally`, and `redirect logic improved` from `redirect files modified`.
- Subject and body are drafted from issue intent **and verified staged diff**, with the diff determining truth when original task details no longer match.

## Authorization examples

`Commit these reviewed changes` or `Implement the task and commit when finished` authorizes a single matching commit. An affirmative answer to an explicit proposed-commit confirmation authorizes that proposed commit. `Looks good`, `continue`, `finish the step`, `tests passed`, or silence do not authorize an unproposed commit. If the task scope or staged diff materially changes, approval must be renewed.

Permission to commit does not authorize push. `Commit and push` explicitly authorizes both, with independent preflight checks before each operation.
