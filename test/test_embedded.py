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


def test_embedded_options_use_xdg_subdirectories(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    options = embedded.EmbeddedOptions()
    assert options.persistence_data_path == str(tmp_path / "data" / "weaviate")
    assert options.binary_path == str(tmp_path / "cache" / "weaviate-embedded")


def test_embedded_options_defaults_without_xdg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    options = embedded.EmbeddedOptions()
    assert options.persistence_data_path == embedded.DEFAULT_PERSISTENCE_DATA_PATH
    assert options.binary_path == embedded.DEFAULT_BINARY_PATH
