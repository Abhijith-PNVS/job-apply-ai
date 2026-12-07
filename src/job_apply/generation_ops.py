"""Process-local generation replay for one server event loop; nothing is persisted."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from typing import Generic, TypeVar

from fastapi import HTTPException
from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import ValidationError

from job_apply.generation_errors import ValidationIssue, WorkflowValidationError
from job_apply.openai_model import OpenAIModelConfigurationError

T = TypeVar("T")


class _Failure(Enum):
    DEADLINE = (504, 'Studio reached its total generation time limit. Restart Studio with a larger --generation-timeout-seconds value to allow longer runs.')
    PROVIDER_TIMEOUT = (504, 'The OpenAI API request timed out before returning a response.')
    STEP_TIMEOUT = (504, 'A generation step timed out before the Studio time limit expired.')
    AUTH = (502, 'OpenAI denied access. Check your API key and model or project permissions.')
    THROTTLED = (503, 'OpenAI rate-limited generation. Wait before starting another run.')
    CREDITS = (503, 'The OpenAI API credit balance is exhausted. Check API billing before starting another run.')
    SPEND_LIMIT = (503, 'An OpenAI API spend or usage limit was reached. Check your API key, project, and organization limits before starting another run.')
    RATE_OR_BILLING = (503, 'OpenAI returned a 429 response. Check API rate limits, credits, and spend limits before starting another run.')
    DEPLOYMENT = (502, 'OpenAI could not find the configured model or endpoint.')
    CONNECTION = (502, 'Studio could not connect to OpenAI. Check connectivity and the configured endpoint.')
    CONFIGURATION = (503, 'Resume Studio needs OPENAI_API_KEY and OPENAI_MODEL configured locally before starting a new generation run.')
    INVALID_OUTPUT = (502, 'A model response did not match the required output schema; no final resume was returned.')
    REQUEST = (502, 'OpenAI rejected a generation request. Check model and structured-output compatibility.')
    UNKNOWN = (502, 'The workflow stopped without returning a final resume; the provider outcome is unknown.')


_SPEND_OR_USAGE_LIMIT_CODES = frozenset({
    'insufficient_quota',
    'organization_spend_limit_exceeded',
    'project_spend_limit_exceeded',
    'api_key_spend_limit_exceeded',
    'organization_usage_limit_exceeded',
})


def _status_failure(error: APIStatusError) -> _Failure:
    """Classify known provider codes without surfacing private response content."""
    if error.status_code == 429:
        code = getattr(error, 'code', None)
        if not isinstance(code, str):
            return (_Failure.SPEND_LIMIT if getattr(error, 'type', None) == 'insufficient_quota'
                    else _Failure.RATE_OR_BILLING)
        if code == 'credit_balance_exhausted':
            return _Failure.CREDITS
        if code in _SPEND_OR_USAGE_LIMIT_CODES:
            return _Failure.SPEND_LIMIT
        if code in {'rate_limit_exceeded', 'slow_down'}:
            return _Failure.THROTTLED
        if getattr(error, 'type', None) == 'insufficient_quota':
            return _Failure.SPEND_LIMIT
        return _Failure.RATE_OR_BILLING
    return {400: _Failure.REQUEST, 401: _Failure.AUTH, 403: _Failure.AUTH,
            404: _Failure.DEPLOYMENT}.get(error.status_code, _Failure.UNKNOWN)


@dataclass
class _Operation(Generic[T]):
    fingerprint: str
    task: asyncio.Task[T | _Failure | ValidationIssue]


class GenerationOperations(Generic[T]):
    """Share work within a session and retain terminal outcomes for a fixed TTL.

    Use opaque session IDs and payload digests, not raw inputs. Expiry or a
    process restart ends the replay guarantee. Use one instance per event loop.
    """

    def __init__(
        self, *, ttl_seconds: float = 600, max_entries: int = 128, timeout_seconds: float = 180
    ) -> None:
        if not all(math.isfinite(v) and v > 0 for v in (ttl_seconds, timeout_seconds)):
            raise ValueError("Generation time limits must be finite and positive.")
        if max_entries < 1:
            raise ValueError("Generation capacity must be positive.")
        self._ttl = ttl_seconds
        self._capacity = max_entries
        self._timeout = timeout_seconds
        self._operations: dict[tuple[str, str], _Operation[T]] = {}

    async def run(
        self, owner: str, operation_id: str, fingerprint: str, generate: Callable[[], Awaitable[T]]
    ) -> T:
        key = (owner, operation_id)
        operation = self._operations.get(key)
        # No await between lookup and registration: simultaneous waiters cannot create two tasks.
        if operation is None:
            if len(self._operations) >= self._capacity:
                raise HTTPException(503, "Generation capacity is full. Try again later.")
            operation = _Operation(fingerprint, asyncio.create_task(self._generate(key, generate)))
            self._operations[key] = operation
        elif operation.fingerprint != fingerprint:
            raise HTTPException(409, "This operation ID was used with a different request.")

        result = await asyncio.shield(operation.task)
        if isinstance(result, (_Failure, ValidationIssue)):
            status, message = (502, result.value) if isinstance(result, ValidationIssue) else result.value
            raise HTTPException(status, f'{message} No automatic retry was made.',
                                headers={'X-Studio-Generation-Status': 'stopped'})
        return result

    async def _generate(self, key: tuple[str, str], generate: Callable[[], Awaitable[T]]) -> T | _Failure | ValidationIssue:
        deadline = asyncio.timeout(self._timeout)
        try:
            async with deadline:
                return await generate()
        except APITimeoutError:
            return _Failure.PROVIDER_TIMEOUT
        except TimeoutError:
            return _Failure.DEADLINE if deadline.expired() else _Failure.STEP_TIMEOUT
        except APIConnectionError:
            return _Failure.CONNECTION
        except APIStatusError as error:
            return _status_failure(error)
        except WorkflowValidationError as error:
            return error.issue
        except ValidationError:
            return _Failure.INVALID_OUTPUT
        except OpenAIModelConfigurationError:
            return _Failure.CONFIGURATION
        except (Exception, asyncio.CancelledError):
            # Do not cache provider exceptions: their messages and frames can contain private inputs.
            return _Failure.UNKNOWN
        finally:
            asyncio.get_running_loop().call_later(self._ttl, self._operations.pop, key, None)
