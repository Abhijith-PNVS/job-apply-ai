"""Loopback Host and Origin guard for the single-process Studio."""

import re

from fastapi import FastAPI, Request
from fastapi.responses import Response

_HOST = re.compile(r'(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?', re.I | re.ASCII)
_READ = {'GET', 'HEAD', 'OPTIONS'}


def _origin(request: Request) -> str | None:
    hosts = request.headers.getlist('host')
    match = _HOST.fullmatch(hosts[0]) if len(hosts) == 1 else None
    scheme = request.scope['scheme']
    if not match or scheme not in ('http', 'https'):
        return None
    host, port = match.groups()
    default = 443 if scheme == 'https' else 80
    number = int(port) if port else default
    if not 0 < number <= 65535:
        return None
    return f'{scheme}://{host.lower()}' + (f':{number}' if number != default else '')


def install_local_session(app: FastAPI) -> None:
    """Guard local routes without browser sessions or client tokens."""

    @app.middleware('http')
    async def guard_local_requests(request: Request, call_next):
        origin = _origin(request)
        origins = request.headers.getlist('origin')
        if origin is None:
            response = Response(status_code=400)
        elif (request.method not in _READ or origins) and origins != [origin]:
            response = Response(status_code=403)
        else:
            request.state.session_id = 'local'
            response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response
