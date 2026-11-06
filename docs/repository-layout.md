# Repository ownership and extension

## Ownership

- `.agents/skills/<skill>/` contains only `SKILL.md` and `references/` for the agent. It is the canonical instruction source and installation/discovery entry point.
- `.codex/agents/` contains agent roles. Roles load skills explicitly and do not duplicate their methodology.
- `components/<component>/` owns executable code, scripts, schemas/contracts, pinned dependencies, tests/fixtures and operational documentation. The same rule applies regardless of a skill's size. An instruction-only skill needs no empty component.
- Root `scripts/`, `tests/`, `docs/`, `Dockerfile` and `README.md` serve shared Toolkit installation, verification, contribution and discovery. Domain-specific assets stay with their component.

| Skill | Technical owner |
| --- | --- |
| `.agents/skills/uer-review/` | `components/uer/` |
| `.agents/skills/git-change-management/` | `components/git-change-management/` |
| `.agents/skills/redmine-task-management/` | `components/redmine-task-management/` |
| `.agents/skills/engineering-workflow/` | `components/engineering-workflow/` (tests, evaluations and operational docs; no runtime) |

UER's methodology stays in `.agents/skills/uer-review/SKILL.md`. Resolver, runtime preparation, operator scripts, contracts, Python packages, tests, evaluations and historical patches belong to its component. Project adapters remain in reviewed repositories. Do not extract shared libraries until another component actually needs the same behavior.

Redmine's personal YAML behavior templates belong outside the repository and installed symlink. The component README defines their location and migration. Toolkit tests use synthetic data and temporary homes; they do not load personal routes or contact Redmine.

## Locating component resources after installation

The installer creates absolute symlinks to canonical skill directories and a
regular copy of each selected agent profile. A hidden
`.codex/agents/.<profile-filename>.toolkit-baseline` stores the last installed
profile bytes; it is update state, not a second discoverable `.toml` role. Reruns
migrate a known link or adopt an identical manual copy, refresh an unchanged
managed copy, and reject locally edited or unmanaged differing profiles. Keep the
receipt with the installation and reconcile edits before retrying a conflict.

Skills locate their component from the Toolkit root, three parents above their **real** skill directory. Resolve the installed symlink before traversing parents. Keep the complete checkout available: copying only `.agents/skills/` does not include the component tools.

Component scripts locate their own assets from `__file__` or their physical shell-script directory. Their operation must not depend on the caller's working directory. The shared check runner supplies component-specific import paths only to that group's process.

## Adding a skill or component

1. Add `.agents/skills/<skill>/SKILL.md` and only the agent-facing references it needs. Add a role under `.codex/agents/` only when a separate role is required.
2. Put technical resources in `components/<component>/`, including a small skill's helper scripts and tests. Prefer `src/` for Python packages. Do not add domain packages to the repository root or executable forwarding scripts to the skill directory.
3. Register installable instruction/role sources and destinations in `scripts/install-local.sh`. Keep complete preflight, conflict preservation and idempotency. Installation must not modify private configuration or require unrelated components.
4. Register owned tests and required import paths in `scripts/check.py`; each group runs in a separate process. This explicit list is intentional, not a plugin framework.
5. Keep additional dependency pins in the owning component and install them in the Docker checks image. Do not install test dependencies on the host.
6. Add the component to the root catalog. Document setup and current commands with its owner; keep agent methodology in its skill/references. Distinguish current usage from dated evaluation evidence.
7. Test installation in temporary homes, component entry points from unrelated working directories, and the aggregate Docker command. Verify that selecting an unrelated skill does not require the new component's sources or dependencies.

## Compatibility of the resource moves

Skill and role source paths and installed symlink targets remain unchanged. Runtime/dependency pins, UER marker hashes, Python package names, CLI arguments and personal-template format are preserved. This refactor does not edit user-home links, private operator files, policies, credentials or external MCP configuration.

Current helper paths are `components/uer/scripts/{run-resolver.sh,runtime.py,adapter_policy.py}`, `components/git-change-management/scripts/preflight.py` and `components/redmine-task-management/scripts/{validate_templates.py,route_preview.py}`. The adapter schema is `components/uer/contracts/adapter-v1.schema.json`; Redmine's schema is in its component's `schemas/`. Previously saved `.agents/skills/*/scripts/` commands must use the new paths; no forwarding helpers remain in discoverable skill directories.

Earlier root `uer_*`, `contracts/`, `evals/`, `patches/`, `requirements-resolver.txt` and `scripts/uer_*.py` already moved under the UER component. Dated UER evaluations and historical patches retain their original commands as evidence of the version evaluated; use component READMEs for current operation.
