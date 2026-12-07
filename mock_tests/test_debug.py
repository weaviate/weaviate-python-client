from datetime import datetime, timezone

from pytest_httpserver import HTTPServer

import weaviate
from weaviate.classes.debug import DistributedTask, DistributedTaskUnit


def test_list_tasks(weaviate_client: weaviate.WeaviateClient, weaviate_mock: HTTPServer) -> None:
    zero_time = "0001-01-01T00:00:00.000Z"
    weaviate_mock.expect_request("/v1/tasks", method="GET").respond_with_json(
        {
            "reindex": [
                {
                    "id": "task-1",
                    "version": 1,
                    "status": "STARTED",
                    "startedAt": "2026-01-01T00:00:00Z",
                    "finishedNodes": None,
                    "payload": {"collection": "MyCollection"},
                    "units": [
                        {
                            "id": "shard-1",
                            "nodeId": "node1",
                            "status": "COMPLETED",
                            "progress": 1.0,
                            "updatedAt": "2026-01-01T00:04:00Z",
                            "finishedAt": "2026-01-01T00:04:00Z",
                        },
                        {"id": "shard-2", "status": "PENDING"},
                        {"nodeId": "node2", "status": "FAILED", "error": "hidden"},
                    ],
                },
                {
                    "id": "task-2",
                    "version": 1,
                    "status": "FINISHED",
                    "startedAt": "2026-01-01T00:00:00Z",
                    "finishedAt": "2026-01-01T00:05:00Z",
                    "finishedNodes": ["node1", "node2"],
                },
                {
                    "id": "legacy-task",
                    "version": 1,
                    "status": "STARTED",
                    "startedAt": "2026-01-01T00:00:00Z",
                    "finishedAt": zero_time,
                    "units": [
                        {
                            "id": "shard-3",
                            "status": "PENDING",
                            "updatedAt": zero_time,
                            "finishedAt": zero_time,
                        },
                    ],
                },
            ]
        }
    )

    tasks = weaviate_client.debug.list_tasks()

    assert list(tasks) == ["reindex"]
    started, finished, legacy = tasks["reindex"]

    assert isinstance(started, DistributedTask)
    assert started.id == "task-1"
    assert started.started_at == datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert started.finished_at is None
    assert started.finished_nodes == []
    assert started.payload == {"collection": "MyCollection"}
    assert started.units is not None
    completed, pending, redacted = started.units

    assert isinstance(completed, DistributedTaskUnit)
    assert completed.node_id == "node1"
    assert completed.progress == 1.0
    assert completed.updated_at == datetime(2026, 1, 1, 0, 4, tzinfo=timezone.utc)
    assert completed.finished_at == datetime(2026, 1, 1, 0, 4, tzinfo=timezone.utc)
    assert pending.node_id is None
    assert pending.updated_at is None
    assert pending.finished_at is None
    assert redacted.id is None
    assert redacted.error == "hidden"

    assert finished.finished_nodes == ["node1", "node2"]
    assert finished.finished_at == datetime(2026, 1, 1, 0, 5, tzinfo=timezone.utc)
    assert finished.units is None

    assert legacy.finished_at is None
    assert legacy.units is not None
    (legacy_pending,) = legacy.units
    assert legacy_pending.updated_at is None
    assert legacy_pending.finished_at is None


def test_list_tasks_empty(
    weaviate_client: weaviate.WeaviateClient, weaviate_mock: HTTPServer
) -> None:
    weaviate_mock.expect_request("/v1/tasks", method="GET").respond_with_json({})

    tasks = weaviate_client.debug.list_tasks()

    assert tasks == {}
