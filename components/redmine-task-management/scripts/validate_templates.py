#!/usr/bin/env python3
"""Static lint and deterministic route selection for Redmine YAML templates.

No MCP/network calls. No actions on production Redmine. Dev dependencies are
PyYAML and jsonschema; see requirements-dev.txt.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / 'schemas' / 'action-template-v1.schema.json'
SUPPORTED_ACTIONS = {'create_issue', 'update_issue', 'upload', 'log_time', 'edit_time'}
INPUT_PATTERN = re.compile(r'\$input\.([a-z][a-z0-9_]*)')
RESULT_PATTERN = re.compile(r'\$result\.([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)')
FRONTMATTER_PATTERN = re.compile(r'\A---\n(.*?)\n---\n', re.S)
ID_PATTERN = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')


def resolve_templates_directory(explicit: Path | None = None) -> Path:
    """Keep per-user routes separate from the shared installed skill source."""
    configured = explicit or os.environ.get('REDMINE_TASK_TEMPLATES_DIR')
    if configured:
        return Path(configured).expanduser().resolve()
    config_home = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return (config_home.expanduser() / 'ai-agents-toolkit/redmine-task-management/templates').resolve()


@dataclass(frozen=True)
class Template:
    filename: str
    data: dict[str, Any]

    @property
    def operation(self) -> str:
        return self.data.get('operation', 'transition')


def normalize(text: str) -> str:
    return ' '.join(text.casefold().split())


def _iter_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _iter_strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _iter_strings(v)


def load_templates(folder: Path) -> tuple[list[Template], list[str]]:
    templates: list[Template] = []
    errors: list[str] = []
    for file in sorted(folder.glob('*.yaml')):
        try:
            content = yaml.safe_load(file.read_text(encoding='utf-8'))
        except (OSError, yaml.YAMLError) as exc:
            errors.append(f'{file.name}: invalid YAML: {exc}')
            continue
        if not isinstance(content, dict):
            errors.append(f'{file.name}: expected a YAML object')
            continue
        templates.append(Template(file.name, content))
    return templates, errors


def validate_template(template: Template, schema: dict[str, Any]) -> list[str]:
    data = template.data
    # Accept legacy transition templates with missing `operation` only for
    # backwards compatibility; all published v1.1 templates set it explicitly.
    normalized_data = copy.deepcopy(data)
    if 'operation' not in normalized_data:
        normalized_data['operation'] = 'transition'
    errors: list[str] = []
    validator = Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(normalized_data), key=lambda e: str(e.path)):
        path = '/'.join(str(part) for part in err.absolute_path) or '<root>'
        errors.append(f'{template.filename}: schema {path}: {err.message}')
    if errors:
        return errors

    op = normalized_data['operation']
    steps = data['steps']
    scope = data['scope']
    inputs = data.get('inputs', [])
    input_names = [entry['name'] for entry in inputs]
    if len(input_names) != len(set(input_names)):
        errors.append(f'{template.filename}: duplicate input names')
    if len({normalize(p) for p in data['phrases']}) != len(data['phrases']):
        errors.append(f'{template.filename}: phrases differ only by case or whitespace')
    if op == 'transition':
        if not scope.get('source_status'):
            errors.append(f'{template.filename}: transition requires scope.source_status')
        if data['stop_after'] != 'handoff':
            errors.append(f'{template.filename}: transition stop_after must be handoff')
    elif op in ('create_task', 'create_bug'):
        if data.get('generic_process'):
            errors.append(f'{template.filename}: creation route cannot use generic_process')
        if scope.get('source_status'):
            errors.append(f'{template.filename}: creation cannot have scope.source_status')
        if data['stop_after'] != 'creation':
            errors.append(f'{template.filename}: creation stop_after must be creation')
    elif op == 'workflow':
        if data.get('generic_process'):
            errors.append(f'{template.filename}: generic_process requires a transition route')
        if data['stop_after'] != 'operation':
            errors.append(f'{template.filename}: generic workflow stop_after must be operation')
    for i, step in enumerate(steps):
        action = step['action']
        if action not in SUPPORTED_ACTIONS:
            errors.append(f'{template.filename}: step {i} has unsupported action {action!r}')
        if action == 'update_issue' and step.get('issue') != 'current':
            errors.append(f'{template.filename}: step {i} requires issue: current')
        if action == 'create_issue' and step.get('target') != 'project':
            errors.append(f'{template.filename}: step {i} requires target: project')
    if op == 'transition':
        # A route may attach a file or log previously authorized time before
        # the final transfer. Never allow an action *after* handoff.
        if steps[-1]['action'] != 'update_issue' or not isinstance(steps[-1]['set'].get('status'), str):
            errors.append(f'{template.filename}: transition requires final update_issue with status')
        if any(step['action'] in ('create_issue', 'update_issue') for step in steps[:-1]):
            errors.append(f'{template.filename}: nonfinal transition steps cannot create or update issues')
    if op in ('create_task', 'create_bug'):
        # Pre-create uploads are allowed; issue creation is the final write.
        if steps[-1]['action'] != 'create_issue' or any(step['action'] != 'upload' for step in steps[:-1]):
            errors.append(f'{template.filename}: creation requires optional uploads then a final create_issue')
        if steps[-1]['action'] == 'create_issue':
            assigned = steps[-1]['set'].get('assignee', {})
            if not isinstance(assigned, dict):
                errors.append(f'{template.filename}: assignee in creation must be an object')

    for step in steps:
        assign = step['set'].get('assignee')
        if isinstance(assign, dict) and assign.get('source') == 'user_required':
            matches = [i for i in inputs if i['name'] == 'assignee']
            if not matches or matches[0]['resolution'] != 'member' or not matches[0]['required']:
                errors.append(f'{template.filename}: user_required assignee must declare required member input')
        if isinstance(assign, dict) and 'priority' in assign:
            priorities = assign['priority']
            if not isinstance(priorities, list) or not priorities:
                errors.append(f'{template.filename}: empty assignee priority list')
            else:
                names = [p.get('display_name') if isinstance(p, dict) else None for p in priorities]
                if not all(isinstance(name, str) and name.strip() for name in names):
                    errors.append(f'{template.filename}: malformed assignee priority display_name')
                elif len({normalize(n) for n in names}) != len(names):
                    errors.append(f'{template.filename}: duplicate priority display name')

    # Source placeholders in any nested data must refer to explicitly declared inputs.
    input_name_set = set(input_names)
    verified_results: dict[str, set[str]] = {}
    for key in ('inputs', 'preflight', 'scope'):
        for s in _iter_strings(data.get(key, [])):
            for name in INPUT_PATTERN.findall(s):
                if name not in input_name_set:
                    errors.append(f'{template.filename}: unknown $input.{name} in {key}')
    for i, step in enumerate(steps):
        for s in _iter_strings(step):
            for name in INPUT_PATTERN.findall(s):
                if name not in input_name_set:
                    errors.append(f'{template.filename}: unknown $input.{name} in step {i}')
            for name, field in RESULT_PATTERN.findall(s):
                if name not in verified_results:
                    errors.append(f'{template.filename}: unresolved prior $result.{name}.{field} in step {i}')
                elif field not in verified_results[name]:
                    errors.append(f'{template.filename}: unverified prior $result.{name}.{field} in step {i}')
        if 'save_as' in step:
            if step['save_as'] in verified_results:
                errors.append(f'{template.filename}: duplicate save_as {step["save_as"]}')
            verified_results[step['save_as']] = set(step['verify'])

    return errors


def _overlap(a: Template, b: Template) -> bool:
    if a.operation != b.operation:
        return False
    a_scope = a.data['scope']
    b_scope = b.data['scope']
    if set(a_scope['project_ids']).isdisjoint(b_scope['project_ids']):
        return False
    if a_scope.get('source_status') != b_scope.get('source_status'):
        return False
    a_name = a_scope.get('project_name')
    b_name = b_scope.get('project_name')
    if a_name and b_name and normalize(a_name) != normalize(b_name):
        return False
    # One-project routes are explicitly preferred to shared routes.
    if (len(a_scope['project_ids']) == 1) != (len(b_scope['project_ids']) == 1):
        return False
    # A route restricted to current user's issues has no guaranteed
    # intersection with a route that lacks that guard? It *can* intersect.
    a_phrases = {normalize(p) for p in a.data['phrases']}
    b_phrases = {normalize(p) for p in b.data['phrases']}
    return bool(a_phrases & b_phrases)


def validate_directory(
    root: Path, templates_dir: Path | None = None, *, allow_empty: bool = True,
) -> list[str]:
    """Check shared assets and, only when supplied, a personal template directory."""
    errors: list[str] = []
    schema_path = root / 'schemas' / 'action-template-v1.schema.json'
    try:
        schema = json.loads(schema_path.read_text(encoding='utf-8'))
        Draft202012Validator.check_schema(schema)
    except Exception as exc:
        return [f'schema invalid/unreadable: {exc}']

    skill_dir = root.resolve().parents[1] / '.agents/skills/redmine-task-management'
    skill = skill_dir / 'SKILL.md'
    try:
        text = skill.read_text(encoding='utf-8')
        match = FRONTMATTER_PATTERN.match(text)
        if not match:
            errors.append('SKILL.md: missing valid frontmatter block')
        else:
            meta = yaml.safe_load(match.group(1))
            if not isinstance(meta, dict):
                errors.append('SKILL.md: frontmatter must be a mapping')
            else:
                name = meta.get('name')
                description = meta.get('description')
                if not isinstance(name, str) or not ID_PATTERN.fullmatch(name) or len(name) > 64:
                    errors.append('SKILL.md: invalid name')
                if not isinstance(description, str) or not (1 <= len(description) <= 1024):
                    errors.append('SKILL.md: description length out of bounds')
            for link in re.findall(r'\]\((references/[^)]+|templates/[^)]+)\)', text):
                if not (skill_dir / link).is_file():
                    errors.append(f'SKILL.md: broken link {link}')
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f'SKILL.md: {exc}')

    templates, load_errors = load_templates(templates_dir) if templates_dir is not None else ([], [])
    errors += load_errors
    if not allow_empty and not templates and not load_errors:
        errors.append(f'{templates_dir}: no YAML templates found; configure personal routes before previewing a workflow')
    seen_ids: dict[str, str] = {}
    for template in templates:
        errors += validate_template(template, schema)
        workflow_id = template.data.get('id')
        if isinstance(workflow_id, str):
            previous = seen_ids.get(workflow_id)
            if previous:
                errors.append(f'{template.filename}: duplicate id {workflow_id!r} in {previous}')
            else:
                seen_ids[workflow_id] = template.filename

    # Collision checks apply only to structurally valid templates.
    if not errors:
        for i, first in enumerate(templates):
            for second in templates[i + 1:]:
                if _overlap(first, second):
                    errors.append(f'{first.filename} / {second.filename}: ambiguous exact-phrase route collision at equal project specificity')
    return errors


def choose_route(
    templates: list[Template],
    *,
    project_id: int,
    source_status: str | None,
    phrase: str,
    assignee_is_current: bool,
    project_name: str | None = None,
    operation: str | None = None,
    target_status: str | None = None,
) -> Template | None:
    """Preview exact phrases and scopes; live Redmine checks are not possible."""
    candidates: list[tuple[int, Template]] = []
    for template in templates:
        data = template.data
        if operation and template.operation != operation:
            continue
        scope = data['scope']
        if project_id not in scope['project_ids']:
            continue
        if scope.get('project_name') and (
            project_name is None or normalize(scope['project_name']) != normalize(project_name)
        ):
            continue
        if scope.get('assigned_to') == 'current_user' and not assignee_is_current:
            continue
        if template.operation == 'transition':
            if source_status is None or normalize(scope['source_status']) != normalize(source_status):
                continue
            if target_status and normalize(data['steps'][-1]['set']['status']) != normalize(target_status):
                continue
        if normalize(phrase) not in {normalize(p) for p in data['phrases']}:
            continue
        candidates.append((1 if len(scope['project_ids']) == 1 else 0, template))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    best_score = candidates[0][0]
    best = [candidate for score, candidate in candidates if score == best_score]
    if len(best) > 1:
        raise ValueError('ambiguous exact route: ' + ', '.join(v.data['id'] for v in best))
    return best[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', nargs='?', type=Path, default=ROOT, help='Redmine component folder in a Toolkit checkout')
    parser.add_argument('--templates-dir', type=Path, help='personal YAML directory; overrides environment and user configuration')
    parser.add_argument('--allow-empty', action='store_true', help='check the skill package without configured personal routes')
    args = parser.parse_args()
    templates_dir = resolve_templates_directory(args.templates_dir)
    errors = validate_directory(args.root, templates_dir, allow_empty=args.allow_empty)
    if errors:
        for error in errors:
            print('ERROR:', error)
        print(f'FAIL: {len(errors)} issue(s)')
        return 1
    templates, _ = load_templates(templates_dir)
    print(f'PASS: {len(templates)} personal workflow templates; frontmatter, schema, inputs, references, exact-phrase collisions checked')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
