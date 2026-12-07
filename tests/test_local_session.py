import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from job_apply import local_session


URL = 'http://127.0.0.1:8765'
ORIGIN = {'Origin': URL}


@pytest.fixture
def studio():
    app = FastAPI()
    authority = local_session.install_local_session(app, require_access_code=True)

    @app.get('/')
    def home():
        return 'shell'

    @app.api_route('/api/probe', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
    def probe(request: Request):
        return request.state.session_id

    with TestClient(app, base_url=URL) as client:
        yield client, authority


@pytest.fixture
def unlocked_studio():
    app = FastAPI()
    authority = local_session.install_local_session(app)

    @app.get('/')
    def home():
        return 'shell'

    @app.api_route('/api/probe', methods=['GET', 'POST'])
    def probe(request: Request):
        return request.state.session_id

    with TestClient(app, base_url=URL) as client:
        yield client, authority


def sign_in(client, code):
    return client.post('/session', headers=ORIGIN, json={'code': code})


def test_deny_by_default(studio):
    client, _ = studio
    assert client.get('/').status_code == 200
    for path in ['/api', '/api/probe', '/api/future', '/session', '/docs', '/redoc', '/openapi.json']:
        assert client.get(path).status_code == 401
    assert client.post('/api/probe', headers=ORIGIN).status_code == 401


def test_code_exchange_and_request_identity(studio):
    client, authority = studio
    stale, current = authority.issue_code(), authority.issue_code()
    assert sign_in(client, stale).status_code == 401
    assert client.get('/session', params={'code': 'fixture'}).status_code == 401
    login = sign_in(client, current)
    assert login.status_code == 204
    cookie = login.headers['set-cookie'].lower()
    assert 'httponly' in cookie and 'samesite=strict' in cookie and 'domain=' not in cookie
    assert sign_in(client, current).status_code == 401
    info = client.get('/session')
    assert info.headers['cache-control'] == 'no-store'
    token = info.json()['csrf_token']
    identity = client.get('/api/probe').json()
    assert identity != client.cookies['studio_session']
    for method in ['POST', 'PUT', 'PATCH', 'DELETE']:
        response = client.request(method, '/api/probe', headers={**ORIGIN, 'X-CSRF-Token': token})
        assert response.status_code == 200 and response.json() == identity
    assert sign_in(client, authority.issue_code()).status_code == 204
    assert client.get('/api/probe').json() != identity
    assert client.post('/api/probe', headers={**ORIGIN, 'X-CSRF-Token': token}).status_code == 403


def test_untrusted_host_and_origin(studio):
    client, authority = studio
    code = authority.issue_code()
    for host in ['studio.example', '127.0.0.1.example', 'localhost:99999', 'localhost@evil.test']:
        assert client.get('/', headers={'Host': host, 'X-Forwarded-Host': 'localhost'}).status_code == 400
    for headers in [{}, {'Origin': 'null'}, {'Origin': 'http://127.0.0.1:8000'}, {'Origin': 'https://127.0.0.1:8765'}]:
        assert client.post('/session', headers=headers, json={'code': code}).status_code == 403
    assert client.post('/session', headers=ORIGIN, data={'code': code}).status_code == 415
    assert sign_in(client, code).status_code == 204
    csrf = {'X-CSRF-Token': client.get('/session').json()['csrf_token']}
    for headers in [csrf, ORIGIN, {**ORIGIN, 'X-CSRF-Token': 'invalid'}, {**csrf, 'Origin': 'http://localhost:8765'}]:
        assert client.post('/api/probe', headers=headers).status_code == 403


def test_expiration(studio, monkeypatch):
    client, authority = studio
    from types import SimpleNamespace

    now = 1000
    monkeypatch.setattr(local_session, 'time', SimpleNamespace(monotonic=lambda: now))
    code = authority.issue_code()
    now += 601
    assert sign_in(client, code).status_code == 401
    assert sign_in(client, authority.issue_code()).status_code == 204
    now += 8 * 3600
    assert client.get('/session').status_code == 401


def test_unlocked_session_bootstraps_without_code_and_still_requires_csrf(unlocked_studio):
    client, authority = unlocked_studio
    assert not authority.require_access_code
    with pytest.raises(RuntimeError, match='disabled'):
        authority.issue_code()
    assert client.get('/api/probe').status_code == 401
    info = client.get('/session')
    assert info.status_code == 200
    assert 'httponly' in info.headers['set-cookie'].lower()
    assert 'samesite=strict' in info.headers['set-cookie'].lower()
    token = info.json()['csrf_token']
    identity = client.get('/api/probe').json()
    assert identity != client.cookies['studio_session']
    assert client.get('/session').json()['csrf_token'] == token
    assert client.get('/api/probe').json() == identity
    assert client.post('/api/probe', headers=ORIGIN).status_code == 403
    assert client.post('/api/probe', headers={'X-CSRF-Token': token}).status_code == 403
    assert client.post('/api/probe', headers={**ORIGIN, 'X-CSRF-Token': token}).json() == identity
    assert client.post('/session', headers={**ORIGIN, 'X-CSRF-Token': token}, json={'code': 'unused'}).status_code == 405


def test_unlocked_sessions_are_per_browser_and_reject_untrusted_origin(unlocked_studio):
    client, _ = unlocked_studio
    assert client.get('/session', headers={'Host': 'studio.example'}).status_code == 400
    assert client.get('/session', headers={'Origin': 'http://evil.test'}).status_code == 403
    first = client.get('/session').json()['csrf_token']
    with TestClient(client.app, base_url=URL) as other:
        second = other.get('/session').json()['csrf_token']
        assert second != first
        assert other.get('/api/probe').json() != client.get('/api/probe').json()
        assert other.post('/api/probe', headers={**ORIGIN, 'X-CSRF-Token': first}).status_code == 403
