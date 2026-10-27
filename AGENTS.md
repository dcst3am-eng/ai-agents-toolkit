# Repository guidance

- Keep universal review methodology in `.agents/skills/uer-review/SKILL.md` and the independent agent role in `.codex/agents/universal-reviewer.toml`; avoid duplicating the method.
- Project adapters belong in reviewed repositories. Do not define a universal adapter schema here until one is approved.
- Run checks in the repository's Docker image: `docker build -t ai-agents-toolkit-checks .` and `docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly ai-agents-toolkit-checks`. Do not install test dependencies on the host.
- Test installer effects in a temporary home. Installing into a real user home is a separate, explicit action.
