from unittest.mock import AsyncMock

import grpc
import pytest
from grpc.aio import AioRpcError

from weaviate.exceptions import WeaviateRetryError
from weaviate.retry import _Retry


class _UnavailableError(grpc.RpcError):
    def code(self) -> grpc.StatusCode:
        return grpc.StatusCode.UNAVAILABLE


def test_retry_does_not_sleep_before_giving_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """The final failure must raise at once, not after one more backoff sleep.

    With n=4 the helper makes 6 attempts. It used to also sleep 32s after
    the last one, before raising, for 63s of sleep in total.
    """
    sleeps: list[float] = []
    monkeypatch.setattr("weaviate.retry.time.sleep", sleeps.append)
    calls = 0

    def always_unavailable() -> None:
        nonlocal calls
        calls += 1
        raise _UnavailableError()

    with pytest.raises(WeaviateRetryError):
        _Retry(4).with_exponential_backoff(0, "test", always_unavailable)

    assert calls == 6
    assert sleeps == [1, 2, 4, 8, 16]


@pytest.mark.asyncio
async def test_async_retry_does_not_sleep_before_giving_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []

    async def record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("weaviate.retry.asyncio.sleep", AsyncMock(side_effect=record_sleep))
    calls = 0

    async def always_unavailable() -> None:
        nonlocal calls
        calls += 1
        raise AioRpcError(
            grpc.StatusCode.UNAVAILABLE,
            grpc.aio.Metadata(),
            grpc.aio.Metadata(),
            details="unavailable",
        )

    with pytest.raises(WeaviateRetryError):
        await _Retry(4).awith_exponential_backoff(0, "test", always_unavailable)

    assert calls == 6
    assert sleeps == [1, 2, 4, 8, 16]
