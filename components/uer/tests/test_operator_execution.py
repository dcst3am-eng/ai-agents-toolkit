"""Verify parent composition, local recovery and code-only GitLab writes."""
import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from scripts.uer_operator_publication import execute_plan
from test_publication import Gateway, PATCH, publication_finding
from test_review_state import sample
from test_gitlab_review_context import context
from uer_publication import PublicationPlanner
from uer_state.validation import validate_state


class PilotMcp(Gateway):
    def __init__(self):
        source = context()
        source['mr_iid'] = 6249
        source['diff']['files'] = [{'old_path': 'resources/agro/app/A.vue',
                                   'new_path': 'resources/agro/app/A.vue',
                                   'collapsed': False, 'too_large': False}]
        super().__init__(source)
        self.notes = []

    def call(self, name, args):
        if name == 'get_mr_details':
            value = {'state': 'opened', 'target_branch': 'iss_master_rev',
                     'project_id': 388, 'iid': 6249,
                     'references': {'full': 'team/app!6249'},
                     'web_url': 'https://gitlab.example.test/team/app/-/merge_requests/6249'}
        elif name == 'get_gitlab_write_context':
            version = self.source['diff_version']
            value = {'source': 'gitlab-api', 'checked_at': datetime.now(timezone.utc).isoformat(),
                     'project_id': 388, 'mr_iid': 6249, 'user': self.get_current_user(),
                     'membership': self.get_project_membership(388, 83),
                     'revision': {'project_id': 388, 'mr_iid': 6249,
                         'base_sha': version['base_sha'], 'start_sha': version['target_sha'],
                         'head_sha': self.source['current']['mr_head_sha'],
                         'target_branch_head_sha': self.source['current']['target_head_sha'],
                         'diff_version_id': version['id']}}
        elif name == 'get_mr_review_context':
            value = self.get_review_context(388, 6249)
        elif name == 'get_mr_diff_version_file':
            value = self.get_diff_version_file(388, 6249, args['diffVersionId'], args['oldPath'], args['newPath'])
        elif name == 'get_mr_notes_page':
            value = {'project_id': 388, 'mr_iid': 6249, 'page': args['page'],
                     'notes': self.notes, 'next_page': None, 'complete': True}
        elif name == 'get_mr_note':
            value = next(n for n in self.notes if n['id'] == args['noteId'])
        elif name == 'create_mr_internal_note':
            value = {'id': 1000 + len(self.notes), 'body': args['body'], 'internal': True,
                     'project_id': 388, 'noteable_iid': 6249, 'noteable_type': 'MergeRequest',
                     'author': self.get_current_user(), 'system': False, 'imported': False,
                     'created_at': '2026-10-29T11:00:00Z', 'updated_at': '2026-10-29T11:00:00Z'}
            self.notes.append(copy.deepcopy(value))
        elif name == 'create_mr_inline_discussion':
            value = self.create_inline_discussion(388, 6249, args['body'], args['position'], args['expectedRevision'])
        elif name == 'get_mr_discussion':
            value = self.get_discussion(388, 6249, args['discussionId'])
        else:
            raise AssertionError('unexpected tool: ' + name)
        return {'content': [{'type': 'text', 'text': json.dumps(value)}]}


class OperatorExecutionTests(unittest.TestCase):
    def setUp(self):
        self.api = PilotMcp()
        self.state = sample()
        self.state.update(mr_iid=6249, findings=[publication_finding(1)])
        self.state['findings'][0]['location']['line'] = 2
        self.state['verdict']['engineering'] = 'Changes required'
        proposal = {'finding_id': 'F-0001', 'side': 'new', 'line': 2,
                    'old_path': 'resources/agro/app/A.vue', 'new_path': 'resources/agro/app/A.vue'}
        self.plan = PublicationPlanner().plan(validate_state(self.state), self.api.source,
            {('resources/agro/app/A.vue', 'resources/agro/app/A.vue'): PATCH}, [proposal])
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def run_pilot(self):
        with redirect_stdout(io.StringIO()):
            return execute_plan(self.plan, self.state,
                selected=(self.plan['items'][0]['fingerprint'],), issuer='operator-denis',
                actor_id=83, state_key=b's' * 32, publisher_key=b'p' * 32,
                grant_store=Path(self.temp.name), read_call=self.api.call,
                state_write_call=self.api.call, publisher_write_call=self.api.call,
                state_root=Path(self.temp.name) / 'state')

    def test_publish_recover_and_idempotent_rerun(self):
        first = self.run_pilot()
        self.assertEqual(first['publication'][0]['status'], 'PUBLISHED')
        self.assertEqual(first['recovery_status'], 'READY')
        self.assertEqual((len(self.api.notes), self.api.posts), (0, 1))
        second = self.run_pilot()
        self.assertEqual(second['publication'][0]['status'], 'ALREADY_PUBLISHED')
        self.assertEqual((len(self.api.notes), self.api.posts), (0, 1))

    def test_stale_revision_or_unmarked_duplicate_stops_before_any_post(self):
        self.api.source['current']['mr_head_sha'] = 'f' * 40
        with self.assertRaises(ValueError):
            self.run_pilot()
        self.api.source['current']['mr_head_sha'] = self.plan['git_snapshot']['head_sha']
        self.api.discussions = [{'id': 'existing', 'notes': [{'id': 999,
            'body': self.plan['items'][0]['body'], 'author': {'id': 83}}]}]
        with self.assertRaises(ValueError):
            self.run_pilot()
        self.assertEqual((len(self.api.notes), self.api.posts), (0, 0))
