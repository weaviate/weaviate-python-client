import uuid
from typing import Sequence

import grpc
import pytest
from pytest_httpserver import HTTPServer

import weaviate
from mock_tests.conftest import MOCK_IP, MOCK_PORT, MOCK_PORT_GRPC
from weaviate.classes.query import Filter
from weaviate.proto.v1 import search_get_pb2, weaviate_pb2_grpc
from weaviate.types import UUID


@pytest.mark.asyncio
@pytest.mark.parametrize("async_client", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("as_tuple", [False, True], ids=["list", "tuple"])
@pytest.mark.parametrize("method", ["contains_any", "contains_all", "contains_none"])
@pytest.mark.parametrize(
    "values",
    [
        pytest.param(["00000000-0000-0000-0000-000000000001", uuid.UUID(int=2)], id="string-first"),
        pytest.param([uuid.UUID(int=1), "00000000-0000-0000-0000-000000000002"], id="uuid-first"),
        pytest.param(
            [
                "00000000-0000-0000-0000-000000000001",
                "00000000-0000-0000-0000-000000000002",
            ],
            id="strings",
        ),
        pytest.param([uuid.UUID(int=1), uuid.UUID(int=2)], id="uuids"),
    ],
)
async def test_uuid_property_filter_values(
    weaviate_mock: HTTPServer,
    start_grpc_server: grpc.Server,
    async_client: bool,
    as_tuple: bool,
    method: str,
    values: Sequence[UUID],
) -> None:
    requests: list[search_get_pb2.SearchRequest] = []

    class SearchService(weaviate_pb2_grpc.WeaviateServicer):
        def Search(
            self, request: search_get_pb2.SearchRequest, context: grpc.ServicerContext
        ) -> search_get_pb2.SearchReply:
            requests.append(request)
            return search_get_pb2.SearchReply()

    weaviate_pb2_grpc.add_WeaviateServicer_to_server(SearchService(), start_grpc_server)
    factory = weaviate.use_async_with_local if async_client else weaviate.connect_to_local
    client = factory(host=MOCK_IP, port=MOCK_PORT, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True)
    try:
        filter_ = getattr(Filter.by_property("ids"), method)(tuple(values) if as_tuple else values)
        if isinstance(client, weaviate.WeaviateAsyncClient):
            await client.connect()
            await client.collections.use("Test").query.fetch_objects(filters=filter_)
        else:
            client.collections.use("Test").query.fetch_objects(filters=filter_)
    finally:
        if isinstance(client, weaviate.WeaviateAsyncClient):
            await client.close()
        else:
            client.close()

    assert len(requests) == 1
    assert requests[0].filters.HasField("value_text_array")
    assert list(requests[0].filters.value_text_array.values) == [
        "00000000-0000-0000-0000-000000000001",
        "00000000-0000-0000-0000-000000000002",
    ]
