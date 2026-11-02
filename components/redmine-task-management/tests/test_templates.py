"""Offline tests with synthetic projects and people; no Redmine connection."""

from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT.parents[1] / '.agents/skills/redmine-task-management'
sys.path.insert(0, str(ROOT / 'scripts'))

from validate_templates import Template, choose_route, load_templates, validate_directory, validate_template  # noqa: E402

SCHEMA = json.loads((ROOT / 'schemas' / 'action-template-v1.schema.json').read_text(encoding='utf-8'))


def transition(*, name='shared-test', projects=None, source='In progress',
               target='In testing', phrase='send to testing', assignee=True):
    scope = {'project_ids': projects or [101, 102], 'source_status': source}
    if assignee:
        scope['assigned_to'] = 'current_user'
    return Template(f'{name}.yaml', {
        'schema_version': 1, 'id': name, 'operation': 'transition',
        'phrases': [phrase], 'scope': scope,
        'inputs': [{'name': 'assignee', 'resolution': 'member',
                    'source': 'user_required', 'required': True}],
        'steps': [{'action': 'update_issue', 'issue': 'current',
                   'set': {'status': target, 'assignee': {'source': 'user_required'}},
                   'verify': ['status', 'assignee']}],
        'stop_after': 'handoff',
    })


def creation():
    return Template('create-task.yaml', {
        'schema_version': 1, 'id': 'create-task', 'operation': 'create_task',
        'phrases': ['create task'],
        'scope': {'project_ids': [101], 'project_name': 'Example Project'},
        'inputs': [{'name': 'title', 'resolution': 'text',
                    'source': 'user_required', 'required': True}],
        'steps': [{'action': 'create_issue', 'target': 'project',
                   'set': {'subject': '$input.title'},
                   'verify': ['project', 'subject']}],
        'stop_after': 'creation',
    })


class TestTemplateValidation(unittest.TestCase):
    def test_public_checkout_without_private_templates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'components/redmine-task-management'
            root.mkdir(parents=True)
            skill = Path(temporary) / '.agents/skills/redmine-task-management'
            skill.mkdir(parents=True)
            shutil.copy2(SKILL / 'SKILL.md', skill / 'SKILL.md')
            shutil.copytree(SKILL / 'references', skill / 'references')
            shutil.copytree(ROOT / 'schemas', root / 'schemas')
            self.assertEqual(([], []), load_templates(root / 'templates'))
            self.assertEqual([], validate_directory(root))

    def test_synthetic_and_package_files_validate(self):
        for template in (transition(), creation()):
            self.assertEqual([], validate_template(template, SCHEMA))
        self.assertEqual([], validate_directory(ROOT))

    def test_rejects_invalid_version_action_and_preflight(self):
        for change in ('version', 'action', 'preflight'):
            data = copy.deepcopy(transition().data)
            if change == 'version':
                data['schema_version'] = 7
            elif change == 'action':
                data['steps'][0]['action'] = 'delete_issue'
            else:
                data['preflight'] = [{'check': 'unknown_check'}]
            self.assertTrue(validate_template(Template('broken.yaml', data), SCHEMA))

    def test_rejects_unknown_input_and_missing_assignee(self):
        data = copy.deepcopy(creation().data)
        data['steps'][0]['set']['subject'] = '$input.unknown'
        self.assertIn('unknown $input.unknown', ' '.join(validate_template(Template('broken.yaml', data), SCHEMA)))
        data = copy.deepcopy(transition().data)
        data.pop('inputs')
        self.assertIn('user_required assignee', ' '.join(validate_template(Template('broken.yaml', data), SCHEMA)))

    def test_rejects_duplicate_priority_name(self):
        data = copy.deepcopy(transition().data)
        data['steps'][0]['set']['assignee'] = {'priority': [
            {'display_name': 'Example Person'}, {'display_name': ' Example  Person '},
        ]}
        self.assertIn('duplicate priority display name', ' '.join(validate_template(Template('broken.yaml', data), SCHEMA)))

    def test_upload_result_requires_verified_field(self):
        data = copy.deepcopy(creation().data)
        data['inputs'].append({'name': 'file', 'resolution': 'file',
                               'source': 'user_required', 'required': True})
        data['steps'].insert(0, {'action': 'upload', 'target': 'project',
                                 'set': {'file': '$input.file'},
                                 'save_as': 'ticket', 'verify': ['upload_id']})
        data['steps'][-1]['set']['uploads'] = '$result.ticket.upload_id'
        self.assertEqual([], validate_template(Template('upload.yaml', data), SCHEMA))
        data['steps'][-1]['set']['uploads'] = '$result.ticket.id'
        self.assertIn('unverified prior $result.ticket.id', ' '.join(validate_template(Template('broken.yaml', data), SCHEMA)))
        data['steps'][-1]['set']['uploads'] = '$result.missing.upload_id'
        self.assertIn('unresolved prior $result.missing.upload_id', ' '.join(validate_template(Template('broken.yaml', data), SCHEMA)))

    def test_transition_end_and_legacy_operation(self):
        data = copy.deepcopy(transition().data)
        data['steps'].append(copy.deepcopy(data['steps'][0]))
        self.assertIn('nonfinal transition steps', ' '.join(validate_template(Template('broken.yaml', data), SCHEMA)))
        data = copy.deepcopy(transition().data)
        data.pop('operation')
        self.assertEqual([], validate_template(Template('legacy.yaml', data), SCHEMA))


class TestRouteSelection(unittest.TestCase):
    def test_specific_route_wins(self):
        specific = transition(name='specific-test', projects=[101])
        self.assertIs(specific, choose_route([transition(), specific],
            project_id=101, source_status='In progress', phrase='send to testing',
            assignee_is_current=True))

    def test_scope_and_destination_mismatches(self):
        args = {'project_id': 101, 'source_status': 'In progress',
                'phrase': 'send to testing', 'assignee_is_current': True}
        for changed in ({'source_status': 'Code review'},
                        {'assignee_is_current': False},
                        {'target_status': 'Code review'},
                        {'phrase': 'send to review'}):
            self.assertIsNone(choose_route([transition()], **{**args, **changed}))

    def test_creation_requires_project_name(self):
        route = creation()
        args = {'project_id': 101, 'source_status': None, 'phrase': 'create task',
                'assignee_is_current': False, 'operation': 'create_task'}
        self.assertIsNone(choose_route([route], **args))
        self.assertIs(route, choose_route([route], **{**args, 'project_name': 'Example Project'}))

    def test_multistep_transition_uses_final_status(self):
        data = copy.deepcopy(transition().data)
        data['inputs'].append({'name': 'file', 'resolution': 'file',
                               'source': 'user_required', 'required': True})
        data['steps'].insert(0, {'action': 'upload', 'target': 'project',
                                 'set': {'file': '$input.file'},
                                 'save_as': 'ticket', 'verify': ['upload_id']})
        route = Template('multi.yaml', data)
        self.assertEqual([], validate_template(route, SCHEMA))
        self.assertIs(route, choose_route([route], project_id=101,
            source_status='In progress', phrase='send to testing',
            assignee_is_current=True, target_status='In testing'))

    def test_time_only_route_has_no_status_guard(self):
        route = Template('time.yaml', {
            'schema_version': 1, 'id': 'log-time', 'operation': 'workflow',
            'phrases': ['log time'], 'scope': {'project_ids': [101]},
            'inputs': [{'name': 'hours', 'resolution': 'hours',
                        'source': 'user_required', 'required': True}],
            'steps': [{'action': 'log_time', 'issue': 'current',
                       'set': {'hours': '$input.hours'},
                       'verify': ['time_entry_id', 'hours']}],
            'stop_after': 'operation',
        })
        self.assertEqual([], validate_template(route, SCHEMA))
        self.assertIs(route, choose_route([route], project_id=101,
            source_status='In progress', phrase='log time',
            assignee_is_current=False, operation='workflow'))

    def test_equal_specificity_is_ambiguous(self):
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            choose_route([transition(), transition(name='second')],
                project_id=101, source_status='In progress',
                phrase='send to testing', assignee_is_current=True)


if __name__ == '__main__':
    unittest.main()
