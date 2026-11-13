"""HTTP boundary to the canonical task service. No local task database."""
import asyncio
from urllib.parse import quote

import httpx


class TaskServiceError(RuntimeError):
    def __init__(self, status, detail):
        self.status = status
        super().__init__(detail)


def key(value):
    return quote(value, safe='')


class TaskClient:
    def __init__(self, url, client=None):
        self.url = url
        self.client = client or httpx.AsyncClient(timeout=10, trust_env=False)
        self.mutations = asyncio.Lock()

    async def request(self, method, path, data=None, params=None):
        response = await self.client.request(method, self.url + path, json=data, params=params)
        if response.is_error:
            try:
                detail = response.json().get('detail', response.reason_phrase)
            except ValueError:
                detail = response.reason_phrase
            raise TaskServiceError(response.status_code, str(detail))
        return response.json()

    async def tasks(self, **filters):
        return await self.request('GET', '/api/tasks', params={k: v for k, v in filters.items() if v is not None})

    async def task(self, task_id):
        return await self.request('GET', '/api/tasks/' + key(task_id))

    async def update(self, task_id, actor, data, token=None):
        async with self.mutations:
            for attempt in range(4):
                value = await self.task(task_id)
                payload = {**data, 'actor': actor, 'expected_version': value['version']}
                if token:
                    payload['token'] = token
                try:
                    return await self.request('PATCH', '/api/tasks/' + key(task_id), payload)
                except TaskServiceError as exc:
                    if exc.status != 409 or not str(exc).startswith('Stale version') or attempt == 3:
                        raise

    async def upload(self, path, actor, document_id=None):
        async def chunks():
            with path.open('rb') as stream:
                while chunk := stream.read(65536):
                    yield chunk
        params = dict(actor=actor, filename=path.name)
        if document_id:
            params['document_id'] = document_id
        response = await self.client.post(self.url + '/api/files', params=params, content=chunks())
        if response.is_error:
            raise TaskServiceError(response.status_code, str(response.json().get('detail', response.reason_phrase)))
        return response.json()

    async def close(self):
        await self.client.aclose()
