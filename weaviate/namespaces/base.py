from typing import Any, Dict, Generic, List, Optional, cast

from httpx import Response

from weaviate.connect import executor
from weaviate.connect.v4 import ConnectionType, _ExpectedStatusCodes
from weaviate.exceptions import WeaviateUnsupportedFeatureError
from weaviate.namespaces.models import Namespace, NamespaceState
from weaviate.util import _decode_json_response_dict, _decode_json_response_list


class _NamespacesExecutor(Generic[ConnectionType]):
    def __init__(self, connection: ConnectionType):
        self._connection = connection

    def _check_version(self) -> None:
        if self._connection._weaviate_version.is_lower_than(1, 41, 0):
            raise WeaviateUnsupportedFeatureError(
                "Namespaces", str(self._connection._weaviate_version), "1.41.0"
            )

    @staticmethod
    def _ns_from_dict(data: Dict[str, Any]) -> Namespace:
        home_nodes = data.get("home_nodes") or []
        # A node older than 1.41, reached during a rolling upgrade, returns only "home_node".
        if not home_nodes and data.get("home_node"):
            home_nodes = [data["home_node"]]
        return Namespace(
            name=data["name"],
            home_nodes=home_nodes,
            state=cast(Optional[NamespaceState], data.get("state")),
        )

    def create(
        self, *, name: str, home_nodes: Optional[List[str]] = None
    ) -> executor.Result[Namespace]:
        """Create a new namespace.

        On a multi-node cluster the call returns once the namespace is committed, which can be
        before the node that received it has applied it. Requests that use the namespace right
        away can be refused for a moment.

        Args:
            name: The namespace name: 3-36 characters of lowercase letters, digits and hyphens,
                starting and ending with a letter or digit. Reserved names, such as `admin` or
                `default`, are refused.
            home_nodes: The cluster nodes that hold this namespace's shards. Entries must be distinct
                storage nodes, at most 64. A collection with replication factor N is placed on N of
                them. When omitted or empty, the server picks `REPLICATION_MAXIMUM_FACTOR` nodes, or
                every storage node when there are fewer.

        Returns:
            The created Namespace.

        Raises:
            weaviate.exceptions.UnexpectedStatusCodeError: The name is invalid or taken (also while a
                namespace of that name is being deleted), or `home_nodes` is invalid.
        """
        self._check_version()

        def resp(res: Response) -> Namespace:
            parsed = _decode_json_response_dict(res, "Create namespace")
            assert parsed is not None
            return self._ns_from_dict(parsed)

        body: Dict[str, Any] = {}
        if home_nodes is not None:
            body["home_nodes"] = home_nodes

        return executor.execute(
            response_callback=resp,
            method=self._connection.post,
            path=f"/namespaces/{name}",
            weaviate_object=body,
            error_msg=f"Could not create namespace '{name}'",
            status_codes=_ExpectedStatusCodes(ok_in=[201], error="Create namespace"),
        )

    def update(self, *, name: str, home_nodes: List[str]) -> executor.Result[Namespace]:
        """Replace the home nodes of an existing namespace.

        The new list applies to collections and tenants placed after the update. Existing shards
        stay on their nodes. Allowed while the namespace is suspended, refused while it is being
        deleted.

        Args:
            name: The name of the namespace to update.
            home_nodes: The new home nodes. Must not be empty, must hold distinct storage nodes, and
                must have at least as many entries as the largest replication factor of the
                namespace's collections.

        Returns:
            The updated Namespace.
        """
        self._check_version()

        def resp(res: Response) -> Namespace:
            parsed = _decode_json_response_dict(res, "Update namespace")
            assert parsed is not None
            return self._ns_from_dict(parsed)

        return executor.execute(
            response_callback=resp,
            method=self._connection.put,
            path=f"/namespaces/{name}",
            weaviate_object={"home_nodes": home_nodes},
            error_msg=f"Could not update namespace '{name}'",
            status_codes=_ExpectedStatusCodes(ok_in=[200], error="Update namespace"),
        )

    def get(self, *, name: str) -> executor.Result[Optional[Namespace]]:
        """Get a namespace by name.

        Args:
            name: The name of the namespace to retrieve.

        Returns:
            The Namespace, or None if it does not exist.
        """
        self._check_version()

        def resp(res: Response) -> Optional[Namespace]:
            if res.status_code == 404:
                return None
            parsed = _decode_json_response_dict(res, "Get namespace")
            assert parsed is not None
            return self._ns_from_dict(parsed)

        return executor.execute(
            response_callback=resp,
            method=self._connection.get,
            path=f"/namespaces/{name}",
            error_msg=f"Could not get namespace '{name}'",
            status_codes=_ExpectedStatusCodes(ok_in=[200, 404], error="Get namespace"),
        )

    def list_all(self) -> executor.Result[List[Namespace]]:
        """List the namespaces the caller may manage.

        Namespaces the caller lacks `manage_namespaces` on are left out, so a namespaced user always
        gets an empty list.

        Returns:
            A list of Namespace objects.
        """
        self._check_version()

        def resp(res: Response) -> List[Namespace]:
            parsed = _decode_json_response_list(res, "List namespaces")
            return [self._ns_from_dict(ns) for ns in (parsed or [])]

        return executor.execute(
            response_callback=resp,
            method=self._connection.get,
            path="/namespaces",
            error_msg="Could not list namespaces",
            status_codes=_ExpectedStatusCodes(ok_in=[200], error="List namespaces"),
        )

    def delete(self, *, name: str) -> executor.Result[None]:
        """Delete a namespace and everything it owns.

        The call returns once the namespace is in the `deleting` state. Its users stop authenticating
        at once. The server then removes its collections, aliases, users and roles in the background,
        and `get` returns None once that is done. Deleting a namespace that is already being deleted
        is accepted.

        Args:
            name: The name of the namespace to delete.
        """
        self._check_version()

        def resp(res: Response) -> None:
            pass

        return executor.execute(
            response_callback=resp,
            method=self._connection.delete,
            path=f"/namespaces/{name}",
            error_msg=f"Could not delete namespace '{name}'",
            status_codes=_ExpectedStatusCodes(ok_in=[202], error="Delete namespace"),
        )

    def suspend(self, *, name: str) -> executor.Result[None]:
        """Suspend a namespace.

        Everything the namespace owns is kept. Its users can no longer authenticate, and data and
        schema requests for its collections are refused, global operators included. Suspending a
        suspended namespace is a no-op. On a multi-node cluster each node applies the change shortly
        after the call returns.

        Args:
            name: The name of the namespace to suspend.

        Raises:
            weaviate.exceptions.UnexpectedStatusCodeError: The namespace does not exist, is being
                deleted, or changed state concurrently.
        """
        self._check_version()

        def resp(res: Response) -> None:
            pass

        return executor.execute(
            response_callback=resp,
            method=self._connection.post,
            path=f"/namespaces/{name}/suspend",
            weaviate_object={},
            error_msg=f"Could not suspend namespace '{name}'",
            status_codes=_ExpectedStatusCodes(ok_in=[202], error="Suspend namespace"),
        )

    def resume(self, *, name: str) -> executor.Result[None]:
        """Return a suspended namespace to the active state.

        Resuming an active namespace is a no-op. On a multi-node cluster each node applies the change
        shortly after the call returns.

        Args:
            name: The name of the namespace to resume.

        Raises:
            weaviate.exceptions.UnexpectedStatusCodeError: The namespace does not exist, is being
                deleted, or changed state concurrently.
        """
        self._check_version()

        def resp(res: Response) -> None:
            pass

        return executor.execute(
            response_callback=resp,
            method=self._connection.post,
            path=f"/namespaces/{name}/resume",
            weaviate_object={},
            error_msg=f"Could not resume namespace '{name}'",
            status_codes=_ExpectedStatusCodes(ok_in=[202], error="Resume namespace"),
        )
