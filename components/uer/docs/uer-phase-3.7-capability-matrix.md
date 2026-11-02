# GitLab CE 18.11.12 — Capability Matrix

Привязка профиля: CE `18.11.12`, upstream commit `592c6ce238b6ade2469aaf1bb7e6adb9921aba95`. Официальный [tag](https://gitlab.com/gitlab-org/gitlab-foss/-/tags/v18.11.12) указывает на этот commit. Сохранённое корпоративное наблюдение `version=18.11.12`, `revision=592c6ce238b`, `enterprise=false` совпадает с ним, но само по себе не является свежим наблюдением установленного экземпляра.

| Возможность | CE в точной revision | Источник и фактическая проверка |
| --- | --- | --- |
| POST MR `/approve` | Поддерживается | [API source](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/lib/api/merge_request_approvals.rb) вызывает ApprovalService; переданный `sha` проверяется до записи |
| GET MR `/approvals` | Поддерживается | [CE entity](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/lib/api/entities/merge_request_approvals.rb): effective eligibility, prior approval и approving users |
| MR `/approval_state` | EE implementation; не CE requirement | [EE API](https://gitlab.com/gitlab-org/gitlab/-/blob/v18.11.12-ee/ee/lib/ee/api/merge_request_approvals.rb) |
| Project `/approvals` | EE implementation | [ProjectApprovals](https://gitlab.com/gitlab-org/gitlab/-/blob/v18.11.12-ee/ee/lib/api/project_approvals.rb) |
| Project `/approval_rules` | EE implementation | [ProjectApprovalRules](https://gitlab.com/gitlab-org/gitlab/-/blob/v18.11.12-ee/ee/lib/api/project_approval_rules.rb) |
| Project `/merge_request_approval_setting` | EE implementation | [ProjectApprovalSettings](https://gitlab.com/gitlab-org/gitlab/-/blob/v18.11.12-ee/ee/lib/api/project_approval_settings.rb) |
| MR author restriction | CE не предоставляет отдельный EE setting | [CE policy](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/app/policies/merge_request_policy.rb), [EE approval state](https://gitlab.com/gitlab-org/gitlab/-/blob/v18.11.12-ee/ee/app/models/approval_state.rb) |
| Committer restriction | CE не предоставляет отдельный EE setting | Та же source distinction; не определять GitLab identity по commit email |
| Password/SAML approval reauth | EE service layer | [CE ApprovalService](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/app/services/merge_requests/approval_service.rb), [EE extension](https://gitlab.com/gitlab-org/gitlab/-/blob/v18.11.12-ee/ee/app/services/ee/merge_requests/approval_service.rb) |
| PUT discussion `resolved=true` | Поддерживается CE | [Discussions API](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/lib/api/discussions.rb), [notes permission helper](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/lib/api/helpers/notes_helpers.rb) проверяют actual actor |
| Pipeline/discussion Merge gates | Поддерживаются CE, относятся к Merge | [Project entity](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/lib/api/entities/project.rb), [CI service](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/app/services/merge_requests/mergeability/check_ci_status_service.rb) |

## Почему effective eligibility достаточно для CE upstream permission

CE entity и [ApprovalService](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/app/services/merge_requests/approval_service.rb) вызывают одинаковый predicate. [Approvable](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/app/models/concerns/approvable.rb) учитывает существование пользователя, отсутствие его предыдущего approval и effective permission. POST дополнительно проверяет MR state; [SHA helper](https://gitlab.com/gitlab-org/gitlab-foss/-/blob/592c6ce238b6ade2469aaf1bb7e6adb9921aba95/lib/api/helpers.rb#L600) отклоняет несовпавший HEAD.

Provider не создаёт новые права: нужны signed grant, exact MR/snapshot/HEAD, actual actor, quality/discussion gates. CE capabilities обозначаются `not_applicable_ce`, а не вымышленными успешными EE settings. `reauthentication_required=false` в этом профиле означает отсутствие соответствующего CE service layer в проверенной revision. Ограничения собственной signed policy сохраняются.

`approved` в CE — глобальное наличие согласования; это не approval данного actor и не Merge readiness. Проверяется его ID в `approved_by` и согласованное `user_has_approved`. Прочие approvers не заменяют нужного пользователя.

## Fail-closed и ошибки

Профиль CE выбирается по свежему `/version` от pinned corporate origin, а не по 404 и не по пользовательскому флагу edition. Версия/revision вне известного профиля, отсутствующий/ложный eligibility, конфликт identity/revision или неполный ответ блокируют запись. Доверенная конфигурация администратора как новый источник полномочий не добавлена.

Для EE обязательны настоящие settings/rules. Сохраняются различия: `401 → authentication_failed`, `403 → authorization_failed`, `404 → not_found_unknown_cause`, сетевые/прочие ошибки → `unavailable_unknown_cause`. Wrong URL нельзя отличить от недоступного объекта по одному 404; проверьте URL constructor, independent edition/version и доступ к MR. Никакой такой ответ не преобразуется в ALLOW.

Сохранённые ранние 404 для !6266 — историческое наблюдение при прежнем токене. После подтверждённого отзыва и проверки HTTP fix разрешён только отдельный read-only smoke новой версии; его результат фиксируется отдельно от source audit. Реальные Resolve/Approve этой фазы не выполняются этим документом.

## Свежая проверка hardened candidate

02.11.2026 после замены приоритетного secret подтверждены `/version → 18.11.12 / 592c6ce238b / enterprise=false`, actor83/membership40, actual `/approvals` eligibility=true и пустой approving-user list. Provider выбрал `gitlab-ce-18.11.12`, не опрашивал неподдерживаемые EE settings/rules и вернул `not_applicable_ce`. Все signed policy gates сохранены: !6266 approve/resolve preflight DENY. Это read-only проверка; POST Approve и PUT Resolve не выполнялись.
