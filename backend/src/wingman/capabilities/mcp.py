"""Per-agent, loopback-only MCP bridge to identity-bound Wingman callbacks."""
import asyncio
import secrets
import socket

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
import uvicorn


class ToolBridge:
    def __init__(self, tools, callback):
        self.tools, self.callback = tools, callback
        self.token = secrets.token_urlsafe(32)
        self.task = self.server = self.sock = None

    async def start(self):
        app = FastAPI()

        @app.post('/mcp')
        async def handle(request: Request):
            if request.headers.get('authorization') != 'Bearer ' + self.token:
                return Response(status_code=401)
            msg = await request.json()
            if 'id' not in msg:
                return Response(status_code=202)
            method, params = msg['method'], msg.get('params', {})
            try:
                if method == 'initialize':
                    result = {'protocolVersion': '2025-03-26', 'capabilities': {'tools': {}},
                              'serverInfo': {'name': 'wingman', 'version': '1.0'}}
                elif method == 'ping':
                    result = {}
                elif method == 'tools/list':
                    result = {'tools': [{k: v for k, v in tool.items() if k != 'type'} for tool in self.tools]}
                elif method == 'tools/call':
                    if params['name'] not in {t['name'] for t in self.tools}:
                        raise ValueError('Tool is unavailable to this agent')
                    import json
                    value = await self.callback(params['name'], params.get('arguments', {}))
                    result = {'content': [{'type': 'text', 'text': json.dumps(value)}]}
                else:
                    return JSONResponse({'jsonrpc': '2.0', 'id': msg['id'],
                                         'error': {'code': -32601, 'message': 'Unknown method'}})
            except Exception as exc:
                result = {'content': [{'type': 'text', 'text': str(exc)}], 'isError': True}
            return JSONResponse({'jsonrpc': '2.0', 'id': msg['id'], 'result': result})

        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(16)
        self.server = uvicorn.Server(uvicorn.Config(app, log_level='critical', access_log=False,
                                                   lifespan='off'))
        self.task = asyncio.create_task(self.server.serve(sockets=[self.sock]))
        while not self.server.started:
            if self.task.done():
                await self.task
                raise RuntimeError('Agent tool bridge failed to start')
            await asyncio.sleep(.01)
        return {'type': 'http', 'name': 'wingman',
                'url': f'http://127.0.0.1:{self.sock.getsockname()[1]}/mcp',
                'headers': [{'name': 'Authorization', 'value': 'Bearer ' + self.token}]}

    async def close(self):
        if self.server:
            self.server.should_exit = True
        if self.task:
            try:
                await asyncio.wait_for(asyncio.shield(self.task), 5)
            except asyncio.TimeoutError:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
        if self.sock:
            self.sock.close()
