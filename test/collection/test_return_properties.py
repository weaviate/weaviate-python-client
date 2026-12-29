from typing import Callable, Sequence

import pytest

from weaviate.classes.query import QueryNested, QueryReference
from weaviate.collections.grpc.query import _QueryGRPC
from weaviate.util import _ServerVersion


def _query() -> _QueryGRPC:
    return _QueryGRPC(
        weaviate_version=_ServerVersion.from_string("1.36.0"),
        name="Dummy",
        tenant=None,
        consistency_level=None,
        validate_arguments=True,
    )


@pytest.mark.parametrize("sequence", [list, tuple])
def test_return_properties_sequences(sequence: Callable[[list], Sequence]) -> None:
    author = QueryNested(name="author", properties=sequence(["first", "last"]))
    request = _query().get(return_properties=sequence(["title", author]))

    assert list(request.properties.non_ref_properties) == ["title"]
    (nested,) = request.properties.object_properties
    assert sorted(nested.primitive_properties) == ["first", "last"]


@pytest.mark.parametrize("sequence", [list, tuple])
def test_return_references_sequences(sequence: Callable[[list], Sequence]) -> None:
    writer = QueryReference(link_on="writer", return_properties=sequence(["name"]))
    request = _query().get(return_references=sequence([writer]))

    (reference,) = request.properties.ref_properties
    assert reference.reference_property == "writer"
    assert list(reference.properties.non_ref_properties) == ["name"]
