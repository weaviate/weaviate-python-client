import asyncio
import threading
from typing import Any

import pytest
from pytest_httpserver import HTTPServer
from werkzeug import Request, Response

from weaviate import WeaviateAsyncClient, WeaviateClient
from weaviate.connect.base import ConnectionParams
from weaviate.connect.v4 import _ConnectionBase
from weaviate.exceptions import UnexpectedStatusCodeError, WeaviateStartUpError

from .conftest import MOCK_IP, MOCK_PORT, MOCK_PORT_GRPC


@pytest.fixture
def http_clients(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    clients: list[Any] = []
    make_client = _ConnectionBase._make_client

    def track(connection: _ConnectionBase, colour: Any) -> Any:
        client = make_client(connection, colour)
        clients.append(client)
        return client

    monkeypatch.setattr(_ConnectionBase, "_make_client", track)
    return clients


def _client(asynchronous: bool) -> Any:
    cls = WeaviateAsyncClient if asynchronous else WeaviateClient
    return cls(
        connection_params=ConnectionParams.from_params(
            http_host=MOCK_IP,
            http_port=MOCK_PORT,
            http_secure=False,
            grpc_host=MOCK_IP,
            grpc_port=MOCK_PORT_GRPC,
            grpc_secure=False,
        ),
        skip_init_checks=True,
    )


def _assert_closed(client: Any, http_clients: list[Any]) -> None:
    assert http_clients
    assert all(http_client.is_closed for http_client in http_clients)
    assert client._connection._client is None
    assert client._connection._grpc_channel is None
    assert not client.is_connected()


@pytest.mark.parametrize("status,version", [(200, "1.0.0"), (503, "1.41.2")])
def test_failed_entry_closes_resources_and_can_retry(
    httpserver: HTTPServer, http_clients: list[Any], status: int, version: str
) -> None:
    httpserver.expect_request("/v1/meta").respond_with_json({"version": version}, status=status)
    client = _client(False)
    error = WeaviateStartUpError if status == 200 else UnexpectedStatusCodeError
    try:
        with pytest.raises(error), client:
            pytest.fail("failed initialization must not enter the body")
        _assert_closed(client, http_clients)
        httpserver.clear()
        httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.41.2"})
        with client:
            assert client.is_connected()
        _assert_closed(client, http_clients)
    finally:
        client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status,version", [(200, "1.0.0"), (503, "1.41.2")])
async def test_failed_entry_closes_resources_and_can_retry_async(
    httpserver: HTTPServer, http_clients: list[Any], status: int, version: str
) -> None:
    httpserver.expect_request("/v1/meta").respond_with_json({"version": version}, status=status)
    client = _client(True)
    error = WeaviateStartUpError if status == 200 else UnexpectedStatusCodeError
    try:
        with pytest.raises(error):
            async with client:
                pytest.fail("failed initialization must not enter the body")
        _assert_closed(client, http_clients)
        httpserver.clear()
        httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.41.2"})
        async with client:
            assert client.is_connected()
        _assert_closed(client, http_clients)
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_cancelled_entry_closes_resources(
    httpserver: HTTPServer, http_clients: list[Any]
) -> None:
    reached, release = threading.Event(), threading.Event()

    def delayed_metadata(request: Request) -> Response:
        reached.set()
        assert release.wait(10), "test did not release metadata handler"
        return Response('{"version":"1.41.2"}', content_type="application/json")

    httpserver.expect_request("/v1/meta").respond_with_handler(delayed_metadata)
    client = _client(True)

    async def enter() -> None:
        async with client:
            pytest.fail("cancelled initialization must not enter the body")

    task = asyncio.create_task(enter())
    try:
        assert await asyncio.to_thread(reached.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        _assert_closed(client, http_clients)
    finally:
        release.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await client.close()


@pytest.mark.parametrize("body_error", [False, True])
def test_successful_entry_still_closes_on_exit(
    httpserver: HTTPServer, http_clients: list[Any], body_error: bool
) -> None:
    httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.41.2"})
    client = _client(False)
    try:
        try:
            with client as entered:
                assert entered is client
                assert client.is_connected()
                if body_error:
                    raise RuntimeError("body error")
        except RuntimeError as exc:
            assert body_error and str(exc) == "body error"
        _assert_closed(client, http_clients)
    finally:
        client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("body_error", [False, True])
async def test_successful_entry_still_closes_on_exit_async(
    httpserver: HTTPServer, http_clients: list[Any], body_error: bool
) -> None:
    httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.41.2"})
    client = _client(True)
    try:
        try:
            async with client as entered:
                assert entered is client
                assert client.is_connected()
                if body_error:
                    raise RuntimeError("body error")
        except RuntimeError as exc:
            assert body_error and str(exc) == "body error"
        _assert_closed(client, http_clients)
    finally:
        await client.close()


def test_entry_cleanup_error_keeps_startup_error_as_context(
    httpserver: HTTPServer, http_clients: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.0.0"})
    client = _client(False)
    close = client.close

    def failing_close() -> None:
        close()
        raise RuntimeError("cleanup error")

    monkeypatch.setattr(client, "close", failing_close)
    try:
        with pytest.raises(RuntimeError, match="cleanup error") as exc_info, client:
            pytest.fail("failed initialization must not enter the body")
        assert isinstance(exc_info.value.__context__, WeaviateStartUpError)
        _assert_closed(client, http_clients)
    finally:
        close()


@pytest.mark.asyncio
async def test_entry_cleanup_error_keeps_startup_error_as_context_async(
    httpserver: HTTPServer, http_clients: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    httpserver.expect_request("/v1/meta").respond_with_json({"version": "1.0.0"})
    client = _client(True)
    close = client.close

    async def failing_close() -> None:
        await close()
        raise RuntimeError("cleanup error")

    monkeypatch.setattr(client, "close", failing_close)
    try:
        with pytest.raises(RuntimeError, match="cleanup error") as exc_info:
            async with client:
                pytest.fail("failed initialization must not enter the body")
        assert isinstance(exc_info.value.__context__, WeaviateStartUpError)
        _assert_closed(client, http_clients)
    finally:
        await close()
