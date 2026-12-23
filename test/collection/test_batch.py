import threading
import uuid
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from weaviate.collections.batch import base as base_module
from weaviate.collections.batch import rest as rest_module
from weaviate.collections.batch.base import _BatchBase
from weaviate.collections.batch.base import _RateLimitedBatching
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


def _rest_reference_result(
    monkeypatch: pytest.MonkeyPatch,
    indices: list[int],
    failed_positions: set[int],
) -> BatchReferenceReturn:
    references = [_error_reference(index).reference._to_internal() for index in indices]
    payload = []
    for position in range(len(references)):
        if position in failed_positions:
            payload.append(
                {
                    "result": {
                        "status": "FAILED",
                        "errors": {"error": [{"message": "failed"}]},
                    }
                }
            )
        else:
            payload.append({"result": {"status": "SUCCESS"}})

    def fake_execute(*args: object, response_callback: object, **kwargs: object) -> object:
        response = httpx.Response(
            200,
            json=payload,
            request=httpx.Request("POST", "http://test/batch/references"),
        )
        response._elapsed = timedelta(0)
        return response_callback(response)  # type: ignore[operator]

    monkeypatch.setattr(rest_module.executor, "execute", fake_execute)
    return rest_module._BatchREST(None).references(
        connection=SimpleNamespace(post=lambda *args, **kwargs: None),  # type: ignore[arg-type]
        references=references,
    )


def test_batch_reference_return_add_keeps_global_keys_without_reoffset() -> None:
    lhs_error = _error_reference(7)
    rhs_error = _error_reference(2)
    result = BatchReferenceReturn(errors={7: lhs_error}, elapsed_seconds=0.1)
    result += BatchReferenceReturn(errors={2: rhs_error}, elapsed_seconds=0.2)

    assert result.errors == {7: lhs_error, 2: rhs_error}
    assert result.elapsed_seconds == pytest.approx(0.3)
    assert result.has_errors


def test_rest_reference_errors_use_original_indices(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _rest_reference_result(monkeypatch, [4, 9], {1})

    assert set(result.errors) == {9}
    assert result.errors[9].reference.index == 9


def test_rest_chunks_keep_original_indices_when_added(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = _rest_reference_result(monkeypatch, [4, 9], {1})
    second = _rest_reference_result(monkeypatch, [20, 25], {0})

    first += second

    assert set(first.errors) == {9, 20}
    assert first.errors[9].reference.index == 9
    assert first.errors[20].reference.index == 20


def test_reference_add_many_keys_each_multi_target_beacon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from weaviate.collections.classes.data import DataReference
    from weaviate.collections.data.executor import _DataCollectionExecutor

    data = object.__new__(_DataCollectionExecutor)
    data._connection = SimpleNamespace(post=lambda *args, **kwargs: None)
    data.name = "Test"
    data._tenant = None
    setattr(
        data,
        "_DataCollectionExecutor__batch_rest",
        rest_module._BatchREST(None),
    )
    payload = [
        {
            "result": {
                "status": "FAILED",
                "errors": {"error": [{"message": f"missing target {index}"}]},
            }
        }
        for index in range(2)
    ]

    def fake_execute(*args: object, response_callback: object, **kwargs: object) -> object:
        response = httpx.Response(
            200,
            json=payload,
            request=httpx.Request("POST", "http://test/batch/references"),
        )
        response._elapsed = timedelta(0)
        return response_callback(response)  # type: ignore[operator]

    monkeypatch.setattr(rest_module.executor, "execute", fake_execute)
    result = data.reference_add_many(
        [
            DataReference(
                from_property="cites",
                from_uuid=uuid.uuid4(),
                to_uuid=[uuid.uuid4(), uuid.uuid4()],
            )
        ]
    )

    assert result.has_errors
    assert set(result.errors) == {0, 1}
    assert result.errors[0].reference.index == 0
    assert result.errors[1].reference.index == 1


def test_wholesale_reference_failure_keeps_original_indices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refs = [_error_reference(index).reference for index in (7, 9)]

    def raise_result(*args: object, **kwargs: object) -> object:
        raise RuntimeError("network down")

    monkeypatch.setattr(base_module.executor, "result", raise_result)

    results = SimpleNamespace(
        results=SimpleNamespace(refs=BatchReferenceReturn()),
        failed_references=[],
    )
    batch = object.__new__(_BatchBase)
    batch._BatchBase__batch_rest = SimpleNamespace(references=lambda **kwargs: None)
    batch._BatchBase__connection = SimpleNamespace()
    batch._BatchBase__refs_logs_count = 30
    batch._BatchBase__results_lock = threading.Lock()
    batch._BatchBase__results_for_wrapper = results
    batch._BatchBase__took_queue = []
    batch._BatchBase__active_requests_lock = threading.Lock()
    batch._BatchBase__active_requests = 1

    batch._BatchBase__send_batch([], refs, False)

    assert set(results.results.refs.errors) == {7, 9}
    assert results.results.refs.errors[7].reference.index == 7
    assert results.results.refs.errors[9].reference.index == 9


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
