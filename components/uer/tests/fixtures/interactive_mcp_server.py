"""Offline MCP fixture; never connects to GitLab or reads credentials."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datetime import datetime, timezone
import test_hybrid_policy as hybrid
from test_incremental_paging import pages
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
if os.environ.get('UER_TEST_MR_MANAGEMENT_TOOLS'):
    tools.update({'merge_mr', 'delete_mr', 'mark_mr_ready', 'update_mr_merge_settings'})
paritet_deployment = os.environ.get('UER_TEST_PARITET_DEPLOYMENT')
merge_target = os.environ.get('UER_TEST_MERGE_TARGET', 'master')
merge_job = os.environ.get('UER_TEST_MERGE_JOB', 'deploy_paritet')
if paritet_deployment == 'missing-job-capability':
    tools.discard('list_pipeline_jobs')
paritet_deploy_read = False
if paritet_deployment and paritet_deployment != 'missing-capability':
    tools.add('list_project_pipelines')
paged_context = os.environ.get('UER_TEST_PAGED_CONTEXT')
if paged_context == '1':
    tools.add('get_mr_review_context_page')
inconsistent_context = os.environ.get('UER_TEST_INCONSISTENT_CONTEXT_PATH')
fail_identity_once = os.environ.get('UER_TEST_FAIL_IDENTITY_ONCE') == '1'
checking_second_finding = False


def review_context_page(arguments):
    assert (arguments['projectId'], arguments['mrIid']) == ('388', 6236)
    context = h.gateway.get_review_context(388, 6236)
    section = arguments['section']
    version_id = context['diff_version']['id']
    if section != 'summary' or 'cursor' in arguments:
        assert arguments['diffVersionId'] == version_id
    page = pages(context)[section][0]
    if section == 'commits':
        fault_path = Path(inconsistent_context) if inconsistent_context else None
        fault = fault_path.read_text() if fault_path and fault_path.exists() else None
        content = page['fragment']
        if 'cursor' not in arguments:
            page.update(fragment=content[:1], section_complete=False, next_cursor='commits-continuation')
        else:
            assert arguments['cursor'] == 'commits-continuation'
            page.update(fragment=content[1:], fragment_offset=1)
            if fault == 'drift':
                page['snapshot']['target_sha'] = 'f' * 40
            elif fault == 'truncated':
                page['fragment'] = page['fragment'][:-1]
    return page


def call(name, a):
    global paritet_deploy_read
    if name == 'get_mr_details':
        details = {'project_id': 388, 'iid': 6236,
                   'references': {'full': 'team/app!6236'},
                   'web_url': 'https://gitlab.example.test/team/app/-/merge_requests/6236'}
        if paritet_deployment:
            details.update(
                state='opened' if paritet_deployment == 'unmerged' else 'merged',
                target_branch='dev' if paritet_deployment == 'different-target' else merge_target,
                merge_commit_sha=('e' if paritet_deployment == 'different-merge' else 'c') * 40,
            )
        return details
    if name == 'list_project_pipelines' and paritet_deployment:
        assert a == {'projectId': '388', 'ref': merge_target, 'sha': 'c' * 40}
        if paritet_deployment == 'not-created':
            return []
        latest_status = {'running': 'running', 'failed': 'failed'}.get(paritet_deployment, 'success')
        sha = ('a' if paritet_deployment == 'foreign-pipeline' else 'c') * 40
        pipeline = {'id': 72, 'project_id': 388, 'sha': sha, 'ref': merge_target,
                    'source': 'push', 'status': latest_status}
        if paritet_deployment == 'foreign-branch':
            return [{**pipeline, 'ref': 'unrelated'}]
        if paritet_deployment == 'foreign-project':
            return [{**pipeline, 'project_id': 3}]
        if paritet_deployment == 'non-push':
            return [{**pipeline, 'source': 'merge_request_event'}]
        if paritet_deployment == 'foreign-pipeline':
            return [pipeline]
        # A previous successful push of the same commit cannot certify a newer run.
        pipelines = [{**pipeline, 'id': 71, 'status': 'success'}, pipeline]
        if paritet_deploy_read:
            if paritet_deployment == 'pipeline-retried-after-deploy':
                pipeline['status'] = 'running'
            elif paritet_deployment == 'pipeline-failed-after-deploy':
                pipeline['status'] = 'failed'
            elif paritet_deployment == 'pipeline-superseded-after-deploy':
                pipelines.append({**pipeline, 'id': 73})
            elif paritet_deployment == 'new-pipeline-failed-after-deploy':
                pipelines.append({**pipeline, 'id': 73, 'status': 'failed'})
        return pipelines
    if name == 'list_pipeline_jobs' and paritet_deployment:
        assert a == {'projectId': '388', 'pipelineId': 72}
        paritet_deploy_read = True
        job = {'id': 81, 'name': merge_job, 'status': 'success',
               'pipeline': {'id': 72}, 'commit': {'id': 'c' * 40}, 'ref': merge_target}
        if paritet_deployment == 'missing-job':
            return [{**job, 'name': 'test_playwright_paritet'}]
        if paritet_deployment == 'foreign-job':
            return [{**job, 'pipeline': {'id': 70}}]
        if paritet_deployment == 'failed-retry':
            return [job, {**job, 'id': 82, 'status': 'failed'}]
        if paritet_deployment == 'skipped-job':
            return [{**job, 'status': 'skipped'}]
        return [{**job, 'id': 80, 'status': 'failed', 'retried': True}, job]
    if name == 'get_gitlab_write_context':
        return {'source': 'gitlab-api', 'checked_at': datetime.now(timezone.utc).isoformat(),
                'project_id': 388, 'mr_iid': 6236, 'user': h.gateway.get_current_user(),
                'membership': h.gateway.get_project_membership(388, 83),
                'revision': h.gateway.get_mr_snapshot(388, 6236)}
    if name == 'get_mr_review_context': return h.gateway.get_review_context(388, 6236)
    if name == 'get_mr_review_context_page': return review_context_page(a)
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
            elif name == 'get_mr_review_context' and paged_context:
                result = {'isError': True, 'content': [{'type': 'text', 'text':
                    'Error: MR review context exceeds the MCP response limit; no partial context returned'}]}
            else:
                value = call(name, request['params']['arguments'])
                result = {'content': [{'type': 'text', 'text': json.dumps(value)}]}
        print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
    except Exception as exc:
        print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'error': {'code': -32000, 'message': str(exc)}}), flush=True)
