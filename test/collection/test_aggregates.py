from typing import Awaitable, Callable, Optional, Union

import pytest

from weaviate.collections.aggregate import _AggregateCollectionAsync
from weaviate.collections.classes.aggregate import (
    AggregateDate,
    AggregateInteger,
    AggregateNumber,
    AggregateReturn,
    Metrics,
)
from weaviate.connect import ConnectionV4
from weaviate.exceptions import WeaviateInvalidInputError
from weaviate.proto.v1 import aggregate_pb2


async def _test_aggregate(aggregate: Callable[[], Awaitable]) -> None:
    with pytest.raises(WeaviateInvalidInputError):
        await aggregate()


@pytest.mark.asyncio
async def test_bad_aggregate_inputs(connection: ConnectionV4) -> None:
    aggregate = _AggregateCollectionAsync(connection, "dummy", None, None, True)
    # near text
    await _test_aggregate(lambda: aggregate.near_text(42, object_limit=10))
    await _test_aggregate(lambda: aggregate.near_text("hi", certainty="wrong"))
    await _test_aggregate(lambda: aggregate.near_text("hi", distance="wrong"))
    await _test_aggregate(lambda: aggregate.near_text("hi", move_to="wrong", object_limit=10))
    await _test_aggregate(lambda: aggregate.near_text("hi", move_away="wrong", object_limit=10))

    # near object
    await _test_aggregate(lambda: aggregate.near_object(42, object_limit=10))

    # near vector
    await _test_aggregate(lambda: aggregate.near_vector(42, object_limit=10))

    # near image
    await _test_aggregate(lambda: aggregate.near_image(42))


@pytest.mark.parametrize(
    "kwargs,top_occurences",
    [
        ({}, True),
        ({"count": True}, False),
        ({"top_occurrences_count": True}, True),
        ({"top_occurrences_value": True}, True),
        ({"count": True, "top_occurrences_value": True}, True),
        ({"top_occurrences_count": True, "top_occurrences_value": True}, True),
    ],
)
def test_text_metrics_request_top_occurrences(kwargs: dict, top_occurences: bool) -> None:
    text = Metrics("text").text(**kwargs).to_grpc().text
    assert text.top_occurences is top_occurences


@pytest.mark.parametrize(
    "metric,maximum", [("int", 42), ("number", 1.5), ("date", "2026-01-01T00:00:00Z")]
)
@pytest.mark.parametrize("count", [None, 0, 2])
def test_property_count_presence(
    connection: ConnectionV4, metric: str, maximum: Union[int, float, str], count: Optional[int]
) -> None:
    aggregate = _AggregateCollectionAsync(connection, "dummy", None, None, True)
    response = aggregate_pb2.AggregateReply()
    prop = response.single_result.aggregations.aggregations.add(property="sample")
    values = getattr(prop, metric)
    values.maximum = maximum
    if count is not None:
        values.count = count

    result = aggregate._to_result(False, response)

    assert isinstance(result, AggregateReturn)
    sample = result.properties["sample"]
    assert isinstance(sample, (AggregateInteger, AggregateNumber, AggregateDate))
    assert sample.maximum == maximum
    assert sample.count == count
