from contextlib import ExitStack

import pytest

from weaviate import embedded


def test_server_ports_are_distinct_with_consecutive_cluster_pairs() -> None:
    gossip, data, raft, raft_rpc, profiling = embedded._get_server_ports()

    assert data == gossip + 1
    assert raft_rpc == raft + 1
    assert len({gossip, data, raft, raft_rpc, profiling}) == 5


def test_server_ports_skip_gossip_port_when_next_port_is_taken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_hold_port = embedded._hold_port
    calls: list = []

    def hold_port_with_first_data_port_taken(held: ExitStack, port: int = 0) -> int:
        calls.append(port)
        if len(calls) == 2:
            raise OSError("address already in use")
        return real_hold_port(held, port)

    monkeypatch.setattr(embedded, "_hold_port", hold_port_with_first_data_port_taken)

    gossip, data, _, _, _ = embedded._get_server_ports()

    rejected_gossip = calls[1] - 1
    assert gossip != rejected_gossip
    assert data == gossip + 1


def _embedded_v4_without_init(port: int = 8079, grpc_port: int = 50060) -> embedded.EmbeddedV4:
    instance = embedded.EmbeddedV4.__new__(embedded.EmbeddedV4)
    instance.options = embedded.EmbeddedOptions(port=port, grpc_port=grpc_port)
    instance.grpc_port = grpc_port
    return instance


@pytest.mark.parametrize(
    "listening,expected",
    [
        ((True, True), "grpc:50060. Use weaviate.connect_to_local("),
        ((True, False), "http:8079. Look for another free port"),
        ((False, True), "grpc:50060. Look for another free port"),
    ],
)
def test_start_error_messages_are_separated(
    monkeypatch: pytest.MonkeyPatch, listening: tuple, expected: str
) -> None:
    instance = _embedded_v4_without_init()
    monkeypatch.setattr(instance, "_EmbeddedV4__is_listening", lambda: listening)
    with pytest.raises(embedded.WeaviateStartUpError) as exc:
        instance.start()
    assert expected in str(exc.value)


def test_wait_till_listening_accepts_server_up_after_last_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance = _embedded_v4_without_init()
    # Not listening for all 300 checks in the loop, then listening on the next check.
    results = iter([False] * 301 + [True])
    monkeypatch.setattr(instance, "is_listening", lambda: next(results))
    monkeypatch.setattr(embedded.time, "sleep", lambda _: None)
    instance.wait_till_listening()


def test_wait_till_listening_raises_when_never_listening(monkeypatch: pytest.MonkeyPatch) -> None:
    instance = _embedded_v4_without_init()
    monkeypatch.setattr(instance, "is_listening", lambda: False)
    monkeypatch.setattr(embedded.time, "sleep", lambda _: None)
    with pytest.raises(embedded.WeaviateStartUpError):
        instance.wait_till_listening()
