import os
import time
import uuid
from typing import Callable, Generator, List, Optional, Protocol, Sequence, Tuple, TypeVar

import pytest

import weaviate
from weaviate.auth import Auth
from weaviate.exceptions import UnexpectedStatusCodeError

NS_PORTS = (8094, 50064)
CLUSTER_PORTS = ((8096, 50066), (8097, 50067), (8098, 50068))
ADMIN_KEY = "admin-key"

T = TypeVar("T")


class Connect(Protocol):
    def __call__(
        self, key: str = ADMIN_KEY, ports: Tuple[int, int] = NS_PORTS
    ) -> weaviate.WeaviateClient: ...


class MakeNamespace(Protocol):
    def __call__(self, prefix: str = "ns", home_nodes: Optional[List[str]] = None) -> str: ...


def skip_unless_supported(
    client: weaviate.WeaviateClient, minimum: Tuple[int, int, int] = (1, 41, 0)
) -> None:
    if client._connection._weaviate_version.is_lower_than(*minimum):
        pytest.skip(f"Namespaces require Weaviate {'.'.join(map(str, minimum))} or higher")
    if not os.environ.get("WEAVIATE_LICENSE_KEY"):
        pytest.skip("This test requires WEAVIATE_LICENSE_KEY, the server's license key")


def unique_name(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def eventually(fn: Callable[[], T], timeout: float = 30.0) -> T:
    """Call `fn` until it stops raising.

    On a multi-node cluster a namespace change is committed before every node has applied it, so
    a request that follows it can be refused for a moment.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            return fn()
        except Exception:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


def wait_for(condition: Callable[[], bool], timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("condition not met in time")
        time.sleep(0.2)


def client_connector() -> Generator[Connect, None, None]:
    """Yield a function that opens clients, and close them all afterwards. Wrap it in a fixture."""
    clients: List[weaviate.WeaviateClient] = []

    def _connect(
        key: str = ADMIN_KEY, ports: Tuple[int, int] = NS_PORTS
    ) -> weaviate.WeaviateClient:
        client = weaviate.connect_to_local(
            port=ports[0], grpc_port=ports[1], auth_credentials=Auth.api_key(key)
        )
        clients.append(client)
        return client

    yield _connect
    for client in clients:
        client.close()


def namespace_maker(
    operator: weaviate.WeaviateClient,
) -> Tuple[MakeNamespace, Callable[[], None]]:
    names: List[str] = []

    def _make(prefix: str = "ns", home_nodes: Optional[List[str]] = None) -> str:
        name = unique_name(prefix)
        operator.namespaces.create(name=name, home_nodes=home_nodes)
        names.append(name)
        return name

    def _cleanup() -> None:
        for name in names:
            try:
                operator.namespaces.delete(name=name)
            except UnexpectedStatusCodeError:
                pass

    return _make, _cleanup


def namespaced_user(
    operator: weaviate.WeaviateClient,
    connect: Connect,
    namespace: str,
    user: str = "alice",
    roles: Sequence[str] = ("admin",),
    ports: Tuple[int, int] = NS_PORTS,
) -> Tuple[weaviate.WeaviateClient, str]:
    """Create `<namespace>:<user>` with `roles` and return a client logged in as that user, and its key."""
    user_id = f"{namespace}:{user}"
    key = eventually(lambda: operator.users.db.create(user_id=user_id))
    eventually(lambda: operator.users.db.assign_roles(user_id=user_id, role_names=list(roles)))
    return eventually(lambda: connect(key, ports)), key
