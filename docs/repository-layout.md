# Repository ownership and extension

## Ownership

- `.agents/skills/<name>/` is the canonical source of each skill's instructions and local resources. Keep a small skill's scripts, references and tests here.
- `.codex/agents/` contains agent roles. Roles load skills explicitly and do not duplicate their methodology.
- `components/<name>/` owns a substantial executable subsystem: source, dependency pins, contracts, operator scripts, tests, documentation, evaluations and historical patches. A skill does not need an empty component directory.
- Root `scripts/`, `tests/`, `docs/`, `Dockerfile` and `README.md` serve Toolkit installation, verification, contribution and discovery. Domain-specific contracts and dependencies stay with their owner.

UER's methodology stays in `.agents/skills/uer-review/SKILL.md`; its resolver assets remain alongside that entry point. Its Python runtime and GitLab operator live in `components/uer`. Project adapters remain in reviewed repositories. Do not extract shared libraries until another component actually needs the same behavior.

## Adding a skill or component

1. Add `.agents/skills/<name>/SKILL.md` and only the resources it needs. Add a role under `.codex/agents/` only if a separate role is required.
2. For an executable subsystem, create `components/<name>/` with its source, tests and pinned dependencies. Prefer `src/` for Python packages; do not add domain packages to the repository root.
3. Register its installable sources and destinations in the explicit component selection in `scripts/install-local.sh`. Keep complete preflight, conflict preservation and idempotency. Register owned tests and required import paths in `scripts/check.py`; each group runs in a separate process. This small explicit list is intentional, not a plugin framework.
4. If checks require additional dependencies, keep their pins with the component and add their installation to the Docker checks image. Do not install test dependencies on the host.
5. Add the component to the root catalog and document its setup and commands with its owner. Distinguish current usage from dated evaluation and integration evidence.
6. Test installation in temporary homes and run the component's checks and the aggregate Docker command. Verify that selecting an unrelated skill does not require the new component's sources or dependencies.

## Compatibility of the UER move

Skill and role source paths and their installed symlink targets are unchanged. Python package names, contracts, dependency pin bytes and the runtime marker hash are unchanged. Imports now require `components/uer/src` on `PYTHONPATH`; the check runner supplies this only to UER checks. Operator commands live in `components/uer/scripts/` and prepare their own import paths independently of the caller's working directory.

Root `uer_*`, `contracts/`, `evals/`, `patches/`, `requirements-resolver.txt` and `scripts/uer_*.py` have moved under the UER component. Update separately saved operator commands to the new paths. The refactor does not edit user-home links, private operator files, policies, credentials or external MCP configuration.
