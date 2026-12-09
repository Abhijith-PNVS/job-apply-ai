import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from job_apply.local_session import install_local_session


URL = 'http://127.0.0.1:8765'
ORIGIN = {'Origin': URL}


@pytest.fixture
def studio():
    app = FastAPI()
    install_local_session(app)

    @app.get('/')
    def home():
        return 'shell'

    @app.api_route('/api/probe', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
    def probe(request: Request):
        return request.state.session_id

    with TestClient(app, base_url=URL) as client:
        yield client


def test_local_routes_need_no_session_or_tokens(studio):
    client = studio
    assert client.get('/').status_code == 200
    response = client.get('/api/probe')
    assert response.status_code == 200
    assert response.json() == 'local'
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['x-frame-options'] == 'DENY'
    assert 'set-cookie' not in response.headers
    assert client.get('/session').status_code == 404
    assert client.post('/session', headers=ORIGIN).status_code == 404

    for method in ['POST', 'PUT', 'PATCH', 'DELETE']:
        response = client.request(method, '/api/probe', headers=ORIGIN)
        assert response.status_code == 200 and response.json() == 'local'
    assert client.post('/api/probe', headers={**ORIGIN, 'X-CSRF-Token': 'invalid'}).status_code == 200


def test_untrusted_host_and_origin_are_rejected(studio):
    client = studio
    for host in ['studio.example', '127.0.0.1.example', 'localhost:99999', 'localhost@evil.test']:
        assert client.get('/', headers={'Host': host, 'X-Forwarded-Host': 'localhost'}).status_code == 400
    assert client.get('/api/probe', headers={'Origin': 'http://evil.test'}).status_code == 403
    for headers in [{}, {'Origin': 'null'}, {'Origin': 'http://127.0.0.1:8000'},
                    {'Origin': 'https://127.0.0.1:8765'}, {'Origin': 'http://localhost:8765'}]:
        assert client.post('/api/probe', headers=headers).status_code == 403


def test_local_clients_share_one_operation_owner(studio):
    client = studio
    with TestClient(client.app, base_url=URL) as other:
        assert other.get('/api/probe').json() == client.get('/api/probe').json() == 'local'
        assert other.post('/api/probe', headers=ORIGIN).json() == 'local'
        assert 'set-cookie' not in other.get('/api/probe').headers
