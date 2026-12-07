import asyncio

import pytest
from fastapi import HTTPException

from job_apply.generation_ops import GenerationOperations


def test_concurrent_replay_survives_waiter_cancellation_and_detects_conflict():
    async def scenario():
        ops = GenerationOperations()
        started, release = asyncio.Event(), asyncio.Event()
        calls = 0
        result = object()

        async def generate():
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return result

        def request():
            return ops.run("session", "id", "digest", generate)

        first = asyncio.create_task(request())
        await started.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        followers = asyncio.gather(request(), request())
        await asyncio.sleep(0)
        with pytest.raises(HTTPException) as conflict:
            await ops.run("session", "id", "different", generate)
        assert conflict.value.status_code == 409
        release.set()
        assert await followers == [result, result]
        assert await request() is result
        assert calls == 1
        assert await ops.run("other session", "id", "different", generate) is result
        assert calls == 2

    asyncio.run(scenario())


@pytest.mark.parametrize("failure, status", [(TimeoutError, 504), (RuntimeError, 502), (None, 504)])
def test_uncertain_generation_is_sanitized_and_not_repeated(failure, status):
    async def scenario():
        ops = GenerationOperations(timeout_seconds=0.02)
        calls = 0

        async def generate():
            nonlocal calls
            calls += 1
            if failure is not None:
                raise failure("private synthetic input")
            await asyncio.Event().wait()

        for _ in range(2):
            with pytest.raises(HTTPException) as uncertain:
                await ops.run("session", "id", "digest", generate)
            assert uncertain.value.status_code == status
            if failure is None:
                assert 'total generation time limit' in uncertain.value.detail
            elif failure is TimeoutError:
                assert 'generation step timed out' in uncertain.value.detail
            assert "private" not in str(uncertain.value)
            assert uncertain.value.__context__ is None
        assert calls == 1

    asyncio.run(scenario())


@pytest.mark.parametrize('status, code, expected, phrase', [
    (400, None, 502, 'rejected'),
    (401, None, 502, 'API key'),
    (403, None, 502, 'permissions'),
    (404, None, 502, 'model or endpoint'),
    (429, None, 503, 'rate limits, credits, and spend limits'),
    (429, 'rate_limit_exceeded', 503, 'rate-limited'),
    (429, 'slow_down', 503, 'rate-limited'),
    (429, 'credit_balance_exhausted', 503, 'credit balance is exhausted'),
    (429, 'insufficient_quota', 503, 'spend or usage limit'),
    (429, 'project_spend_limit_exceeded', 503, 'spend or usage limit'),
])
def test_provider_failure_returns_safe_actionable_reason(status, code, expected, phrase):
    import httpx
    from openai import APIStatusError

    async def scenario():
        calls = 0

        async def generate():
            nonlocal calls
            calls += 1
            response = httpx.Response(status, request=httpx.Request('POST', 'https://provider.invalid'))
            body = {'code': code, 'message': 'private upstream response'} if code else None
            raise APIStatusError('private upstream response', response=response, body=body)

        ops = GenerationOperations()
        for _ in range(2):
            with pytest.raises(HTTPException) as failure:
                await ops.run('owner', 'id', 'hash', generate)
            assert failure.value.status_code == expected
            assert phrase in failure.value.detail and 'private' not in failure.value.detail
            assert 'Foundry' not in failure.value.detail
            assert failure.value.headers['X-Studio-Generation-Status'] == 'stopped'
            assert 'No automatic retry was made.' in failure.value.detail
        assert calls == 1
    asyncio.run(scenario())


def test_openai_timeout_is_distinct_from_studio_deadline():
    import httpx
    from openai import APITimeoutError

    async def generate():
        raise APITimeoutError(request=httpx.Request('POST', 'https://provider.invalid'))

    with pytest.raises(HTTPException) as failure:
        asyncio.run(GenerationOperations().run('owner', 'id', 'hash', generate))
    assert failure.value.status_code == 504
    assert 'OpenAI API request timed out' in failure.value.detail


def test_legacy_insufficient_quota_type_is_not_reported_as_throttling():
    import httpx
    from openai import APIStatusError

    async def generate():
        response = httpx.Response(429, request=httpx.Request('POST', 'https://provider.invalid'))
        raise APIStatusError('private upstream response', response=response,
                             body={'type': 'insufficient_quota', 'message': 'private upstream response'})

    with pytest.raises(HTTPException) as failure:
        asyncio.run(GenerationOperations().run('owner', 'id', 'hash', generate))
    assert 'spend or usage limit' in failure.value.detail
    assert 'private' not in failure.value.detail


def test_missing_local_openai_config_has_safe_actionable_failure_and_replay():
    from job_apply.openai_model import OpenAIModelConfigurationError

    async def scenario():
        ops = GenerationOperations()
        calls = 0

        async def generate():
            nonlocal calls
            calls += 1
            raise OpenAIModelConfigurationError('private synthetic configuration value')

        for _ in range(2):
            with pytest.raises(HTTPException) as failure:
                await ops.run('owner', 'id', 'hash', generate)
            assert failure.value.status_code == 503
            assert 'OPENAI_API_KEY and OPENAI_MODEL' in failure.value.detail
            assert 'private' not in failure.value.detail
            assert 'No automatic retry was made.' in failure.value.detail
            assert failure.value.headers['X-Studio-Generation-Status'] == 'stopped'
        assert calls == 1

    asyncio.run(scenario())


def test_anchor_mismatch_replays_only_safe_reason():
    from job_apply.generation_errors import ValidationIssue, WorkflowValidationError

    async def scenario():
        ops = GenerationOperations()
        calls = 0
        async def generate():
            nonlocal calls
            calls += 1
            raise WorkflowValidationError(ValidationIssue.EDUCATION) from ValueError('private input')
        for _ in range(2):
            with pytest.raises(HTTPException) as failure:
                await ops.run('owner', 'id', 'hash', generate)
            assert 'education entry' in failure.value.detail and 'private input' not in failure.value.detail
        assert calls == 1
    asyncio.run(scenario())


def test_capacity_preserves_pending_and_replayable_work_until_expiry():
    async def scenario():
        ops = GenerationOperations(max_entries=1, ttl_seconds=0.03)
        started, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def generate():
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return calls

        async def check_capacity():
            with pytest.raises(HTTPException) as full:
                await ops.run("session", "new", "digest", generate)
            assert full.value.status_code == 503

        pending = asyncio.create_task(ops.run("session", "old", "digest", generate))
        await started.wait()
        await asyncio.sleep(0.05)
        await check_capacity()
        release.set()
        assert await pending == 1
        await check_capacity()
        assert await ops.run("session", "old", "digest", generate) == 1
        await asyncio.sleep(0.05)
        assert await ops.run("session", "old", "fresh digest", generate) == 2

    asyncio.run(scenario())
