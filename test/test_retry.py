import asyncio
import time

import grpc
import pytest
from grpc.aio import AioRpcError, Metadata

from weaviate.exceptions import WeaviateRetryError
from weaviate.retry import _Retry


class _UnavailableError(grpc.RpcError):
    def code(self) -> grpc.StatusCode:
        return grpc.StatusCode.UNAVAILABLE

    def details(self) -> str:
        return "server unavailable"


def test_retry_does_not_sleep_after_the_final_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    def always_unavailable() -> None:
        nonlocal attempts
        attempts += 1
        raise _UnavailableError()

    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", sleeps.append)

    with pytest.raises(WeaviateRetryError):
        _Retry(4).with_exponential_backoff(0, "test", always_unavailable)

    # The attempt count is unchanged, but there is one sleep between attempts
    # and none after the last failure, which used to add a wasted 32 seconds.
    assert attempts == 6
    assert sleeps == [1, 2, 4, 8, 16]


@pytest.mark.asyncio
async def test_async_retry_does_not_sleep_after_the_final_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    async def always_unavailable() -> None:
        nonlocal attempts
        attempts += 1
        raise AioRpcError(
            grpc.StatusCode.UNAVAILABLE, Metadata(), Metadata(), details="server unavailable"
        )

    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    with pytest.raises(WeaviateRetryError):
        await _Retry(4).awith_exponential_backoff(0, "test", always_unavailable)

    assert attempts == 6
    assert sleeps == [1, 2, 4, 8, 16]
