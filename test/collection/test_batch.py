import asyncio
import sys
import threading
import uuid
from queue import Full

import pytest

from weaviate.collections.batch.async_ import _BatchBaseAsync
from weaviate.collections.batch.base import _RateLimitedBatching
from weaviate.collections.batch.sync import _BatchBaseSync
from weaviate.collections.batch.grpc_batch import _validate_props
from weaviate.collections.classes.batch import (
    MAX_STORED_RESULTS,
    BatchObject,
    BatchObjectReturn,
    BatchReference,
    BatchReferenceReturn,
    ErrorObject,
    ErrorReference,
)
from weaviate.exceptions import WeaviateInsertInvalidPropertyError


def _error_object(index: int) -> ErrorObject:
    return ErrorObject(
        message="something went wrong",
        object_=BatchObject(collection="Test", properties={"name": "test"}, index=index),
    )


def _error_reference(index: int) -> ErrorReference:
    return ErrorReference(
        message="something went wrong",
        reference=BatchReference(
            from_object_collection="Test",
            from_object_uuid=uuid.uuid4(),
            from_property_name="other",
            to_object_uuid=uuid.uuid4(),
            index=index,
        ),
    )


@pytest.mark.parametrize(
    ("number_objects", "elapsed_time", "expected_sleep_time"),
    [
        (500, 0, 31),
        (100, 0, 6.2),
        (100, 2, 4.2),
        (100, -62, 68.2),
        (100, 7, 0),
        (0, 0, 0),
    ],
)
def test_rate_limited_batching_sleep_time_uses_previous_batch_size(
    number_objects: int, elapsed_time: float, expected_sleep_time: float
) -> None:
    batching = _RateLimitedBatching(requests_per_minute=1000)

    assert batching.get_sleep_time(
        number_objects=number_objects,
        elapsed_time=elapsed_time,
        base_time=62,
    ) == pytest.approx(expected_sleep_time)


def test_batch_object_return_add() -> None:
    lhs_uuids = [uuid.uuid4() for _ in range(MAX_STORED_RESULTS)]
    lhs = BatchObjectReturn(
        _all_responses=lhs_uuids,
        elapsed_seconds=0.1,
        errors={},
        has_errors=False,
        uuids=dict(e for e in enumerate(lhs_uuids)),
    )
    rhs_uuids = [uuid.uuid4() for _ in range(2)]
    rhs = BatchObjectReturn(
        _all_responses=rhs_uuids,
        elapsed_seconds=0.1,
        errors={},
        has_errors=False,
        uuids={
            MAX_STORED_RESULTS: rhs_uuids[0],
            MAX_STORED_RESULTS + 1: rhs_uuids[1],
        },
    )
    result = lhs + rhs
    assert len(result.all_responses) == MAX_STORED_RESULTS
    assert len(result.uuids) == MAX_STORED_RESULTS
    assert result.uuids == {
        idx + len(rhs_uuids): v
        for idx, v in enumerate(lhs_uuids[len(rhs_uuids) : MAX_STORED_RESULTS] + rhs_uuids)
    }


def test_batch_object_return_has_errors_when_constructed_with_errors() -> None:
    err = _error_object(0)
    result = BatchObjectReturn(_all_responses=[err], errors={0: err})
    assert result.has_errors


def test_batch_object_return_add_sets_has_errors() -> None:
    err = _error_object(1)
    result = BatchObjectReturn()
    result += BatchObjectReturn(_all_responses=[uuid.uuid4()], uuids={0: uuid.uuid4()})
    result += BatchObjectReturn(_all_responses=[err], errors={1: err})
    assert result.has_errors
    assert len(result.errors) == 1


def test_batch_object_return_has_no_errors_when_all_succeed() -> None:
    uid = uuid.uuid4()
    result = BatchObjectReturn()
    result += BatchObjectReturn(_all_responses=[uid], uuids={0: uid})
    assert not result.has_errors


def test_batch_reference_return_has_errors_when_constructed_with_errors() -> None:
    err = _error_reference(0)
    result = BatchReferenceReturn(errors={0: err})
    assert result.has_errors


def test_batch_reference_return_add_sets_has_errors() -> None:
    err = _error_reference(0)
    result = BatchReferenceReturn()
    result += BatchReferenceReturn(errors={0: err})
    assert result.has_errors
    assert len(result.errors) == 1


def test_validate_props_raises_for_top_level_id() -> None:
    with pytest.raises(WeaviateInsertInvalidPropertyError):
        _validate_props({"id": "abc123"})


def test_validate_props_allows_nested_id() -> None:
    _validate_props({"id": "abc123"}, nested=True)


def test_validate_props_raises_for_top_level_vector() -> None:
    with pytest.raises(WeaviateInsertInvalidPropertyError):
        _validate_props({"vector": [0.1, 0.2]})


def test_validate_props_raises_for_nested_vector() -> None:
    with pytest.raises(WeaviateInsertInvalidPropertyError):
        _validate_props({"vector": [0.1, 0.2]}, nested=True)


class _FullThenAccept:
    """Queue stand-in whose put() reports a full queue `full_times` times before accepting."""

    def __init__(self, full_times: int) -> None:
        self.remaining = full_times
        self.accepted: list = []

    def put(self, req, timeout=None) -> None:
        if self.remaining > 0:
            self.remaining -= 1
            raise Full
        self.accepted.append(req)


def test_sync_put_survives_long_stall() -> None:
    batch = object.__new__(_BatchBaseSync)
    batch._BatchBaseSync__bg_exception = None
    batch._BatchBaseSync__shutdown_loop = threading.Event()
    reqs = _FullThenAccept(full_times=5 * sys.getrecursionlimit())
    batch._BatchBaseSync__reqs = reqs

    assert batch._BatchBaseSync__put("req") is True
    assert reqs.accepted == ["req"]


def test_sync_put_gives_up_on_shutdown() -> None:
    batch = object.__new__(_BatchBaseSync)
    batch._BatchBaseSync__bg_exception = None
    batch._BatchBaseSync__shutdown_loop = threading.Event()
    batch._BatchBaseSync__shutdown_loop.set()
    batch._BatchBaseSync__reqs = _FullThenAccept(full_times=1)

    assert batch._BatchBaseSync__put("req") is False


@pytest.mark.asyncio
async def test_async_put_survives_long_stall(monkeypatch: pytest.MonkeyPatch) -> None:
    batch = object.__new__(_BatchBaseAsync)
    batch._BatchBaseAsync__bg_exception = None
    batch._BatchBaseAsync__shutdown_loop = asyncio.Event()
    stalls = 5 * sys.getrecursionlimit()
    calls = 0

    async def fake_wait_for(coro, timeout):
        nonlocal calls
        coro.close()
        calls += 1
        if calls <= stalls:
            raise asyncio.TimeoutError
        return None

    batch._BatchBaseAsync__reqs = asyncio.Queue(maxsize=1)
    monkeypatch.setattr(asyncio, "wait_for", fake_wait_for)

    assert await batch._BatchBaseAsync__put("req") is True
    assert calls == stalls + 1
