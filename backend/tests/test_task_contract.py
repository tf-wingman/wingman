"""Consumer checks use a pinned public schema, never the Tasks Python package."""
import json
from pathlib import Path
import re

import httpx
from jsonschema import Draft202012Validator
import pytest

from wingman.clients.tasks import API_HEADER, TaskClient, TaskServiceError

CONTRACT = json.loads((Path(__file__).parents[2] / 'contracts/tasks-api-v2.openapi.json').read_text())


def validate(value, schema):
    Draft202012Validator({**CONTRACT, **schema}).validate(value)


@pytest.mark.asyncio
async def test_task_client_generated_requests_and_responses_follow_pinned_api(tmp_path):
    common = dict(id='demo', version=1, created_by='Wingman@node-a', created_at=1., updated_at=1., history=[])
    project = dict(**common, name='Demo', objective='Build')
    task = dict(**common, project_id='demo', title='Build', description='Build a page', role='Worker',
                assignee='Worker@node-a', reviewer=None, status='todo', progress='', depends_on=[], parent_id=None,
                done_criteria=[dict(text='Works', met=False, evidence='')],
                test_cases=[dict(name='Check', steps='Run', expected='Pass', result='pending', evidence='')],
                lease=None, lease_generation=0, submitted_by=None)
    document = dict(**common, project_id=None, title='Shared', body='', archived=False)
    upload = dict(**common, filename='note.txt', document_id=None, bytes=4, sha256='a'*64)
    calls = []

    def handle(request):
        assert request.headers[API_HEADER] == '2'
        for route, methods in CONTRACT['paths'].items():
            if re.fullmatch(re.sub(r'\{[^}]+\}', '[^/]+', route), request.url.path):
                operation = methods[request.method.lower()]
                break
        else:
            pytest.fail(f'Undocumented request: {request.method} {request.url.path}')
        for param in operation.get('parameters', []):
            if param['in'] == 'query' and param['name'] in request.url.params:
                validate(request.url.params[param['name']], param['schema'])
        body = operation.get('requestBody', {}).get('content', {}).get('application/json')
        if body:
            validate(json.loads(request.content), body['schema'])
        calls.append((request.method, request.url.path))
        if request.url.path == '/health':
            value = dict(service='wingman-tasks', api_version=2, schema_version=1)
        elif request.url.path.startswith('/api/projects'):
            value = project
        elif request.url.path.startswith('/api/documents'):
            value = document
        elif request.url.path.startswith('/api/files'):
            value = upload
        else:
            value = [task] if request.url.path == '/api/tasks' and request.method == 'GET' else task
        response_schema = operation['responses']['200']['content']['application/json']['schema']
        validate(value, response_schema)
        return httpx.Response(200, headers={API_HEADER: '2'}, json=value)

    client = TaskClient('http://service', httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    try:
        await client.tasks(status='todo', assignee='Worker@node-a')
        await client.task('demo')
        await client.update('demo', 'Worker@node-a', {'progress':'Checked'}, 'token')
        await client.request('POST', '/api/tasks/demo/claim', dict(actor='Worker@node-a', expected_version=1))
        await client.request('POST', '/api/tasks/demo/renew', dict(actor='Worker@node-a', token='token'))
        await client.request('POST', '/api/tasks/demo/recover', dict(actor='TechnicalManager@node-a', expected_version=1, reason='Inspected'))
        await client.request('POST', '/api/projects', dict(id='demo',name='Demo',objective='Build',actor='Wingman@node-a'))
        await client.request('GET', '/api/projects/demo')
        await client.request('POST', '/api/tasks', {k:v for k,v in task.items() if k in ['id','project_id','title','description','role','done_criteria','test_cases']} | {'actor':'Wingman@node-a'})
        await client.request('POST', '/api/documents', dict(id='demo',title='Shared',body='',actor='Wingman@node-a'))
        await client.request('PATCH', '/api/documents/demo', dict(expected_version=1,title='Edited',actor='Wingman@node-a'))
        file = tmp_path/'note.txt'
        file.write_text('note')
        await client.upload(file, 'Wingman@node-a')
        assert ('PATCH', '/api/tasks/demo') in calls
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('version', [None, '1'])
async def test_incompatible_service_receives_no_mutations(version, tmp_path):
    calls = []
    def handle(request):
        calls.append(request.method)
        return httpx.Response(200, headers={API_HEADER: version} if version else {},
                              json=dict(service='wingman-tasks', api_version=int(version or '1')))
    client = TaskClient('http://service', httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    try:
        with pytest.raises(TaskServiceError, match='API v2'):
            await client.request('POST', '/api/projects', {})
        file = tmp_path/'note.txt'
        file.write_text('note')
        with pytest.raises(TaskServiceError, match='API v2'):
            await client.upload(file, 'Wingman@node-a')
        assert calls == ['GET', 'GET']
    finally:
        await client.close()
