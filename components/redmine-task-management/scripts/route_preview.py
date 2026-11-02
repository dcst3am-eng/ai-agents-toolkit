#!/usr/bin/env python3
"""Dry-run route preview: reads local YAML, never connects to Redmine MCP."""

from __future__ import annotations

import argparse
from pathlib import Path

from validate_templates import ROOT, choose_route, load_templates, resolve_templates_directory, validate_directory


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-id', type=int, required=True)
    parser.add_argument('--project-name', type=str)
    parser.add_argument('--source-status', type=str)
    parser.add_argument('--phrase', type=str, required=True)
    parser.add_argument('--operation', choices=['transition', 'create_task', 'create_bug', 'workflow'])
    parser.add_argument('--target-status', type=str)
    parser.add_argument('--assignee-is-current', action='store_true')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--templates-dir', type=Path, help='personal YAML directory; overrides environment and user configuration')
    args = parser.parse_args()

    templates_dir = resolve_templates_directory(args.templates_dir)
    errors = validate_directory(args.root, templates_dir, allow_empty=False)
    if errors:
        for err in errors:
            print('ERROR:', err)
        return 2
    templates, _ = load_templates(templates_dir)
    try:
        route = choose_route(
            templates,
            project_id=args.project_id,
            project_name=args.project_name,
            source_status=args.source_status,
            phrase=args.phrase,
            operation=args.operation,
            target_status=args.target_status,
            assignee_is_current=args.assignee_is_current,
        )
    except ValueError as err:
        print(f'AMBIGUOUS: {err}')
        return 3
    if route is None:
        print('NO MATCH — explicit direct action or user clarification required')
        return 1
    print('MATCH:', route.data['id'])
    print('FILE:', route.filename)
    print('OPERATION:', route.operation)
    print('STOP AFTER:', route.data['stop_after'])
    print('NOTE: file routing only; no live permissions or tool capability checks')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
