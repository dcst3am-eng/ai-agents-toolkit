"""Offline MCP fixture; never connects to GitLab or reads credentials."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datetime import datetime, timezone
import test_hybrid_policy as hybrid
from uer_state.codec import encode_note
h = hybrid.HybridTests(); h.setUp()
notes = []
def note(body):
    value = {'id': len(notes)+1, 'project_id': 388, 'noteable_iid': 6236,
             'noteable_type': 'MergeRequest', 'author': h.gateway.get_current_user(),
             'internal': True, 'system': False, 'imported': False, 'body': body,
             'created_at': '2026-10-29T09:00:00Z', 'updated_at': '2026-10-29T09:00:00Z'}
    notes.append(value); return value
note(encode_note(h.fixture.state))
tools = {'get_mr_details', 'get_gitlab_write_context', 'get_mr_review_context', 'get_mr_diff_version_file',
         'get_mr_discussion', 'get_mr_notes_page', 'get_mr_note', 'get_mr_approval_context',
         'create_mr_internal_note', 'create_mr_inline_discussion',
         'create_mr_discussion_reply', 'resolve_mr_discussion', 'approve_mr_revision_checked',
         'list_mr_pipelines', 'list_pipeline_jobs', 'get_job_trace'}
if os.environ.get('UER_TEST_UNKNOWN_TOOL'):
    tools.add('unrecognized_tool')
fail_identity_once = os.environ.get('UER_TEST_FAIL_IDENTITY_ONCE') == '1'
checking_second_finding = False
def call(name, a):
    if name == 'get_mr_details':
        return {'project_id': 388, 'iid': 6236,
                'references': {'full': 'team/app!6236'},
                'web_url': 'https://gitlab.example.test/team/app/-/merge_requests/6236'}
    if name == 'get_gitlab_write_context':
        return {'source': 'gitlab-api', 'checked_at': datetime.now(timezone.utc).isoformat(),
                'project_id': 388, 'mr_iid': 6236, 'user': h.gateway.get_current_user(),
                'membership': h.gateway.get_project_membership(388, 83),
                'revision': h.gateway.get_mr_snapshot(388, 6236)}
    if name == 'get_mr_review_context': return h.gateway.get_review_context(388, 6236)
    if name == 'get_mr_diff_version_file':
        return h.gateway.get_diff_version_file(388, 6236, a['diffVersionId'], a['oldPath'], a['newPath'])
    if name == 'get_mr_discussion': return h.gateway.get_discussion(388, 6236, a['discussionId'])
    if name == 'get_mr_notes_page':
        return {'project_id': 388, 'mr_iid': 6236, 'page': 1, 'notes': notes, 'next_page': None, 'complete': True}
    if name == 'get_mr_note': return next(n for n in notes if n['id'] == a['noteId'])
    if name == 'create_mr_internal_note': raise AssertionError('State notes must never be written')
    if name == 'create_mr_inline_discussion':
        return h.gateway.create_inline_discussion(388, 6236, a['body'], a['position'], a['expectedRevision'])
    raise ValueError(name)
for raw in sys.stdin:
    request = json.loads(raw)
    if 'id' not in request: continue
    try:
        if request['method'] == 'initialize': result = {'protocolVersion': '2025-03-26', 'capabilities': {}, 'serverInfo': {'name': 'offline-fixture', 'version': '1'}}
        elif request['method'] == 'tools/list': result = {'tools': [{'name': n} for n in tools]}
        else:
            name = request['params']['name']
            if name == 'get_mr_diff_version_file' and h.gateway.posts == 1:
                checking_second_finding = True
            if name == 'get_gitlab_write_context' and checking_second_finding and fail_identity_once:
                fail_identity_once = False
                result = {'isError': True, 'content': [{'type': 'text', 'text': 'Error: identity unavailable'}]}
            else:
                value = call(name, request['params']['arguments'])
                result = {'content': [{'type': 'text', 'text': json.dumps(value)}]}
        print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
    except Exception as exc:
        print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'error': {'code': -32000, 'message': str(exc)}}), flush=True)
