"""Namespaces against ci/docker-compose-namespaces.yml: one node, Weaviate 1.41+ with a license."""

from typing import Generator

import pytest

import weaviate
import weaviate.classes as wvc
from integration.conftest import ClientFactory
from integration.namespaces_util import (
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
from weaviate.classes.config import Configure, DataType, Property, ReferenceProperty
from weaviate.classes.tenants import Tenant, TenantActivityStatus
from weaviate.exceptions import (
    InsufficientPermissionsError,
    UnexpectedStatusCodeError,
    WeaviateQueryError,
)
from weaviate.namespaces.models import Namespace
from weaviate.rbac.models import Permissions

MOVIES = [Property(name="title", data_type=DataType.TEXT)]


@pytest.fixture
def connect() -> Generator[Connect, None, None]:
    yield from client_connector()


@pytest.fixture
def operator(connect: Connect) -> weaviate.WeaviateClient:
    client = connect()
    skip_unless_supported(client)
    return client


@pytest.fixture
def make_namespace(operator: weaviate.WeaviateClient) -> Generator[MakeNamespace, None, None]:
    make, cleanup = namespace_maker(operator)
    yield make
    cleanup()


def _node_name(operator: weaviate.WeaviateClient) -> str:
    return operator.cluster.nodes()[0].name


def test_create_without_home_nodes(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    name = make_namespace()

    ns = operator.namespaces.get(name=name)

    assert ns == Namespace(name=name, home_nodes=[_node_name(operator)], state="active")


def test_create_with_empty_home_nodes_picks_nodes(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    name = make_namespace(home_nodes=[])

    ns = operator.namespaces.get(name=name)

    assert ns is not None
    assert ns.home_nodes == [_node_name(operator)]


def test_create_with_home_nodes_and_read_back(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    node = _node_name(operator)
    name = unique_name("home")
    created = operator.namespaces.create(name=name, home_nodes=[node])
    try:
        assert created == Namespace(name=name, home_nodes=[node], state="active")
        assert operator.namespaces.get(name=name) == created
        assert created in operator.namespaces.list_all()
    finally:
        operator.namespaces.delete(name=name)


def test_create_existing_name_conflicts(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    name = make_namespace()

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.namespaces.create(name=name)
    assert exc.value.status_code == 409


@pytest.mark.parametrize(
    "name",
    ["ab", "Upper-case", "-leading", "trailing-", "under_score", "admin", "default", "a" * 37],
)
def test_create_refuses_invalid_names(operator: weaviate.WeaviateClient, name: str) -> None:
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.namespaces.create(name=name)
    assert exc.value.status_code == 422


@pytest.mark.parametrize(
    "home_nodes",
    [["not-a-node"], ["{node}", "{node}"], [f"node-{i}" for i in range(65)]],
    ids=["unknown", "duplicate", "65-entries"],
)
def test_create_refuses_invalid_home_nodes(
    operator: weaviate.WeaviateClient, home_nodes: list
) -> None:
    node = _node_name(operator)
    name = unique_name("badhome")

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.namespaces.create(name=name, home_nodes=[n.format(node=node) for n in home_nodes])
    assert exc.value.status_code == 422
    assert operator.namespaces.get(name=name) is None


def test_update_home_nodes(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    node = _node_name(operator)
    name = make_namespace()

    updated = operator.namespaces.update(name=name, home_nodes=[node])

    assert updated == Namespace(name=name, home_nodes=[node], state="active")
    assert operator.namespaces.get(name=name) == updated


def test_update_refusals(operator: weaviate.WeaviateClient, make_namespace: MakeNamespace) -> None:
    name = make_namespace()

    for home_nodes in ([], ["not-a-node"]):
        with pytest.raises(UnexpectedStatusCodeError) as exc:
            operator.namespaces.update(name=name, home_nodes=home_nodes)
        assert exc.value.status_code == 422

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.namespaces.update(name=unique_name("missing"), home_nodes=[_node_name(operator)])
    assert exc.value.status_code == 404


def test_get_missing_returns_none(operator: weaviate.WeaviateClient) -> None:
    assert operator.namespaces.get(name=unique_name("missing")) is None


def test_delete_missing_raises(operator: weaviate.WeaviateClient) -> None:
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.namespaces.delete(name=unique_name("missing"))
    assert exc.value.status_code == 404


def test_delete_removes_everything_the_namespace_owns(
    operator: weaviate.WeaviateClient,
    connect: Connect,
) -> None:
    name = unique_name("cascade")
    operator.namespaces.create(name=name)
    alice, _ = namespaced_user(operator, connect, name)
    alice.collections.create("Movies", properties=MOVIES).data.insert({"title": "Alien"})
    alice.alias.create(alias_name="Films", target_collection="Movies")
    alice.users.db.create(user_id="bob")
    alice.roles.create(
        role_name="editor", permissions=Permissions.data(collection="Movies", read=True)
    )

    operator.namespaces.delete(name=name)
    state = operator.namespaces.get(name=name)
    assert state is None or state.state == "deleting"
    wait_for(lambda: operator.namespaces.get(name=name) is None)

    prefix = f"{name}:"
    assert not [c for c in operator.collections.list_all() if c.startswith(prefix)]
    assert not [a for a in operator.alias.list_all() if a.startswith(prefix)]
    assert not [u for u in operator.users.db.list_all() if u.user_id.startswith(prefix)]
    assert not [r for r in operator.roles.list_all() if r.startswith(prefix)]

    operator.namespaces.create(name=name)
    try:
        carol, _ = namespaced_user(operator, connect, name, user="carol")
        assert carol.collections.list_all() == {}
        assert [u.user_id for u in carol.users.db.list_all()] == ["carol"]
    finally:
        operator.namespaces.delete(name=name)


def test_suspend_and_resume_change_state(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    name = make_namespace()

    operator.namespaces.suspend(name=name)
    operator.namespaces.suspend(name=name)
    ns = operator.namespaces.get(name=name)
    assert ns is not None and ns.state == "suspended"

    operator.namespaces.resume(name=name)
    operator.namespaces.resume(name=name)
    ns = operator.namespaces.get(name=name)
    assert ns is not None and ns.state == "active"


@pytest.mark.parametrize("action", ["suspend", "resume"])
def test_suspend_and_resume_missing_namespace(
    operator: weaviate.WeaviateClient, action: str
) -> None:
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        getattr(operator.namespaces, action)(name=unique_name("missing"))
    assert exc.value.status_code == 404


def test_suspended_namespace_refuses_its_users(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, key = namespaced_user(operator, connect, name)
    movies = alice.collections.create("Movies", properties=MOVIES)
    movies.data.insert({"title": "Alien"})

    operator.namespaces.suspend(name=name)

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.collections.list_all()
    assert exc.value.status_code == 401
    with pytest.raises(WeaviateQueryError, match="unauthorized"):
        movies.query.fetch_objects()
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        connect(key)
    assert exc.value.status_code == 401


def test_suspended_namespace_refuses_operator_requests(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)
    alice.collections.create("Movies", properties=MOVIES).data.insert({"title": "Alien"})
    alice.collections.create(
        "Shows", multi_tenancy_config=Configure.multi_tenancy(enabled=True)
    ).tenants.create("t1")
    movies = operator.collections.use(f"{name}:Movies")

    operator.namespaces.suspend(name=name)

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        movies.data.insert({"title": "Aliens"})
    assert exc.value.status_code == 422
    with pytest.raises(WeaviateQueryError, match="namespace is suspended"):
        movies.query.fetch_objects()
    with pytest.raises(WeaviateQueryError, match="namespace is suspended"):
        movies.aggregate.over_all(total_count=True)
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.collections.use(f"{name}:Shows").tenants.create("t2")
    assert exc.value.status_code == 422
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        operator.users.db.create(user_id=f"{name}:bob")
    assert exc.value.status_code == 422


def test_resume_restores_access_and_data(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)
    movies = alice.collections.create("Movies", properties=MOVIES)
    movies.data.insert_many([{"title": f"movie {i}"} for i in range(5)])

    operator.namespaces.suspend(name=name)
    # SUSPEND_RECONCILE_INTERVAL in the compose file is 2s; wait until the shard is unloaded.
    wait_for(
        lambda: all(
            not node.shards
            for node in operator.cluster.nodes(collection=f"{name}:Movies", output="verbose")
        )
    )
    operator.namespaces.resume(name=name)

    assert eventually(lambda: len(movies.query.fetch_objects().objects)) == 5
    movies.data.insert({"title": "after resume"})
    assert len(movies) == 6


def test_update_home_nodes_while_suspended(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    node = _node_name(operator)
    name = make_namespace()
    operator.namespaces.suspend(name=name)

    updated = operator.namespaces.update(name=name, home_nodes=[node])

    assert updated == Namespace(name=name, home_nodes=[node], state="suspended")


def test_namespaced_admin_sees_short_collection_names(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())

    movies = alice.collections.create("movies", properties=MOVIES)

    assert movies.name == "Movies"
    assert list(alice.collections.list_all().keys()) == ["Movies"]
    assert alice.collections.exists("movies")
    assert movies.config.get().name == "Movies"
    assert alice.collections.export_config("Movies").name == "Movies"


def test_namespaced_data_operations(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())
    movies = alice.collections.create("Movies", properties=MOVIES)

    alien = movies.data.insert({"title": "Alien"}, vector=[1.0, 0.0, 0.0])
    result = movies.data.insert_many(
        [
            wvc.data.DataObject(properties={"title": "Aliens"}, vector=[0.9, 0.1, 0.0]),
            wvc.data.DataObject(properties={"title": "Heat"}, vector=[0.0, 1.0, 0.0]),
        ]
    )
    assert not result.has_errors
    with movies.batch.fixed_size(batch_size=10) as batch:
        for i in range(5):
            batch.add_object({"title": f"batch {i}"}, vector=[0.0, 0.0, 1.0])
    assert not movies.batch.failed_objects
    assert len(movies) == 8

    movies.data.update(uuid=alien, properties={"title": "Alien (1979)"})
    fetched = movies.query.fetch_object_by_id(alien)
    assert fetched is not None
    assert fetched.collection == "Movies"
    assert fetched.properties["title"] == "Alien (1979)"

    near = movies.query.near_vector([1.0, 0.0, 0.0], limit=2).objects
    assert {o.properties["title"] for o in near} == {"Alien (1979)", "Aliens"}
    assert [o.properties["title"] for o in movies.query.bm25("Heat").objects] == ["Heat"]
    assert (
        movies.query.hybrid("Heat", vector=[0.0, 1.0, 0.0], limit=1).objects[0].properties["title"]
        == "Heat"
    )
    assert movies.aggregate.over_all(total_count=True).total_count == 8
    assert sum(1 for _ in movies.iterator()) == 8

    deleted = movies.data.delete_many(where=wvc.query.Filter.by_property("title").like("batch*"))
    assert deleted.successful == 5
    assert movies.data.delete_by_id(alien)
    assert not movies.data.exists(alien)
    assert len(movies) == 2


def test_namespaced_references(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())
    movies = alice.collections.create("Movies", properties=MOVIES)
    actors = alice.collections.create(
        "Actors",
        properties=[Property(name="name", data_type=DataType.TEXT)],
        references=[ReferenceProperty(name="actedIn", target_collection="Movies")],
    )
    alien = movies.data.insert({"title": "Alien"})
    heat = movies.data.insert({"title": "Heat"})

    weaver = actors.data.insert({"name": "Sigourney Weaver"}, references={"actedIn": alien})
    pacino = actors.data.insert({"name": "Al Pacino"})
    actors.data.reference_add(from_uuid=pacino, from_property="actedIn", to=heat)

    fetched = actors.query.fetch_object_by_id(
        weaver, return_references=wvc.query.QueryReference(link_on="actedIn")
    )
    assert fetched is not None
    targets = fetched.references["actedIn"].objects
    assert [(t.collection, t.properties["title"]) for t in targets] == [("Movies", "Alien")]
    assert actors.config.get().references[0].target_collections == ["Movies"]

    by_ref = actors.query.fetch_objects(
        filters=wvc.query.Filter.by_ref("actedIn").by_property("title").equal("Heat")
    ).objects
    assert [o.uuid for o in by_ref] == [pacino]

    actors.data.reference_delete(from_uuid=pacino, from_property="actedIn", to=heat)
    assert not actors.query.fetch_objects(
        filters=wvc.query.Filter.by_ref("actedIn").by_property("title").equal("Heat")
    ).objects


def test_namespaced_multi_tenancy(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())
    shows = alice.collections.create(
        "Shows", properties=MOVIES, multi_tenancy_config=Configure.multi_tenancy(enabled=True)
    )

    shows.tenants.create(["t1", "t2"])
    shows.with_tenant("t1").data.insert({"title": "Pilot"})
    shows.tenants.update(Tenant(name="t2", activity_status=TenantActivityStatus.INACTIVE))

    tenants = shows.tenants.get()
    assert set(tenants) == {"t1", "t2"}
    assert tenants["t2"].activity_status == TenantActivityStatus.INACTIVE
    assert [
        o.properties["title"] for o in shows.with_tenant("t1").query.fetch_objects().objects
    ] == ["Pilot"]
    shows.tenants.remove("t2")
    assert set(shows.tenants.get()) == {"t1"}


def test_namespaced_aliases(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())
    alice.collections.create("Movies", properties=MOVIES).data.insert({"title": "Alien"})
    alice.collections.create("Movies2", properties=MOVIES)

    alice.alias.create(alias_name="Films", target_collection="Movies")

    assert {a: r.collection for a, r in alice.alias.list_all().items()} == {"Films": "Movies"}
    alias = alice.alias.get(alias_name="Films")
    assert alias is not None and alias.collection == "Movies"
    assert len(alice.collections.use("Films").query.fetch_objects().objects) == 1

    assert alice.alias.update(alias_name="Films", new_target_collection="Movies2")
    assert len(alice.collections.use("Films").query.fetch_objects().objects) == 0
    assert alice.alias.delete(alias_name="Films")
    assert alice.alias.list_all() == {}


def test_namespaces_are_isolated(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    ns_a, ns_b = make_namespace("iso"), make_namespace("iso")
    alice_a, _ = namespaced_user(operator, connect, ns_a)
    alice_b, _ = namespaced_user(operator, connect, ns_b)
    for client, title in ((alice_a, "from a"), (alice_b, "from b")):
        client.collections.create("Movies", properties=MOVIES).data.insert({"title": title})

    for client, title in ((alice_a, "from a"), (alice_b, "from b")):
        objects = client.collections.use("Movies").query.fetch_objects().objects
        assert [o.properties["title"] for o in objects] == [title]
        assert list(client.collections.list_all()) == ["Movies"]

    foreign = alice_a.collections.use(f"{ns_b}:Movies")
    with pytest.raises(WeaviateQueryError, match="not a valid class name"):
        foreign.query.fetch_objects()
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        foreign.data.insert({"title": "intruder"})
    assert exc.value.status_code == 422
    assert [
        o.properties["title"]
        for o in alice_b.collections.use("Movies").query.fetch_objects().objects
    ] == ["from b"]


def test_namespaced_caller_cannot_type_namespace_prefixes(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.collections.create(f"{name}:Movies")
    assert exc.value.status_code == 422
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.users.db.create(user_id=f"{name}:bob")
    assert exc.value.status_code == 422


def test_namespaced_collection_has_one_shard(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())

    with pytest.raises(UnexpectedStatusCodeError, match="desiredCount") as exc:
        alice.collections.create("Sharded", sharding_config=Configure.sharding(desired_count=2))
    assert exc.value.status_code == 422


def test_graphql_is_refused(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())

    with pytest.warns(DeprecationWarning), pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.graphql_raw_query("{ Get { Movies { title } } }")
    assert exc.value.status_code == 410


def test_namespaced_caller_cannot_reach_operator_endpoints(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)

    assert alice.namespaces.list_all() == []
    with pytest.raises(InsufficientPermissionsError):
        alice.namespaces.get(name=name)
    with pytest.raises(InsufficientPermissionsError):
        alice.namespaces.suspend(name=name)
    with pytest.raises(InsufficientPermissionsError):
        alice.cluster.nodes()


def test_namespaced_viewer_is_read_only(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)
    alice.collections.create("Movies", properties=MOVIES).data.insert({"title": "Alien"})
    viewer, _ = namespaced_user(operator, connect, name, user="vic", roles=("viewer",))

    movies = viewer.collections.use("Movies")
    assert len(movies.query.fetch_objects().objects) == 1
    with pytest.raises(InsufficientPermissionsError):
        movies.data.insert({"title": "Aliens"})


def test_operator_cannot_create_collections(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    name = make_namespace()

    for collection in ("Movies", f"{name}:Movies"):
        with pytest.raises(InsufficientPermissionsError, match="must be namespaced"):
            operator.collections.create(collection)


def test_operator_reads_namespaced_collections(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)
    movie = alice.collections.create("Movies", properties=MOVIES).data.insert({"title": "Alien"})
    alice.collections.create(
        "Actors",
        properties=[Property(name="name", data_type=DataType.TEXT)],
        references=[ReferenceProperty(name="actedIn", target_collection="Movies")],
    ).data.insert({"name": "Sigourney Weaver"}, references={"actedIn": movie})
    movies, actors = f"{name}:Movies", f"{name}:Actors"

    assert {movies, actors} <= set(operator.collections.list_all())
    full = operator.collections.list_all(simple=False)
    assert full[actors].references[0].target_collections == [movies]
    assert operator.collections.use(f"{name}:actors").config.get().name == actors
    assert operator.collections.export_config(f"{name}:actors").references[
        0
    ].target_collections == [movies]
    assert operator.collections.exists(f"{name}:movies")

    fetched = operator.collections.use(actors).query.fetch_objects(
        return_references=wvc.query.QueryReference(link_on="actedIn")
    )
    assert [r.collection for r in fetched.objects[0].references["actedIn"].objects] == [movies]
    nodes = operator.cluster.nodes(collection=movies, output="verbose")
    assert {s.collection for n in nodes for s in (n.shards or [])} == {movies}


def test_operator_writes_namespaced_collections(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)
    alice.collections.create("Movies", properties=MOVIES)
    alice.collections.create(
        "Shows", multi_tenancy_config=Configure.multi_tenancy(enabled=True)
    ).tenants.create("t1")
    alice.alias.create(alias_name="Films", target_collection="Movies")
    movies = operator.collections.use(f"{name}:movies")

    movies.data.insert({"title": "Alien"})
    with movies.batch.fixed_size(batch_size=10) as batch:
        batch.add_object({"title": "collection batch"})
    assert not movies.batch.failed_objects
    with operator.batch.fixed_size(batch_size=10) as batch:
        batch.add_object(collection=f"{name}:movies", properties={"title": "client batch"})
    assert not operator.batch.failed_objects

    assert len(alice.collections.use("Movies")) == 3
    assert set(operator.collections.use(f"{name}:shows").tenants.get()) == {"t1"}
    films = operator.alias.get(alias_name=f"{name}:Films")
    assert films is not None and films.collection == f"{name}:Movies"
    assert f"{name}:Films" in operator.alias.list_all()

    operator.collections.delete(f"{name}:shows")
    assert list(alice.collections.list_all()) == ["Movies"]


def test_operator_manages_users_with_qualified_ids(
    operator: weaviate.WeaviateClient, make_namespace: MakeNamespace
) -> None:
    name = make_namespace()
    user_id = f"{name}:alice"

    assert operator.users.db.create(user_id=user_id)
    user = operator.users.db.get(user_id=user_id)
    assert user is not None
    assert (user.user_id, user.namespace) == (user_id, name)
    assert (user_id, name) in [(u.user_id, u.namespace) for u in operator.users.db.list_all()]

    for bad in ("alice", f"{unique_name('missing')}:alice"):
        with pytest.raises(UnexpectedStatusCodeError) as exc:
            operator.users.db.create(user_id=bad)
        assert exc.value.status_code == 422


def test_namespaced_admin_manages_users(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)

    key = alice.users.db.create(user_id="bob")
    alice.users.db.assign_roles(user_id="bob", role_names="viewer")
    bob = alice.users.db.get(user_id="bob")
    assert bob is not None
    assert (bob.user_id, bob.namespace, bob.role_names) == ("bob", None, ["viewer"])
    assert sorted(u.user_id for u in alice.users.db.list_all()) == ["alice", "bob"]
    seen_by_operator = operator.users.db.get(user_id=f"{name}:bob")
    assert seen_by_operator is not None and seen_by_operator.namespace == name

    new_key = alice.users.db.rotate_key(user_id="bob")
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        connect(key)
    assert exc.value.status_code == 401
    connect(new_key).collections.list_all()

    assert alice.users.db.deactivate(user_id="bob")
    with pytest.raises(UnexpectedStatusCodeError) as exc:
        connect(new_key)
    assert exc.value.status_code == 401
    assert alice.users.db.activate(user_id="bob")
    connect(new_key).collections.list_all()

    assert alice.users.db.delete(user_id="bob")
    assert operator.users.db.get(user_id=f"{name}:bob") is None


def test_namespaced_admin_cannot_delete_itself(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.users.db.delete(user_id="alice")
    assert exc.value.status_code == 422


def test_same_user_id_in_two_namespaces(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    ns_a, ns_b = make_namespace(), make_namespace()
    alice_a, _ = namespaced_user(operator, connect, ns_a)
    alice_b, _ = namespaced_user(operator, connect, ns_b)

    alice_a.users.db.create(user_id="carol")
    alice_b.users.db.create(user_id="carol")

    ids = {u.user_id for u in operator.users.db.list_all()}
    assert {f"{ns_a}:carol", f"{ns_b}:carol"} <= ids


def test_namespace_local_roles(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    name = make_namespace()
    alice, _ = namespaced_user(operator, connect, name)
    alice.collections.create("Movies", properties=MOVIES).data.insert({"title": "Alien"})
    bob_key = alice.users.db.create(user_id="bob")

    alice.roles.create(
        role_name="reader", permissions=Permissions.data(collection="Movies", read=True)
    )
    role = alice.roles.get(role_name="reader")
    assert role is not None
    assert [(p.collection, p.actions) for p in role.data_permissions] == [
        ("Movies", {wvc.rbac.Actions.Data.READ})
    ]
    assert "reader" in alice.roles.list_all()
    assert f"{name}:reader" in operator.roles.list_all()

    alice.users.db.assign_roles(user_id="bob", role_names="reader")
    bob = connect(bob_key)
    assert len(bob.collections.use("Movies").query.fetch_objects().objects) == 1
    with pytest.raises(InsufficientPermissionsError):
        bob.collections.use("Movies").data.insert({"title": "Aliens"})

    alice.users.db.revoke_roles(user_id="bob", role_names="reader")
    with pytest.raises(InsufficientPermissionsError):
        bob.collections.use("Movies").query.fetch_objects()
    alice.roles.delete("reader")
    assert f"{name}:reader" not in operator.roles.list_all()


def test_reserved_role_prefix_is_refused(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.roles.create(
            role_name="operator_reader",
            permissions=Permissions.collections(collection="*", read_config=True),
        )
    assert exc.value.status_code == 422


def test_own_user_is_short(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())

    me = alice.users.get_my_user()

    assert me is not None
    assert me.user_id == "alice"
    assert set(me.roles) == {"admin"}


def test_deprecated_assignment_endpoints_are_gone(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    alice, _ = namespaced_user(operator, connect, make_namespace())

    with pytest.warns(DeprecationWarning), pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.users.get_assigned_roles("alice")
    assert exc.value.status_code == 410
    with pytest.warns(DeprecationWarning), pytest.raises(UnexpectedStatusCodeError) as exc:
        alice.roles.get_assigned_user_ids("admin")
    assert exc.value.status_code == 410


def test_namespace_manager_is_scoped(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    make_namespace: MakeNamespace,
) -> None:
    own, other = make_namespace("mgr"), make_namespace("mgr")
    role = unique_name("ns-manager")
    operator.roles.create(
        role_name=role, permissions=Permissions.namespaces(namespace=own, manage=True)
    )
    operator.users.db.assign_roles(user_id="custom-user", role_names=role)
    try:
        manager = connect("custom-key")

        assert [ns.name for ns in manager.namespaces.list_all()] == [own]
        own_ns = manager.namespaces.get(name=own)
        assert own_ns is not None and own_ns.name == own
        manager.namespaces.suspend(name=own)
        manager.namespaces.resume(name=own)
        manager.namespaces.update(name=own, home_nodes=[_node_name(operator)])

        for call in (
            lambda: manager.namespaces.get(name=other),
            lambda: manager.namespaces.suspend(name=other),
            lambda: manager.namespaces.delete(name=other),
            lambda: manager.namespaces.create(name=unique_name("mgr")),
        ):
            with pytest.raises(InsufficientPermissionsError):
                call()

        manager.namespaces.delete(name=own)
        deleted = operator.namespaces.get(name=own)
        assert deleted is None or deleted.state == "deleting"
    finally:
        operator.users.db.revoke_roles(user_id="custom-user", role_names=role)
        operator.roles.delete(role)


def test_namespace_permission_manage(operator: weaviate.WeaviateClient) -> None:
    role = unique_name("ns-manager")
    operator.roles.create(
        role_name=role, permissions=Permissions.namespaces(namespace="*", manage=True)
    )
    try:
        fetched = operator.roles.get(role_name=role)
        assert fetched is not None
        assert [(p.namespace, p.actions) for p in fetched.namespaces_permissions] == [
            ("*", {wvc.rbac.Actions.Namespaces.MANAGE})
        ]
    finally:
        operator.roles.delete(role)


def test_namespace_permission_multiple_namespaces(operator: weaviate.WeaviateClient) -> None:
    role = unique_name("ns-multi")
    operator.roles.create(
        role_name=role,
        permissions=Permissions.namespaces(namespace=["team-a", "team-b"], manage=True),
    )
    try:
        fetched = operator.roles.get(role_name=role)
        assert fetched is not None
        assert {p.namespace for p in fetched.namespaces_permissions} == {"team-a", "team-b"}
    finally:
        operator.roles.delete(role)


def test_namespaces_api_without_namespaces_enabled(client_factory: ClientFactory) -> None:
    client = client_factory()
    if client._connection._weaviate_version.is_lower_than(1, 41, 0):
        pytest.skip("Namespaces require Weaviate 1.41.0 or higher")

    with pytest.raises(UnexpectedStatusCodeError) as exc:
        client.namespaces.list_all()
    assert exc.value.status_code == 404
