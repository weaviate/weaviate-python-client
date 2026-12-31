"""Namespaces against ci/docker-compose-namespaces-cluster.yml: three nodes, Weaviate 1.41.1+."""

from typing import Dict, Generator, List

import pytest

import weaviate
from integration.namespaces_util import (
    CLUSTER_PORTS,
    Connect,
    MakeNamespace,
    client_connector,
    eventually,
    namespace_maker,
    namespaced_user,
    skip_unless_supported,
    unique_name,
    wait_for,
)
from weaviate.classes.config import Configure, ConsistencyLevel
from weaviate.exceptions import (
    UnexpectedStatusCodeError,
    WeaviateConnectionError,
    WeaviateStartUpError,
)
from weaviate.namespaces.models import Namespace

NODES = ["node1", "node2", "node3"]


@pytest.fixture
def connect() -> Generator[Connect, None, None]:
    yield from client_connector()


@pytest.fixture
def operators(connect: Connect) -> List[weaviate.WeaviateClient]:
    """One global-operator client per node, node1 first."""
    try:
        clients = [connect(ports=ports) for ports in CLUSTER_PORTS]
    except (WeaviateConnectionError, WeaviateStartUpError):
        pytest.skip("The three-node namespaced cluster runs only for Weaviate 1.41.1 and later")
    skip_unless_supported(clients[0], minimum=(1, 41, 1))
    return clients


@pytest.fixture
def operator(operators: List[weaviate.WeaviateClient]) -> weaviate.WeaviateClient:
    return operators[0]


@pytest.fixture
def make_namespace(operator: weaviate.WeaviateClient) -> Generator[MakeNamespace, None, None]:
    make, cleanup = namespace_maker(operator)
    yield make
    cleanup()


def _replicas(operator: weaviate.WeaviateClient, collection: str) -> Dict[str, List[str]]:
    state = operator.cluster.query_sharding_state(collection=collection)
    assert state is not None
    return {shard.name: sorted(shard.replicas) for shard in state.shards}


def _wait_for_state(operators: List[weaviate.WeaviateClient], name: str, state: str) -> None:
    def every_node_reports() -> bool:
        for client in operators:
            ns = client.namespaces.get(name=name)
            if ns is None or ns.state != state:
                return False
        return True

    wait_for(every_node_reports)


def test_create_picks_up_to_maximum_factor(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    name = make_namespace()

    ns = operator.namespaces.get(name=name)

    assert ns is not None
    assert sorted(ns.home_nodes) == NODES


@pytest.mark.parametrize(
    "home_nodes",
    [["node1", "node1"], ["node1", "not-a-node"], [f"node-{i}" for i in range(65)]],
    ids=["duplicate", "unknown", "65-entries"],
)
def test_create_refuses_invalid_home_node_lists(
    operator: weaviate.WeaviateClient, home_nodes: List[str]
) -> None:
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.namespaces.create(name=unique_name("bad"), home_nodes=home_nodes)
    assert exc.value.status_code == 422


def test_collections_and_tenants_use_home_nodes(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace(home_nodes=["node2"])
    alice, _ = namespaced_user(operator, connect, name, ports=CLUSTER_PORTS[0])

    eventually(lambda: alice.collections.create("Movies"))
    shows = alice.collections.create(
        "Shows", multi_tenancy_config=Configure.multi_tenancy(enabled=True)
    )
    shows.tenants.create(["t1", "t2", "t3"])

    assert list(_replicas(operator, f"{name}:Movies").values()) == [["node2"]]
    assert _replicas(operator, f"{name}:Shows") == {t: ["node2"] for t in ("t1", "t2", "t3")}


def test_replication_factor_is_limited_by_home_nodes(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace(home_nodes=["node1", "node3"])
    alice, _ = namespaced_user(operator, connect, name, ports=CLUSTER_PORTS[0])

    eventually(
        lambda: alice.collections.create("Rf2", replication_config=Configure.replication(factor=2))
    )
    assert list(_replicas(operator, f"{name}:Rf2").values()) == [["node1", "node3"]]

    with pytest.raises(UnexpectedStatusCodeError, match="exceeds the 2 home node") as exc:
        alice.collections.create("Rf3", replication_config=Configure.replication(factor=3))
    assert exc.value.status_code == 422


def test_update_cannot_shrink_below_replication_factor(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace(home_nodes=["node1", "node3"])
    alice, _ = namespaced_user(operator, connect, name, ports=CLUSTER_PORTS[0])
    eventually(
        lambda: alice.collections.create("Rf2", replication_config=Configure.replication(factor=2))
    )

    with pytest.raises(UnexpectedStatusCodeError, match="fewer than the replication factor") as exc:
        operator.namespaces.update(name=name, home_nodes=["node1"])
    assert exc.value.status_code == 422

    ns = operator.namespaces.get(name=name)
    assert ns is not None and ns.home_nodes == ["node1", "node3"]


def test_update_applies_to_new_placements(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace(home_nodes=["node1", "node3"])
    alice, _ = namespaced_user(operator, connect, name, ports=CLUSTER_PORTS[0])
    eventually(
        lambda: alice.collections.create(
            "Before", replication_config=Configure.replication(factor=2)
        )
    )

    updated = operator.namespaces.update(name=name, home_nodes=["node2", "node3"])
    assert updated == Namespace(name=name, home_nodes=["node2", "node3"], state="active")
    eventually(
        lambda: alice.collections.create(
            "After", replication_config=Configure.replication(factor=2)
        )
    )

    assert list(_replicas(operator, f"{name}:Before").values()) == [["node1", "node3"]]
    assert list(_replicas(operator, f"{name}:After").values()) == [["node2", "node3"]]


def test_multi_tenant_replicas_use_home_nodes(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace(home_nodes=["node1", "node3"])
    alice, _ = namespaced_user(operator, connect, name, ports=CLUSTER_PORTS[0])
    shows = eventually(
        lambda: alice.collections.create(
            "Shows",
            multi_tenancy_config=Configure.multi_tenancy(enabled=True),
            replication_config=Configure.replication(factor=2),
        )
    )

    shows.tenants.create(["a", "b", "c", "d"])

    assert _replicas(operator, f"{name}:Shows") == {
        t: ["node1", "node3"] for t in ("a", "b", "c", "d")
    }


def test_rf3_reads_and_writes_at_all(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, key = namespaced_user(operator, connect, name, ports=CLUSTER_PORTS[0])
    eventually(
        lambda: alice.collections.create("Rf3", replication_config=Configure.replication(factor=3))
    )
    assert list(_replicas(operator, f"{name}:Rf3").values()) == [NODES]

    for ports in CLUSTER_PORTS:
        client = eventually(lambda ports=ports: connect(key, ports))
        rf3 = client.collections.use("Rf3").with_consistency_level(ConsistencyLevel.ALL)
        title = f"via {ports[0]}"
        uid = eventually(lambda rf3=rf3, title=title: rf3.data.insert({"title": title}))
        assert rf3.query.fetch_object_by_id(uid) is not None

    assert len(alice.collections.use("Rf3").with_consistency_level(ConsistencyLevel.ALL)) == 3


@pytest.mark.xfail(
    strict=True,
    reason="Weaviate NSB-03: resume does not reopen the shards a suspend unloaded, so replicated "
    "reads and writes fail with 'shard not found' until a restart (seen on 1.41.3)",
)
def test_resume_reopens_replicated_shards(
    operators: List[weaviate.WeaviateClient],
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    operator = operators[0]
    name = make_namespace(home_nodes=["node1", "node3"])
    alice, key = namespaced_user(operator, connect, name, ports=CLUSTER_PORTS[0])
    rf2 = eventually(
        lambda: alice.collections.create("Rf2", replication_config=Configure.replication(factor=2))
    ).with_consistency_level(ConsistencyLevel.ALL)
    rf2.data.insert_many([{"title": f"movie {i}"} for i in range(3)])

    operator.namespaces.suspend(name=name)
    _wait_for_state(operators, name, "suspended")
    # SUSPEND_RECONCILE_INTERVAL in the compose file is 2s; wait until no node holds the shard.
    wait_for(
        lambda: all(
            not node.shards
            for node in operator.cluster.nodes(collection=f"{name}:Rf2", output="verbose")
        )
    )
    operator.namespaces.resume(name=name)
    _wait_for_state(operators, name, "active")

    for ports in CLUSTER_PORTS:
        client = eventually(lambda ports=ports: connect(key, ports))
        movies = client.collections.use("Rf2").with_consistency_level(ConsistencyLevel.ONE)
        assert len(eventually(lambda movies=movies: movies.query.fetch_objects()).objects) == 3


def test_deleting_namespace_refusals(
    operators: List[weaviate.WeaviateClient],
) -> None:
    # NAMESPACE_CLEANUP_INTERVAL in the compose file is 30s, so the namespace stays in "deleting".
    operator = operators[0]
    name = unique_name("deleting")
    operator.namespaces.create(name=name)
    operator.namespaces.delete(name=name)
    _wait_for_state(operators, name, "deleting")

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.namespaces.create(name=name)
    assert exc.value.status_code == 409
    for call in (
        lambda: operator.namespaces.suspend(name=name),
        lambda: operator.namespaces.resume(name=name),
        lambda: operator.namespaces.update(name=name, home_nodes=["node1"]),
    ):
        with pytest.raises(UnexpectedStatusCodeError) as exc:
            call()
        assert exc.value.status_code == 422

    operator.namespaces.delete(name=name)
    assert (name, "deleting") in [(ns.name, ns.state) for ns in operator.namespaces.list_all()]
