from typing import Any, Optional

import numpy as np
import pandas as pd
import pytest

from weaviate.collections.grpc.query import _QueryGRPC
from weaviate.collections.grpc.shared import _ByteOps, _Pack, _Unpack
from weaviate.exceptions import WeaviateInvalidInputError, WeaviateQueryError
from weaviate.proto.v1 import base_pb2
from weaviate.util import _ServerVersion


def test_decode_float32s():
    assert _ByteOps.decode_float32s(b"") == []
    assert _ByteOps.decode_float32s(b"\x00\x00\x80?\x00\x00\x00@\x00\x00\x00\x00") == [
        1.0,
        2.0,
        0.0,
    ]


def test_decode_float64s():
    assert _ByteOps.decode_float64s(b"") == []
    assert _ByteOps.decode_float64s(
        b"\x00\x00\x00\x00\x00\x00\xf0?\x00\x00\x00\x00\x00\x00\x00@\x00\x00\x00\x00\x00\x00\x00\x00"
    ) == [1.0, 2.0, 0.0]


def test_decode_int64s():
    assert _ByteOps.decode_int64s(b"") == []
    assert _ByteOps.decode_int64s(
        b"\x01\x00\x00\x00\x00\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00\x00"
    ) == [1, 2]


def test_multi_vector_pack_round_trip():
    vector = [[1.0, 2.0], [3.0, 4.0]]

    assert _Unpack.multi(_Pack.multi(vector)) == vector


@pytest.mark.parametrize(
    "data",
    [
        b"\x02",
        b"\x00\x00",
        _Pack.multi([[1.0, 2.0], [3.0, 4.0]])[:-4],
    ],
    ids=["incomplete-header", "zero-dimension", "incomplete-last-row"],
)
def test_multi_vector_unpack_rejects_malformed_data(data: bytes) -> None:
    with pytest.raises(WeaviateQueryError, match="multi-vector"):
        _Unpack.multi(data)


@pytest.mark.parametrize(
    "vector,match",
    [
        ([], "must not be empty"),
        ([[]], "must not contain empty vectors"),
        ([[1.0, 2.0], [3.0]], "consistent dimensions"),
    ],
    ids=["empty-outer", "empty-inner", "ragged"],
)
def test_multi_vector_pack_rejects_invalid_vectors(vector: Any, match: str):
    with pytest.raises(WeaviateInvalidInputError, match=match):
        _Pack.multi(vector)


@pytest.mark.parametrize(
    "vector,match",
    [
        ([[1.0, 2.0], [3.0, 4.0]], None),
        (np.array([[1.0, 2.0], [3.0, 4.0]], dtype=np.float32), None),
        ([[1.0, 2.0], [3.0]], "consistent dimensions"),
        ([[], [1.0, 2.0]], "must not contain empty vectors"),
        (np.empty((1, 0), dtype=np.float32), "must not contain empty vectors"),
    ],
    ids=["valid-list", "valid-numpy", "ragged", "empty-first", "numpy-1x0"],
)
def test_query_requests_validate_multi_vectors(vector: Any, match: Optional[str]):
    query = _QueryGRPC(
        weaviate_version=_ServerVersion.from_string("1.32.0"),
        name="TestCollection",
        tenant=None,
        consistency_level=None,
        validate_arguments=True,
    )

    if match is None:
        near_vec = query.near_vector(near_vector=vector).near_vector.vectors[0]
        hybrid_vec = query.hybrid(query=None, vector=vector).hybrid_search.vectors[0]
        assert near_vec.type == base_pb2.Vectors.VECTOR_TYPE_MULTI_FP32
        assert _Unpack.multi(near_vec.vector_bytes) == [[1.0, 2.0], [3.0, 4.0]]
        assert hybrid_vec.type == base_pb2.Vectors.VECTOR_TYPE_MULTI_FP32
        assert _Unpack.multi(hybrid_vec.vector_bytes) == [[1.0, 2.0], [3.0, 4.0]]
    else:
        with pytest.raises(WeaviateInvalidInputError, match=match):
            query.near_vector(near_vector=vector)
        with pytest.raises(WeaviateInvalidInputError, match=match):
            query.hybrid(query=None, vector=vector)


@pytest.mark.parametrize(
    "values",
    [[1.0, 2.0], [[1.0, 2.0], [3.0, 4.0]]],
    ids=["single", "multi"],
)
def test_query_vectors_ignore_pandas_index_labels(values: list[Any]) -> None:
    query = _QueryGRPC(
        weaviate_version=_ServerVersion.from_string("1.32.0"),
        name="TestCollection",
        tenant=None,
        consistency_level=None,
        validate_arguments=True,
    )
    vector = pd.Series(values, index=[7, 3])

    assert (
        query.near_vector(near_vector=vector).near_vector
        == query.near_vector(near_vector=values).near_vector
    )
    assert (
        query.hybrid(query=None, vector=vector).hybrid_search
        == query.hybrid(query=None, vector=values).hybrid_search
    )
