from datetime import timedelta

import pytest

from weaviate.classes.query import Boost
from weaviate.collections.grpc.query import _QueryGRPC
from weaviate.util import _ServerVersion


@pytest.mark.parametrize(
    "duration, expected",
    [
        (timedelta(microseconds=1), "0.000001s"),
        (timedelta(microseconds=50), "0.00005s"),
        (timedelta(seconds=1.5), "1.5s"),
        (timedelta(days=7), "7d"),
    ],
)
def test_time_decay_duration_on_wire(duration: timedelta, expected: str) -> None:
    query = _QueryGRPC(
        weaviate_version=_ServerVersion(1, 42, 0),
        name="Dummy",
        tenant=None,
        consistency_level=None,
        validate_arguments=True,
    )
    request = query.bm25(
        query="news", boost=Boost.time_decay("published", scale=duration, offset=duration)
    )
    decay = request.boost.conditions[0].time_decay
    assert decay.scale == expected
    assert decay.offset == expected
