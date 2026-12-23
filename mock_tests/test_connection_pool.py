import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Generator, List, Tuple

import pytest

import weaviate
from mock_tests.conftest import MOCK_IP, MOCK_PORT_GRPC
from weaviate.classes.init import AdditionalConfig
from weaviate.config import ConnectionConfig

# expected: number of connections used by two rounds of two parallel requests
POOL_CASES = [
    pytest.param(ConnectionConfig(), 2, id="default"),
    pytest.param(ConnectionConfig(session_pool_maxsize=1), 1, id="maxsize"),
    pytest.param(ConnectionConfig(session_pool_connections=0), 4, id="no-keep-alive"),
]


@pytest.fixture(scope="function")
def pool_mock() -> Generator[Tuple[int, List[int]], None, None]:
    client_ports: List[int] = []
    both_in_flight = threading.Barrier(2)

    # Not pytest_httpserver, because werkzeug closes the connection after every response
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            if self.path.startswith("/v1/schema"):
                client_ports.append(self.client_address[1])
                try:
                    # Hold the first request until the second arrives, so they need two connections.
                    # With a pool of one the second has to queue, so the wait must give up.
                    both_in_flight.wait(timeout=1)
                except threading.BrokenBarrierError:
                    pass
            body = json.dumps({"version": "1.36.0"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer((MOCK_IP, 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server.server_port, client_ports
        server.shutdown()


@pytest.mark.parametrize("connection,expected", POOL_CASES)
def test_connection_pool_config(
    pool_mock: Tuple[int, List[int]], connection: ConnectionConfig, expected: int
) -> None:
    port, client_ports = pool_mock
    with weaviate.connect_to_local(
        host=MOCK_IP,
        port=port,
        grpc_port=MOCK_PORT_GRPC,
        additional_config=AdditionalConfig(connection=connection),
        skip_init_checks=True,
    ) as client:
        with ThreadPoolExecutor(max_workers=2) as executor:
            for _ in range(2):
                assert all(executor.map(client.collections.exists, ["Test"] * 2))

    assert len(client_ports) == 4
    assert len(set(client_ports)) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("connection,expected", POOL_CASES)
async def test_connection_pool_config_async(
    pool_mock: Tuple[int, List[int]], connection: ConnectionConfig, expected: int
) -> None:
    port, client_ports = pool_mock
    async with weaviate.use_async_with_local(
        host=MOCK_IP,
        port=port,
        grpc_port=MOCK_PORT_GRPC,
        additional_config=AdditionalConfig(connection=connection),
        skip_init_checks=True,
    ) as client:
        for _ in range(2):
            assert all(await asyncio.gather(*[client.collections.exists("Test") for _ in range(2)]))

    assert len(client_ports) == 4
    assert len(set(client_ports)) == expected
