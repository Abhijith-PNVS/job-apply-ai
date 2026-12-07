"""Per-browser sessions for a single-process, loopback-only Studio.

By default, GET /session creates a local browser session without an access
code. The optional access-code lock makes POST /session exchange a one-time
code instead. Both modes retain Host/Origin checks and CSRF protection. Never
log request bodies, cookies, or token headers. Restarting invalidates sessions.
"""

import re
import secrets
import threading
import time
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

_COOKIE = 'studio_session'
_HOST = re.compile(r'(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?', re.I | re.ASCII)
_READ = {'GET', 'HEAD', 'OPTIONS'}


@dataclass(frozen=True)
class _Session:
    id: str
    csrf: str
    expires: float


class LocalSessionAuthority:
    def __init__(self, *, require_access_code: bool = False):
        self.require_access_code = require_access_code
        self._lock = threading.Lock()
        self._code = ''
        self._deadline = 0.0
        self._sessions: dict[str, _Session] = {}

    def issue_code(self) -> str:
        """Replace any pending code with a high-entropy, ten-minute login code."""
        if not self.require_access_code:
            raise RuntimeError('Studio access-code lock is disabled.')
        with self._lock:
            self._code = secrets.token_urlsafe(16)
            self._deadline = time.monotonic() + 600
            return self._code

    def _exchange(self, code: str) -> str | None:
        with self._lock:
            now = time.monotonic()
            if (not self._code or now >= self._deadline or not code.isascii()
                    or not secrets.compare_digest(code, self._code)):
                return None
            self._code = ''
            return self._new_session_locked(now)

    def _new_session_locked(self, now: float) -> str:
        self._sessions = {k: v for k, v in self._sessions.items() if v.expires > now}
        cookie = secrets.token_urlsafe(32)
        self._sessions[cookie] = _Session(secrets.token_urlsafe(24), secrets.token_urlsafe(32), now + 8 * 3600)
        return cookie

    def _new_session(self) -> str:
        with self._lock:
            return self._new_session_locked(time.monotonic())

    def _lookup(self, cookie: str) -> _Session | None:
        with self._lock:
            session = self._sessions.get(cookie)
            if session and session.expires <= time.monotonic():
                del self._sessions[cookie]
                return None
            return session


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


def install_local_session(app: FastAPI, *, require_access_code: bool = False) -> LocalSessionAuthority:
    """Protect routes with a browser session; optionally require a login code."""
    authority = LocalSessionAuthority(require_access_code=require_access_code)

    @app.middleware('http')
    async def authenticate(request: Request, call_next):
        origin = _origin(request)
        path = request.scope['path']
        mutate = request.method not in _READ
        login = require_access_code and path == '/session' and request.method == 'POST'
        bootstrap = not require_access_code and path == '/session' and request.method == 'GET'
        public = request.method in ('GET', 'HEAD') and path in ('/', '/assets/notebook.webp')
        origins = request.headers.getlist('origin')
        if origin is None:
            response = Response(status_code=400)
        elif (mutate or origins) and origins != [origin]:
            response = Response(status_code=403)
        elif public or login:
            response = await call_next(request)
        else:
            session = authority._lookup(request.cookies.get(_COOKIE, ''))
            new_cookie = None
            if session is None and bootstrap:
                new_cookie = authority._new_session()
                session = authority._lookup(new_cookie)
            tokens = request.headers.getlist('x-csrf-token')
            if session is None:
                response = Response(status_code=401)
            elif mutate and (len(tokens) != 1 or not tokens[0].isascii()
                             or not secrets.compare_digest(tokens[0], session.csrf)):
                response = Response(status_code=403)
            else:
                request.state.session_id = session.id
                request.state.csrf_token = session.csrf
                response = await call_next(request)
                if new_cookie is not None:
                    response.set_cookie(_COOKIE, new_cookie, httponly=True, samesite='strict',
                                        secure=request.scope['scheme'] == 'https')
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    if require_access_code:
        @app.post('/session', include_in_schema=False)
        async def login(request: Request):
            if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
                return Response(status_code=415)
            try:
                payload = await request.json()
            except (ValueError, RecursionError):
                return Response(status_code=400)
            code = payload.get('code') if isinstance(payload, dict) else None
            cookie = authority._exchange(code) if isinstance(code, str) else None
            if not cookie:
                return Response(status_code=401)
            response = Response(status_code=204)
            response.set_cookie(_COOKIE, cookie, httponly=True, samesite='strict',
                                secure=request.scope['scheme'] == 'https')
            return response

    @app.get('/session', include_in_schema=False)
    async def current_session(request: Request):
        return JSONResponse({'csrf_token': request.state.csrf_token})

    return authority
