"""Weaviate Python Client Library used to interact with a Weaviate instance."""

import sys

# Must run first: under Emscripten weaviate_client_web installs the grpc shim the imports
# below need.
if sys.platform == "emscripten":
    try:
        import weaviate_client_web  # noqa: F401
    except ImportError as exc:
        from importlib.util import find_spec

        # only a missing package gets the install hint; if it is installed but fails to
        # import (e.g. one of its own dependencies is broken), show that error instead
        if not (isinstance(exc, ModuleNotFoundError) and exc.name == "weaviate_client_web"):
            raise
        if find_spec("grpc") is None:
            raise ImportError(
                "weaviate requires the weaviate-client-web package under "
                "WebAssembly/Pyodide: there is no grpcio wheel for Emscripten, and "
                "weaviate-client-web provides the grpc-web (fetch) transport in its "
                "place. Install it via the extra (e.g. "
                "micropip.install('weaviate-client[grpc-web]')) and import weaviate "
                "again."
            ) from exc

import os
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("weaviate-client")
except PackageNotFoundError:
    __version__ = "unknown version"

from . import (
    auth,
    backup,
    classes,
    cluster,
    collections,
    config,
    connect,
    embedded,
    exceptions,
    outputs,
    tokenization,
    types,
)
from .client import Client, WeaviateAsyncClient, WeaviateClient
from .collections.batch.client import BatchClient, ClientBatchingContextManager
from .connect.helpers import (
    connect_to_custom,
    connect_to_embedded,
    connect_to_local,
    connect_to_weaviate_cloud,
    use_async_with_custom,
    use_async_with_embedded,
    use_async_with_local,
    use_async_with_weaviate_cloud,
)

if not sys.warnoptions:
    from warnings import simplefilter

    simplefilter("default")

os.environ["GRPC_VERBOSITY"] = "ERROR"  # https://github.com/danielmiessler/fabric/discussions/754

__all__ = [
    "BatchClient",
    "ClientBatchingContextManager",
    "Client",
    "WeaviateClient",
    "WeaviateAsyncClient",
    "connect_to_custom",
    "connect_to_embedded",
    "connect_to_local",
    "connect_to_weaviate_cloud",
    "auth",
    "backup",
    "classes",
    "cluster",
    "collections",
    "config",
    "connect",
    "embedded",
    "exceptions",
    "outputs",
    "tokenization",
    "types",
    "use_async_with_custom",
    "use_async_with_embedded",
    "use_async_with_local",
    "use_async_with_weaviate_cloud",
]

try:
    import weaviate_agents as agents

    sys.modules["weaviate.agents"] = agents
    __all__.append("agents")
except ImportError:
    pass
