# Redmine Task Management

Toolkit is the maintained source of this skill. It works through an already
connected Redmine MCP server; it does not install or configure that server.
Tool schemas, permissions and current project metadata are checked at runtime.

## Install

From the Toolkit repository root:

```bash
bash scripts/install-local.sh --target-home "$HOME" --component redmine-task-management
```

Instructions and references live in `.agents/skills/redmine-task-management/`;
this component owns offline scripts, schema, pinned check dependencies, tests
and operational documentation.

This explicitly installs a symlink at
`~/.agents/skills/redmine-task-management`. The installer does not change MCP
settings, existing skill copies or personal routes. An existing different
file, directory or link at that destination stops installation before writes.
If an older copy remains in another client discovery directory, choose one
active installation before using the new skill; the installer does not remove
or replace the older copy automatically.

## Personal behavior templates

Each user maintains their own YAML templates. They contain project-specific
creation, review and testing rules, including assignees and custom fields.
They are configuration, not packaged Toolkit sources, and must stay outside
this repository and the installed skill symlink.

Both offline tools and the agent use this selection order:

1. An explicitly supplied template directory (`--templates-dir` for scripts).
2. `REDMINE_TASK_TEMPLATES_DIR`, if nonempty.
3. `${XDG_CONFIG_HOME:-$HOME/.config}/ai-agents-toolkit/redmine-task-management/templates/`.

Paths may contain spaces; quote shell arguments. `~` is expanded for directory
arguments and configuration values. The scripts do not fall back to a
`templates/` directory next to `SKILL.md`. Their `root` / `--root` options select
the component directory and its schema in a Toolkit checkout, not personal
configuration; instructions are read from that checkout's `.agents/skills/`.

To prepare the default directory and copy existing templates yourself:

```bash
redmine_templates_dir="${XDG_CONFIG_HOME:-$HOME/.config}/ai-agents-toolkit/redmine-task-management/templates"
mkdir -p "$redmine_templates_dir"
# Replace /absolute/path/to/old/templates with your existing directory.
# -i asks before overwriting a file with the same name.
cp -i /absolute/path/to/old/templates/*.yaml "$redmine_templates_dir/"
```

Alternatively, keep the existing directory and set
`REDMINE_TASK_TEMPLATES_DIR` to its absolute path in the environment used by
the agent. A directory explicitly selected in the current chat takes priority.
Existing `schema_version: 1` templates retain their format and routing rules.
Do not copy personal routes into Git or include them in a commit.

Read-only issue inspection and explicit direct operations such as a status-only
change, comment or time entry do not need a workflow template. Creation and
handoff workflows that depend on personal rules must load those rules first;
a missing directory is a setup problem, not permission to substitute a generic
workflow. A template does not authorize writes by itself.

## Offline checks

Run checks in the Toolkit Docker image; do not install dependencies on the host:

```bash
docker build -t ai-agents-toolkit-checks .
docker run --rm --mount type=bind,src="$PWD",dst=/workspace,readonly \
  ai-agents-toolkit-checks python scripts/check.py redmine-task-management
```

The suite uses synthetic templates and temporary homes. The pinned development
dependencies belong to this component's `requirements-dev.txt`; UER is not its
runtime dependency. No Redmine calls are made.

Validate your personal templates with a separate read-only mount:

```bash
redmine_templates_dir="${XDG_CONFIG_HOME:-$HOME/.config}/ai-agents-toolkit/redmine-task-management/templates"
docker run --rm --network none \
  --mount type=bind,src="$PWD",dst=/workspace,readonly \
  --mount type=bind,src="$redmine_templates_dir",dst=/personal-templates,readonly \
  ai-agents-toolkit-checks \
  python components/redmine-task-management/scripts/validate_templates.py \
  --templates-dir /personal-templates
```

To preview a route, use the same mounts and replace the last command with:

```bash
python components/redmine-task-management/scripts/route_preview.py \
  --templates-dir /personal-templates \
  --project-id PROJECT_ID --source-status 'SOURCE STATUS' --phrase 'YOUR COMMAND'
```

Add `--assignee-is-current` only when that guard is satisfied; use
`--project-name`, `--operation` and `--target-status` where needed. Preview checks
exact phrases and static guards, not live MCP permissions or fuzzy language.
Missing or empty personal templates fail validation and preview. For package-only
validation without any user configuration, pass `--allow-empty` to the validator;
this does not approve a workflow or suppress malformed template errors.

Use the [staging checklist](../../.agents/skills/redmine-task-management/references/staging-checklist.md) before relying on
routes for writes in a new deployment. Offline checks do not establish live
workflow transitions, assignee eligibility or readback behavior.
