import uuid
from typing import Callable, List, Sequence

import pytest

from weaviate.classes.data import ReferenceToMulti
from weaviate.collections.batch.grpc_batch import _BatchGRPC
from weaviate.collections.classes.batch import _BatchObject
from weaviate.collections.classes.internal import ReferenceInput
from weaviate.proto.v1 import batch_pb2
from weaviate.types import UUID
from weaviate.util import _ServerVersion

UUIDS = [uuid.uuid4(), uuid.uuid4()]


def _properties(ref: ReferenceInput) -> batch_pb2.BatchObject.Properties:
    batch = _BatchGRPC(
        weaviate_version=_ServerVersion.from_string("1.36.0"),
        consistency_level=None,
        grpc_max_msg_size=1024,
    )
    obj = _BatchObject(
        collection="Dummy",
        properties={},
        references={"ref": ref},
        tenant=None,
        uuid=str(uuid.uuid4()),
        vector=None,
        index=0,
    )
    return batch.grpc_object(obj).properties


@pytest.mark.parametrize("sequence", [list, tuple])
def test_batch_object_single_target_reference_sequences(
    sequence: Callable[[List[uuid.UUID]], Sequence[uuid.UUID]],
) -> None:
    (ref,) = _properties(sequence(UUIDS)).single_target_ref_props
    assert list(ref.uuids) == [str(u) for u in UUIDS]


@pytest.mark.parametrize("sequence", [list, tuple])
def test_batch_object_multi_target_reference_sequences(
    sequence: Callable[[List[uuid.UUID]], Sequence[uuid.UUID]],
) -> None:
    to = ReferenceToMulti(target_collection="Target", uuids=sequence(UUIDS))
    (ref,) = _properties(to).multi_target_ref_props
    assert list(ref.uuids) == [str(u) for u in UUIDS]


@pytest.mark.parametrize("single", [UUIDS[0], str(UUIDS[0])])
def test_batch_object_multi_target_reference_single_uuid(single: UUID) -> None:
    to = ReferenceToMulti(target_collection="Target", uuids=single)
    (ref,) = _properties(to).multi_target_ref_props
    assert list(ref.uuids) == [str(UUIDS[0])]
