import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from job_apply import job_import as jobs


GH = "https://job-boards.greenhouse.io/example/jobs/123"
ID = "01234567-89ab-cdef-0123-456789abcdef"
LEVER = f"https://jobs.eu.lever.co/example/{ID}"


def app_client(store):
    app = FastAPI()

    @app.middleware("http")
    async def session(request, call_next):
        request.state.session_id = request.headers.get("x-test-session")
        return await call_next(request)

    app.include_router(jobs.create_import_router(store))
    return TestClient(app)


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


def mock_upstream(monkeypatch, handler):
    client_class = httpx.AsyncClient
    monkeypatch.setattr(jobs.httpx, "AsyncClient", lambda **kw: client_class(
        transport=httpx.MockTransport(handler), **kw))


@pytest.mark.parametrize("url, endpoint, item, description", [
    (GH + "?gh_src=tracking", "https://boards-api.greenhouse.io/v1/boards/example/jobs/123",
     {"id": 123, "title": "Engineer", "content": "&lt;p&gt;Build&lt;/p&gt;&lt;p&gt;Test&lt;/p&gt;"},
     "Build\nTest"),
    (LEVER + "/apply", f"https://api.eu.lever.co/v0/postings/example/{ID}?mode=json",
     {"id": ID, "text": "Engineer", "descriptionPlain": "Build", "lists": [
         {"text": "Skills", "content": "<li>Testing</li><script>ignored</script>"}],
      "additionalPlain": "Remote"}, "Build\n\nSkills\n\nTesting\n\nRemote"),
])
def test_exact_import(monkeypatch, url, endpoint, item, description):
    def handle(request):
        assert request.method == "GET" and str(request.url) == endpoint
        return httpx.Response(200, stream=Chunks([json.dumps(item).encode()]))

    mock_upstream(monkeypatch, handle)
    store = jobs.JobSelections()
    with app_client(store) as client:
        result = client.post("/api/jobs/import", json={"url": url}, headers={"x-test-session": "one"})
    assert result.status_code == 200, result.text
    job = result.json()
    assert job == {"job_id": job["job_id"], "revision": 1, "title": "Engineer", "company": "example",
                   "description": description, "url": GH if url.startswith(GH) else LEVER}
    assert store.resolve("one", job["job_id"], 1).description == description


@pytest.mark.parametrize("url", [GH.replace("https:", "http:"), GH.replace(".io/", ".io.invalid/"),
                                GH.replace(".io/", ".io:443/"), GH.replace("https://", "https://user@"),
                                GH.replace("/example/", "/example%2fother/"), GH + "?jobId=456",
                                GH + "#fragment", GH.replace("123", ""), LEVER.replace(ID, ""),
                                LEVER.replace(ID, "../other"), LEVER.replace(ID, "not-a-posting-id")])
def test_rejects_nonexact_urls_without_fetch(monkeypatch, url):
    async def no_fetch(_):
        pytest.fail("Invalid posting URL reached network boundary")

    monkeypatch.setattr(jobs, "_fetch", no_fetch)
    with app_client(jobs.JobSelections()) as client:
        assert client.post("/api/jobs/import", json={"url": url}, headers={"x-test-session": "one"}).status_code == 422


@pytest.mark.parametrize("status, chunks, headers, expected", [
    (302, [], {"location": "https://private.invalid"}, 502), (404, [], {}, 404),
    (200, [b"private-error"], {}, 502), (200, [b'{"id":456,"title":"private-error","content":"x"}'], {}, 502),
    (200, [b'x' * 600_000, b'x' * 600_000], {}, 502), (200, [], {"content-encoding": "gzip"}, 502),
])
def test_upstream_failure_is_sanitized_and_not_followed(monkeypatch, status, chunks, headers, expected):
    calls = []

    def handle(request):
        calls.append(str(request.url))
        return httpx.Response(status, headers=headers, stream=Chunks(chunks))

    mock_upstream(monkeypatch, handle)
    with pytest.raises(HTTPException) as error:
        asyncio.run(jobs._fetch(jobs.PostingRef.parse(GH)))
    assert error.value.status_code == expected
    assert "private" not in error.value.detail
    assert calls == [jobs.PostingRef.parse(GH).endpoint]


def test_timeout_does_not_expose_upstream_details(monkeypatch):
    def handle(request):
        raise httpx.ReadTimeout("private-error", request=request)

    mock_upstream(monkeypatch, handle)
    with pytest.raises(HTTPException) as error:
        asyncio.run(jobs._fetch(jobs.PostingRef.parse(LEVER)))
    assert error.value.status_code == 502
    assert "private-error" not in error.value.detail


def test_exact_owner_revision_and_edit(monkeypatch):
    async def fetch(ref):
        return "Engineer", ref.board, "Original"

    monkeypatch.setattr(jobs, "_fetch", fetch)
    store = jobs.JobSelections()
    with app_client(store) as client:
        owner = {"x-test-session": "one"}
        assert client.post("/api/jobs/import", json={"url": GH}).status_code == 403
        key = client.post("/api/jobs/import", json={"url": GH}, headers=owner).json()["job_id"]
        path = f"/api/jobs/{key}"
        draft = {"revision": 1, "description": "  Exactly\nas edited.\n"}
        assert client.put(path, json=draft, headers={"x-test-session": "other"}).status_code == 404
        assert client.put(path, json=dict(draft, description="  "), headers=owner).status_code == 422
        previous = store.resolve("one", key, 1)
        updated = client.put(path, json=draft, headers=owner)
        assert updated.status_code == 200 and updated.json()["revision"] == 2
        assert client.put(path, json=draft, headers=owner).status_code == 409
        assert previous.description == "Original"
        assert store.resolve("one", key, 2).description == draft["description"]
        for session, revision, status in [("one", 1, 409), ("other", 2, 404)]:
            with pytest.raises(HTTPException) as error:
                store.resolve(session, key, revision)
            assert error.value.status_code == status


def test_capacity_and_expiry(monkeypatch):
    now = 0
    monkeypatch.setattr(jobs.time, "monotonic", lambda: now)
    store = jobs.JobSelections(max_entries=2, ttl_seconds=10)
    first, second, third = [store.add("one", "Engineer", "example", GH, "Build") for _ in range(3)]
    with pytest.raises(HTTPException) as error:
        store.resolve("one", first.job_id, 1)
    assert error.value.status_code == 404
    now = 9
    store.update("one", second.job_id, 1, "Changed")
    now = 10
    with pytest.raises(HTTPException) as error:
        store.resolve("one", third.job_id, 1)
    assert error.value.status_code == 404
    assert store.resolve("one", second.job_id, 2).description == "Changed"


def test_only_one_concurrent_edit_wins():
    store = jobs.JobSelections()
    job = store.add("one", "Engineer", "example", GH, "Initial")

    def edit(description):
        try:
            return store.update("one", job.job_id, 1, description).revision
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["A", "B"])) == [2, 409]
