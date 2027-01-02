import datetime
import json
import struct
import uuid
from typing import Any, Dict, List, Literal

import grpc
import numpy as np
import pandas as pd
import pytest
from pytest_httpserver import HTTPServer
from werkzeug import Request, Response

import weaviate
import weaviate.classes as wvc
from weaviate import __version__ as client_version
from mock_tests.conftest import (
    MOCK_IP,
    MOCK_PORT,
    MOCK_PORT_GRPC,
    MOCK_SERVER_CONNECTION_PARAMS,
    MockMetadataCaptureWeaviateService,
    MockRetriesWeaviateService,
)
from weaviate.backup.backup import BackupStorage
from weaviate.collections.classes.config_methods import _collection_config_from_json
from weaviate.collections.classes.config import (
    BM25Config,
    CollectionConfig,
    InvertedIndexConfig,
    MultiTenancyConfig,
    ReplicationConfig,
    ReplicationDeletionStrategy,
    ShardingConfig,
    ShardStatus,
    StopwordsConfig,
    StopwordsPreset,
    VectorDistances,
    VectorIndexConfigFlat,
    VectorIndexType,
    Vectorizers,
)
from weaviate.connect.base import ConnectionParams, ProtocolParams
from weaviate.connect.integrations import _IntegrationConfig
from weaviate.exceptions import (
    BackupCanceledError,
    InsufficientPermissionsError,
    UnexpectedStatusCodeError,
    WeaviateStartUpError,
    WeaviateUnsupportedFeatureError,
)
from weaviate.proto.v1 import base_pb2, search_get_pb2, weaviate_pb2_grpc

ACCESS_TOKEN = "HELLO!IamAnAccessToken"
REFRESH_TOKEN = "UseMeToRefreshYourAccessToken"


@pytest.mark.parametrize("operation", ["insert", "update", "replace"])
@pytest.mark.parametrize(
    "multi_vector",
    [
        [[0.5, 0.25], [0.75, 1.0]],
        [
            np.array([0.5, 0.25], dtype=np.float32),
            np.array([0.75, 1.0], dtype=np.float32),
        ],
        np.array([[0.5, 0.25], [0.75, 1.0]], dtype=np.float32),
    ],
    ids=["lists", "numpy-rows", "numpy-matrix"],
)
def test_named_multi_vector_write(
    weaviate_no_auth_mock: HTTPServer,
    weaviate_client: weaviate.WeaviateClient,
    operation: str,
    multi_vector: Any,
) -> None:
    collection = weaviate_client.collections.use("Test")
    object_id = uuid.uuid4()
    methods = {"insert": "POST", "update": "PATCH", "replace": "PUT"}
    path = "/v1/objects" if operation == "insert" else f"/v1/objects/Test/{object_id}"
    weaviate_no_auth_mock.expect_request(
        path,
        method=methods[operation],
        json={
            "class": "Test",
            **({"id": str(object_id)} if operation != "update" else {}),
            "properties": {},
            "vectors": {"regular": [0.5, 0.25], "colbert": [[0.5, 0.25], [0.75, 1.0]]},
        },
    ).respond_with_json({})
    getattr(collection.data, operation)(
        uuid=object_id,
        properties={},
        vector={"regular": [0.5, 0.25], "colbert": multi_vector},
    )
    weaviate_no_auth_mock.check_assertions()


@pytest.mark.parametrize("operation", ["insert", "update", "replace"])
@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("series_rows", [False, True], ids=["numpy-rows", "indexed-single-row"])
@pytest.mark.asyncio
async def test_named_pandas_vector_write(
    weaviate_no_auth_mock: HTTPServer,
    start_grpc_server: grpc.Server,
    operation: str,
    asynchronous: bool,
    series_rows: bool,
) -> None:
    object_id = uuid.uuid4()
    methods = {"insert": "POST", "update": "PATCH", "replace": "PUT"}
    path = "/v1/objects" if operation == "insert" else f"/v1/objects/Test/{object_id}"
    rows = [[0.5, 0.25]] if series_rows else [[0.5, 0.25], [0.75, 1.0]]
    weaviate_no_auth_mock.expect_request(
        path,
        method=methods[operation],
        json={
            "class": "Test",
            **({"id": str(object_id)} if operation != "update" else {}),
            "properties": {},
            "vectors": {"regular": [1.0, 2.0], "colbert": rows},
        },
    ).respond_with_json({})
    vectors: Any = {
        "regular": pd.Series([1.0, 2.0], index=[7, 3]),
        "colbert": pd.Series([np.array(rows[0])], index=[9])
        if series_rows
        else [np.array(row) for row in rows],
    }
    if asynchronous:
        async with weaviate.use_async_with_local(
            port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC
        ) as client:
            await getattr(client.collections.use("Test").data, operation)(
                uuid=object_id, properties={}, vector=vectors
            )
    else:
        with weaviate.connect_to_local(
            port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC
        ) as sync_client:
            getattr(sync_client.collections.use("Test").data, operation)(
                uuid=object_id, properties={}, vector=vectors
            )
    weaviate_no_auth_mock.check_assertions()


def test_insufficient_permissions(
    weaviate_mock: HTTPServer, start_grpc_server: grpc.Server
) -> None:
    weaviate_mock.expect_request("/v1/schema/Test").respond_with_json(
        response_json={"error": [{"message": "this is an error"}]}, status=403
    )

    client = weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    )
    collection = client.collections.use("Test")

    with pytest.raises(InsufficientPermissionsError) as e1:
        collection.config.get()
    assert "this is an error" in e1.value.message

    with pytest.raises(UnexpectedStatusCodeError) as e2:
        collection.config.get()
    assert e2.value.status_code == 403

    weaviate_mock.check_assertions()


@pytest.mark.parametrize("version,supported", [("1.31.0", False), ("1.32.0", True)])
def test_min_version(
    ready_mock: HTTPServer, start_grpc_server: grpc.Server, version: str, supported: bool
) -> None:
    ready_mock.expect_request("/v1/meta").respond_with_json({"version": version})
    if supported:
        client = weaviate.connect_to_local(
            port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
        )
        assert client.is_connected()
        client.close()
    else:
        with pytest.raises(WeaviateStartUpError) as e:
            weaviate.connect_to_local(
                port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
            )
        assert "1.32.0 or higher" in e.value.message
    ready_mock.check_assertions()


@pytest.mark.asyncio
@pytest.mark.parametrize("version,supported", [("1.31.0", False), ("1.32.0", True)])
async def test_min_version_async(
    ready_mock: HTTPServer, start_grpc_server: grpc.Server, version: str, supported: bool
) -> None:
    ready_mock.expect_request("/v1/meta").respond_with_json({"version": version})
    client = weaviate.use_async_with_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    )
    try:
        if supported:
            await client.connect()
            assert client.is_connected()
        else:
            with pytest.raises(WeaviateStartUpError) as e:
                await client.connect()
            assert "1.32.0 or higher" in e.value.message
    finally:
        await client.close()
    ready_mock.check_assertions()


@pytest.mark.asyncio
async def test_preconnect_collection_query_builder_uses_connected_server_version(
    ready_mock: HTTPServer,
) -> None:
    server_version = "1.36.7"
    ready_mock.expect_request("/v1/meta").respond_with_json({"version": server_version})
    client = weaviate.use_async_with_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    )
    collection = client.collections.use("Test")

    async with client:
        assert str(collection.query._query._weaviate_version) == server_version


def test_preconnect_collection_aggregate_builder_uses_connected_server_version(
    ready_mock: HTTPServer,
) -> None:
    server_version = "1.36.7"
    ready_mock.expect_request("/v1/meta").respond_with_json({"version": server_version})
    client = weaviate.WeaviateClient(MOCK_SERVER_CONNECTION_PARAMS, skip_init_checks=True)
    collection = client.collections.use("Test")

    with client:
        assert str(collection.aggregate._grpc._weaviate_version) == server_version


def test_closed_connection(weaviate_auth_mock: HTTPServer, start_grpc_server: grpc.Server) -> None:
    client = weaviate.WeaviateClient(
        ConnectionParams(
            grpc=ProtocolParams(host=MOCK_IP, port=MOCK_PORT_GRPC, secure=False),
            http=ProtocolParams(host=MOCK_IP, port=MOCK_PORT, secure=False),
        )
    )
    with pytest.raises(weaviate.exceptions.WeaviateClosedClientError):
        client.collections.list_all()
    with pytest.raises(weaviate.exceptions.WeaviateClosedClientError):
        collection = client.collections.use("Test")
        collection.query.fetch_objects()
    with pytest.raises(weaviate.exceptions.WeaviateClosedClientError):
        collection = client.collections.use("Test")
        collection.data.insert_many([{}])


def test_missing_multi_tenancy_config(
    weaviate_mock: HTTPServer, start_grpc_server: grpc.Server
) -> None:
    vic = VectorIndexConfigFlat(
        quantizer=None,
        distance_metric=VectorDistances.COSINE,
        vector_cache_max_objects=10,
        multi_vector=None,
    )
    vic.distance = vic.distance_metric  # type: ignore
    response_json = CollectionConfig(
        name="Test",
        description="",
        generative_config=None,
        reranker_config=None,
        vectorizer_config=None,
        vector_config=None,
        object_ttl_config=None,
        inverted_index_config=InvertedIndexConfig(
            bm25=BM25Config(b=0, k1=0),
            cleanup_interval_seconds=0,
            index_null_state=False,
            index_property_length=False,
            index_timestamps=False,
            stopwords=StopwordsConfig(preset=StopwordsPreset.NONE, additions=[], removals=[]),
        ),
        multi_tenancy_config=MultiTenancyConfig(
            enabled=True, auto_tenant_creation=False, auto_tenant_activation=False
        ),
        sharding_config=ShardingConfig(
            virtual_per_physical=0,
            desired_count=0,
            actual_count=0,
            desired_virtual_count=0,
            actual_virtual_count=0,
            key="",
            strategy="",
            function="",
        ),
        properties=[],
        references=[],
        replication_config=ReplicationConfig(
            factor=0,
            async_enabled=False,
            deletion_strategy=ReplicationDeletionStrategy.NO_AUTOMATED_RESOLUTION,
        ),
        vector_index_config=vic,
        vector_index_type=VectorIndexType.FLAT,
        vectorizer=Vectorizers.NONE,
    ).to_dict()

    weaviate_mock.expect_request("/v1/schema/TestTrue").respond_with_json(
        response_json=response_json, status=200
    )
    client = weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    )
    collection = client.collections.use("TestTrue")
    conf = collection.config.get()
    assert conf.multi_tenancy_config.enabled is True

    # Delete the missing configuration for multy tenancy
    response_json["name"] = "TestFalse"
    del response_json["multiTenancyConfig"]
    weaviate_mock.expect_request("/v1/schema/TestFalse").respond_with_json(
        response_json=response_json, status=200
    )
    client = weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    )
    collection = client.collections.use("TestFalse")

    conf = collection.config.get()
    assert conf.multi_tenancy_config.enabled is False


def test_return_from_bind_module(
    weaviate_auth_mock: HTTPServer, start_grpc_server: grpc.Server
) -> None:
    config = wvc.config.Configure

    # point of this test is to check if the return from the bind module is correctly parsed. There is no skip and vectorizePropertyName present
    prop_modconf: Dict[str, Any] = {"multi2vec-bind": {}}

    hnsw_config = config.VectorIndex.hnsw(
        1, VectorDistances.COSINE, 1, 1, 1, 1, 1, None, 1, 1, 1
    )._to_dict()
    hnsw_config["skip"] = True
    ii_config = config.inverted_index(
        1, 1, 1, True, True, True, StopwordsPreset.EN, [], []
    )._to_dict()
    schema = {
        "class": "TestBindCollection",
        "properties": [
            {
                "dataType": ["text"],
                "name": "name",
                "indexFilterable": False,
                "indexSearchable": False,
                "moduleConfig": prop_modconf,
            },
        ],
        "vectorIndexConfig": hnsw_config,
        "vectorIndexType": "hnsw",
        "invertedIndexConfig": ii_config,
        "multiTenancyConfig": config.multi_tenancy()._to_dict(),
        "vectorizer": "multi2vec-bind",
        "replicationConfig": {"factor": 2, "asyncEnabled": False},
        "moduleConfig": {"multi2vec-bind": {}},
    }
    weaviate_auth_mock.expect_request("/v1/schema/TestBindCollection").respond_with_json(
        response_json=schema, status=200
    )
    client = weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    )
    collection = client.collections.use("TestBindCollection")
    conf = collection.config.get()

    assert conf.properties[0].vectorizer_config is not None
    assert not conf.properties[0].vectorizer_config.skip
    assert not conf.properties[0].vectorizer_config.vectorize_property_name


@pytest.mark.parametrize(
    "integrations,headers",
    [
        (wvc.config.Integrations.cohere(api_key="key"), {"X-Cohere-Api-Key": "key"}),
        (
            wvc.config.Integrations.cohere(
                api_key="key", requests_per_minute_embeddings=50, base_url="http://some-url.com"
            ),
            {
                "X-Cohere-Api-Key": "key",
                "X-Cohere-Ratelimit-RequestPM-Embedding": "50",
                "X-Cohere-Baseurl": "http://some-url.com",
            },
        ),
        ([wvc.config.Integrations.cohere(api_key="key")], {"X-Cohere-Api-Key": "key"}),
        (
            [
                wvc.config.Integrations.cohere(api_key="key"),
                wvc.config.Integrations.openai(api_key="key2"),
            ],
            {"X-Cohere-Api-Key": "key", "X-Openai-Api-Key": "key2"},
        ),
        (
            [
                wvc.config.Integrations.voyageai(
                    api_key="key", base_url="http://some-url.com", requests_per_minute_embeddings=50
                )
            ],
            {
                "X-Voyageai-Api-Key": "key",
                "X-Voyageai-Ratelimit-RequestPM-Embedding": "50",
                "X-Voyageai-Baseurl": "http://some-url.com",
            },
        ),
        (
            [
                wvc.config.Integrations.jinaai(
                    api_key="key", base_url="http://some-url.com", requests_per_minute_embeddings=50
                )
            ],
            {
                "X-Jinaai-Api-Key": "key",
                "X-Jinaai-Ratelimit-RequestPM-Embedding": "50",
                "X-Jinaai-Baseurl": "http://some-url.com",
            },
        ),
    ],
)
def test_integration_config(
    weaviate_no_auth_mock: HTTPServer,
    start_grpc_server: grpc.Server,
    integrations: _IntegrationConfig,
    headers: Dict[str, Any],
) -> None:
    client = weaviate.connect_to_local(
        port=MOCK_PORT,
        host=MOCK_IP,
        grpc_port=MOCK_PORT_GRPC,
    )

    client.integrations.configure(integrations)

    weaviate_no_auth_mock.expect_request("/v1/schema", headers=headers).respond_with_json(
        status=200, response_json={"classes": []}
    )

    client.collections.list_all()  # return is irrelevant
    weaviate_no_auth_mock.check_assertions()


def test_year_zero(year_zero_collection: weaviate.collections.Collection) -> None:
    with pytest.warns(UserWarning) as recwarn:
        objs = year_zero_collection.query.fetch_objects().objects
        assert objs[0].properties["date"] == datetime.datetime.min

        assert str(recwarn[0].message).startswith("Con004")


def test_empty_date(empty_date_collection: weaviate.collections.Collection) -> None:
    with pytest.warns(UserWarning) as recwarn:
        objs = empty_date_collection.query.fetch_objects().objects
        assert objs[0].properties["date"] is None
        assert objs[0].properties["dates"] == [
            None,
            datetime.datetime(2023, 1, 15, 14, 30, 45, 123456, tzinfo=datetime.timezone.utc),
        ]

        assert str(recwarn[0].message).startswith("Con006")


@pytest.mark.parametrize("output", ["minimal", "verbose"])
def test_node_with_timeout(
    httpserver: HTTPServer, start_grpc_server: grpc.Server, output: Literal["minimal", "verbose"]
) -> None:
    httpserver.expect_request("/v1/.well-known/ready").respond_with_json({})
    httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.34"})

    httpserver.expect_request("/v1/nodes").respond_with_json(
        status=200,
        response_json={"nodes": [{"status": "TIMEOUT", "shards": None, "name": "node1"}]},
    )

    client = weaviate.connect_to_local(
        port=MOCK_PORT,
        host=MOCK_IP,
        grpc_port=MOCK_PORT_GRPC,
    )

    nodes = client.cluster.nodes(output=output)
    assert nodes[0].status == "TIMEOUT"


def test_cluster_statistics(httpserver: HTTPServer, start_grpc_server: grpc.Server) -> None:
    httpserver.expect_request("/v1/.well-known/ready").respond_with_json({})
    httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.34"})
    httpserver.expect_request("/v1/cluster/statistics").respond_with_json(
        {
            "statistics": [
                {
                    "candidates": {},
                    "dbLoaded": True,
                    "initialLastAppliedIndex": 119,
                    "isVoter": True,
                    "leaderAddress": "172.16.11.11:8300",
                    "leaderId": "weaviate-0",
                    "name": "weaviate-0",
                    "open": True,
                    "raft": {
                        "appliedIndex": "144",
                        "commitIndex": "144",
                        "fsmPending": "0",
                        "lastContact": "0",
                        "lastLogIndex": "144",
                        "lastLogTerm": "31",
                        "latestConfiguration": [
                            {"address": "172.16.11.11:8300", "id": "weaviate-0", "suffrage": 0}
                        ],
                        "latestConfigurationIndex": "0",
                        "numPeers": "2",
                        "state": "Leader",
                        "term": "31",
                    },
                    "ready": True,
                    "status": "HEALTHY",
                }
            ],
            "synchronized": True,
        }
    )

    client = weaviate.connect_to_local(
        port=MOCK_PORT,
        host=MOCK_IP,
        grpc_port=MOCK_PORT_GRPC,
    )
    client.connect()

    stats = client.cluster.statistics()
    assert stats.synchronized is True
    assert len(stats.statistics) == 1
    assert stats.statistics[0].name == "weaviate-0"
    assert stats.statistics[0].status == "HEALTHY"
    assert stats.statistics[0].raft.state == "Leader"


def test_backup_cancel_while_create_and_restore(
    weaviate_no_auth_mock: HTTPServer, start_grpc_server: grpc.Server
) -> None:
    client = weaviate.connect_to_local(
        port=MOCK_PORT,
        host=MOCK_IP,
        grpc_port=MOCK_PORT_GRPC,
    )

    backup_id = "id"

    weaviate_no_auth_mock.expect_request("/v1/backups/filesystem").respond_with_json(
        {
            "collections": ["backupTest"],
            "status": "STARTED",
            "path": "path",
            "id": backup_id,
        }
    )
    weaviate_no_auth_mock.expect_request("/v1/backups/filesystem/" + backup_id).respond_with_json(
        {
            "collections": ["backupTest"],
            "status": "CANCELED",
            "path": "path",
            "id": backup_id,
        }
    )

    weaviate_no_auth_mock.expect_request(
        "/v1/backups/filesystem/" + backup_id + "/restore"
    ).respond_with_json(
        {
            "collections": ["backupTest"],
            "status": "CANCELED",
            "path": "path",
            "id": backup_id,
        }
    )

    with pytest.raises(BackupCanceledError):
        client.backup.create(
            backup_id=backup_id,
            backend=BackupStorage.FILESYSTEM,
            wait_for_completion=True,
        )

    with pytest.raises(BackupCanceledError):
        client.backup.restore(
            backup_id=backup_id,
            backend=BackupStorage.FILESYSTEM,
            wait_for_completion=True,
        )


def test_backup_create_include_roles_users(
    weaviate_no_auth_mock: HTTPServer, start_grpc_server: grpc.Server
) -> None:
    client = weaviate.connect_to_local(port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC)
    bodies: List[Dict[str, Any]] = []

    def handler(request: Request) -> Response:
        bodies.append(request.get_json())
        return Response(json.dumps({"status": "STARTED", "path": "path", "id": "id"}))

    weaviate_no_auth_mock.expect_request(
        "/v1/backups/filesystem", method="POST"
    ).respond_with_handler(handler)

    client.backup.create(backup_id="id", backend=BackupStorage.FILESYSTEM)
    assert "includeRoles" not in bodies[0] and "includeUsers" not in bodies[0]

    # the mock reports 1.36, below the 1.40 minimum
    with pytest.raises(WeaviateUnsupportedFeatureError):
        client.backup.create(backup_id="id", backend=BackupStorage.FILESYSTEM, include_roles="r")


def test_backup_create_include_roles_users_sent(
    httpserver: HTTPServer, start_grpc_server: grpc.Server
) -> None:
    httpserver.expect_request("/v1/.well-known/ready").respond_with_json({})
    httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.40.0"})
    bodies: List[Dict[str, Any]] = []

    def handler(request: Request) -> Response:
        bodies.append(request.get_json())
        return Response(json.dumps({"status": "STARTED", "path": "path", "id": "id"}))

    httpserver.expect_request("/v1/backups/filesystem", method="POST").respond_with_handler(handler)

    client = weaviate.connect_to_local(port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC)
    client.backup.create(
        backup_id="id",
        backend=BackupStorage.FILESYSTEM,
        include_roles="r",
        include_users=["u1", "u2"],
    )
    assert bodies[0]["includeRoles"] == ["r"]
    assert bodies[0]["includeUsers"] == ["u1", "u2"]


def test_grpc_retry_logic(
    retries: tuple[weaviate.collections.Collection, MockRetriesWeaviateService],
) -> None:
    collection = retries[0]
    service = retries[1]

    with pytest.raises(weaviate.exceptions.WeaviateQueryError):
        # checks first call correctly handles INTERNAL error
        collection.query.fetch_objects()

    # should perform one retry and then succeed subsequently
    objs = collection.query.fetch_objects().objects
    assert len(objs) == 1
    assert objs[0].properties["name"] == "test"
    assert service.search_count == 2

    with pytest.raises(weaviate.exceptions.WeaviateTenantGetError):
        # checks first call correctly handles error that isn't UNAVAILABLE
        collection.tenants.get()

    # should perform one retry and then succeed subsequently
    tenants = list(collection.tenants.get().values())
    assert len(tenants) == 1
    assert tenants[0].name == "tenant1"
    assert service.tenants_count == 2


def test_grpc_forbidden_exception(forbidden: weaviate.collections.Collection) -> None:
    with pytest.raises(weaviate.exceptions.InsufficientPermissionsError):
        forbidden.query.fetch_objects()

    with pytest.raises(weaviate.exceptions.InsufficientPermissionsError):
        forbidden.tenants.get()

    with pytest.raises(weaviate.exceptions.InsufficientPermissionsError):
        forbidden.data.delete_many(where=wvc.query.Filter.by_property("name").equal("test"))

    with pytest.raises(weaviate.exceptions.InsufficientPermissionsError):
        forbidden.data.insert_many([{"name": "test"}])


def test_collection_exists(weaviate_mock: HTTPServer) -> None:
    non_existing = "NonExistingCollection"
    erroring = "ErroringCollection"
    weaviate_mock.expect_request(f"/v1/schema/{non_existing}").respond_with_json(
        response_json={"error": [{"message": "collection not found"}]}, status=404
    )
    weaviate_mock.expect_request(f"/v1/schema/{erroring}").respond_with_json(
        response_json={"error": [{"message": "this is an error"}]}, status=500
    )

    with weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    ) as client:
        assert not client.collections.exists(non_existing)
        with pytest.raises(weaviate.exceptions.WeaviateInvalidInputError):
            client.collections.exists("")
        with pytest.raises(weaviate.exceptions.UnexpectedStatusCodeError) as e:
            client.collections.exists(erroring)
            assert e.value.status_code == 500


@pytest.mark.asyncio
async def test_async_collection_exists(weaviate_mock: HTTPServer) -> None:
    non_existing = "NonExistingCollection"
    erroring = "ErroringCollection"
    weaviate_mock.expect_request(f"/v1/schema/{non_existing}").respond_with_json(
        response_json={"error": [{"message": "collection not found"}]}, status=404
    )
    weaviate_mock.expect_request(f"/v1/schema/{erroring}").respond_with_json(
        response_json={"error": [{"message": "this is an error"}]}, status=500
    )

    async with weaviate.use_async_with_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    ) as client:
        assert not await client.collections.use(non_existing).exists()
        with pytest.raises(weaviate.exceptions.UnexpectedStatusCodeError) as e:
            await client.collections.use(erroring).exists()
        assert e.value.status_code == 500


def test_delete_vector_index(weaviate_mock: HTTPServer) -> None:
    # the collection name is capitalized by the client before it hits the path
    weaviate_mock.expect_request(
        "/v1/schema/Test/vectors/vec/index", method="DELETE"
    ).respond_with_json(response_json={}, status=200)
    weaviate_mock.expect_request(
        "/v1/schema/Test/vectors/missing/index", method="DELETE"
    ).respond_with_json(
        response_json={"error": [{"message": "vector index missing not found"}]}, status=422
    )
    weaviate_mock.expect_request(
        "/v1/schema/Test/vectors/disabled/index", method="DELETE"
    ).respond_with_json(
        response_json={
            "error": [
                {
                    "message": "alter schema drop vector index endpoint is experimental and disabled by default"
                }
            ]
        },
        status=500,
    )

    with weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    ) as client:
        assert client.collections.use("test").config.delete_vector_index("vec") is None

        # a non-OK answer (e.g. unknown vector name) surfaces as UnexpectedStatusCodeError
        with pytest.raises(weaviate.exceptions.UnexpectedStatusCodeError) as e:
            client.collections.use("test").config.delete_vector_index("missing")
        assert e.value.status_code == 422

        # a disabled experimental endpoint answers 500; the server message must reach the
        # exception rather than being masked as a missing vector
        with pytest.raises(weaviate.exceptions.UnexpectedStatusCodeError) as disabled:
            client.collections.use("test").config.delete_vector_index("disabled")
        assert disabled.value.status_code == 500
        assert "experimental and disabled by default" in disabled.value.message

        with pytest.raises(weaviate.exceptions.WeaviateInvalidInputError):
            client.collections.use("test").config.delete_vector_index(42)  # type: ignore[arg-type]


def test_get_shards_parses_all_statuses(weaviate_mock: HTTPServer) -> None:
    weaviate_mock.expect_request("/v1/schema/Test/shards", method="GET").respond_with_json(
        response_json=[
            {
                "name": "shard1",
                "status": "UNAVAILABLE",
                "vectorQueueSize": 0,
                "per_node_status": {"node1": "READY", "node2": "UNAVAILABLE"},
            },
            {"name": "shard2", "status": "RECOVERING", "vectorQueueSize": 3},
        ],
        status=200,
    )

    with weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    ) as client:
        shards = client.collections.use("test").config.get_shards()

    assert shards == [
        ShardStatus(
            name="shard1",
            status="UNAVAILABLE",
            vector_queue_size=0,
            per_node_status={"node1": "READY", "node2": "UNAVAILABLE"},
        ),
        ShardStatus(name="shard2", status="RECOVERING", vector_queue_size=3, per_node_status=None),
    ]


def test_create_from_dict_skips_dropped_vectors(weaviate_mock: HTTPServer) -> None:
    """Entries with vectorIndexType "none" cannot be re-created and are stripped before the POST."""
    bodies: List[Dict[str, Any]] = []

    def handler(request: Request) -> Response:
        body = request.get_json()
        bodies.append(body)
        return Response(json.dumps({"class": body["class"]}), content_type="application/json")

    weaviate_mock.expect_request("/v1/schema", method="POST").respond_with_handler(handler)

    hnsw_entry = {"vectorizer": {"none": {}}, "vectorIndexType": "hnsw", "vectorIndexConfig": {}}
    dropped_entry = {"vectorizer": {"none": {}}, "vectorIndexType": "none"}

    with weaviate.connect_to_local(
        port=MOCK_PORT, host=MOCK_IP, grpc_port=MOCK_PORT_GRPC, skip_init_checks=True
    ) as client:
        with pytest.warns(UserWarning, match=r"Col001.*dropped"):
            client.collections.create_from_dict(
                {
                    "class": "TestDropped",
                    "vectorConfig": {"dropped": dropped_entry, "kept": hnsw_entry},
                }
            )
        assert bodies[-1]["vectorConfig"] == {"kept": hnsw_entry}

        # a create whose vectorConfig would end up empty is rejected: the server would treat it
        # as a legacy collection and apply its default vector index
        requests_before = len(bodies)
        with pytest.raises(weaviate.exceptions.WeaviateInvalidInputError, match="legacy"):
            client.collections.create_from_dict(
                {"class": "TestAllDropped", "vectorConfig": {"only": dropped_entry}}
            )
        assert len(bodies) == requests_before

        # once the drops finished, the export carries no vectorConfig and no "none" markers at
        # all; create_from_config must still reject it rather than post a legacy-style schema
        cleaned_up_export = _collection_config_from_json(
            {
                "class": "TestAllDroppedCleanedUp",
                "properties": [],
                "invertedIndexConfig": {
                    "bm25": {"b": 0.75, "k1": 1.2},
                    "cleanupIntervalSeconds": 60,
                    "stopwords": {"preset": "en", "additions": None, "removals": None},
                },
                "multiTenancyConfig": {"enabled": False},
                "replicationConfig": {"factor": 1, "deletionStrategy": "NoAutomatedResolution"},
                "shardingConfig": {
                    "virtualPerPhysical": 128,
                    "desiredCount": 1,
                    "actualCount": 1,
                    "desiredVirtualCount": 128,
                    "actualVirtualCount": 128,
                    "key": "_id",
                    "strategy": "hash",
                    "function": "murmur3",
                },
            }
        )
        with pytest.raises(weaviate.exceptions.WeaviateInvalidInputError, match="legacy"):
            client.collections.create_from_config(cleaned_up_export)
        assert len(bodies) == requests_before


def test_grpc_client_version_header(
    metadata_capture_collection: tuple[
        weaviate.collections.Collection, MockMetadataCaptureWeaviateService
    ],
) -> None:
    collection, service = metadata_capture_collection
    collection.query.fetch_objects()

    assert "x-weaviate-client" in service.captured_metadata
    expected = f"weaviate-client-python/{client_version}-sync"
    assert service.captured_metadata["x-weaviate-client"] == expected


def test_include_vector_returns_legacy_and_named_vectors(
    weaviate_client: weaviate.WeaviateClient, start_grpc_server: grpc.Server
) -> None:
    # A collection created with a legacy vectorizer can get named vectors with
    # `collection.config.add_vector()`. For `include_vector=True` the server then returns the
    # legacy vector in `vector_bytes` and every named vector in `vectors`.
    class MockWeaviateService(weaviate_pb2_grpc.WeaviateServicer):
        def Search(
            self, request: search_get_pb2.SearchRequest, context: grpc.ServicerContext
        ) -> search_get_pb2.SearchReply:
            assert request.metadata.vector
            return search_get_pb2.SearchReply(
                results=[
                    search_get_pb2.SearchResult(
                        metadata=search_get_pb2.MetadataResult(
                            vector_bytes=struct.pack("2f", 1.0, 2.0),
                            vectors=[
                                base_pb2.Vectors(
                                    name="named",
                                    vector_bytes=struct.pack("3f", 3.0, 4.0, 5.0),
                                    type=base_pb2.Vectors.VECTOR_TYPE_SINGLE_FP32,
                                )
                            ],
                        )
                    )
                ]
            )

    weaviate_pb2_grpc.add_WeaviateServicer_to_server(MockWeaviateService(), start_grpc_server)
    collection = weaviate_client.collections.use("MixedVectorsCollection")

    obj = collection.query.fetch_objects(include_vector=True).objects[0]
    assert obj.vector == {"default": [1.0, 2.0], "named": [3.0, 4.0, 5.0]}
