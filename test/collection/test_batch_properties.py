import struct
from typing import Callable, Sequence

import pytest

from weaviate.collections.batch.grpc_batch import _BatchGRPC
from weaviate.collections.classes.batch import BatchObject
from weaviate.util import _ServerVersion


@pytest.mark.parametrize("sequence", [list, tuple])
def test_batch_array_properties(sequence: Callable[[list], Sequence]) -> None:
    batch = _BatchGRPC(_ServerVersion(1, 40, 0), None, None)
    counts = [2**53 + 1, 2**53 + 3]
    obj = BatchObject(
        collection="Reading",
        properties={
            "name": "example",
            "counts": sequence(counts),
            "empty": sequence([]),
            "items": sequence([{"tags": sequence(["one", "two"])}]),
        },
        index=0,
    )

    props = batch.grpc_object(obj._to_internal()).properties

    assert props.non_ref_properties == {"name": "example"}
    (integers,) = props.int_array_properties
    assert integers.prop_name == "counts"
    assert list(integers.values) == counts
    assert list(props.empty_list_props) == ["empty"]
    (items,) = props.object_array_properties
    (tags,) = items.values[0].text_array_properties
    assert list(tags.values) == ["one", "two"]


@pytest.mark.parametrize("sequence", [list, tuple])
def test_batch_mixed_numeric_sequence(sequence: Callable[[list], Sequence]) -> None:
    batch = _BatchGRPC(_ServerVersion(1, 40, 0), None, None)
    obj = BatchObject(collection="Reading", properties={"scores": sequence([2, 1.5])}, index=0)

    (scores,) = batch.grpc_object(obj._to_internal()).properties.number_array_properties
    assert struct.unpack("2d", scores.values_bytes) == (2.0, 1.5)
