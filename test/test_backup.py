from datetime import datetime, timezone
from typing import Any, Dict

import pytest

from pydantic import ValidationError

from weaviate.backup.backup import BackupConfigCreate, BackupListReturn, BackupStatus


def _list_entry(**overrides: Any) -> Dict[str, Any]:
    """A single item as Weaviate's ``GET /backups/{backend}`` returns it."""
    entry: Dict[str, Any] = {
        "id": "my-backup",
        "classes": ["Article"],
        "status": "SUCCESS",
        "startedAt": "2026-08-01T10:00:00.000Z",
        "completedAt": "2026-08-01T10:05:00.000Z",
        "size": 1.5,
    }
    entry.update(overrides)
    return entry


def test_list_return_exposes_incremental_base_backup_id() -> None:
    backup = BackupListReturn(**_list_entry(incremental_base_backup_id="base-backup"))

    assert backup.incremental_base_backup_id == "base-backup"
    assert backup.backup_id == "my-backup"
    assert backup.collections == ["Article"]
    assert backup.status == BackupStatus.SUCCESS


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param(_list_entry(), id="field_omitted"),
        pytest.param(_list_entry(incremental_base_backup_id=None), id="field_null"),
    ],
)
def test_list_return_defaults_incremental_base_backup_id_to_none(entry: Dict[str, Any]) -> None:
    # The server omits the field for non-incremental backups, and only populates
    # it for callers it has confirmed as root, so absent must not be an error.
    assert BackupListReturn(**entry).incremental_base_backup_id is None


def test_list_return_maps_unset_completed_at_to_none() -> None:
    # A running backup is listed with Go's zero time as its completedAt.
    backup = BackupListReturn(
        **_list_entry(status="STARTED", completedAt="0001-01-01T00:00:00.000Z")
    )

    assert backup.completed_at is None
    assert backup.started_at == datetime(2026, 8, 1, 10, 0, tzinfo=timezone.utc)


def test_list_return_keeps_set_completed_at() -> None:
    backup = BackupListReturn(**_list_entry())

    assert backup.completed_at == datetime(2026, 8, 1, 10, 5, tzinfo=timezone.utc)


def test_backup_config_create_serializes_dedupe_fields() -> None:
    assert BackupConfigCreate()._to_dict() == {}

    cfg = BackupConfigCreate(
        cpu_percentage=50,
        dedupe_replicas=True,
        dedupe_convergence_timeout_seconds=30,
    )
    assert cfg._to_dict() == {
        "CPUPercentage": 50,
        "dedupeReplicas": True,
        "dedupeConvergenceTimeoutSeconds": 30,
    }

    assert BackupConfigCreate(dedupe_replicas=False)._to_dict() == {"dedupeReplicas": False}
    assert BackupConfigCreate(dedupe_convergence_timeout_seconds=1)._to_dict() == {
        "dedupeConvergenceTimeoutSeconds": 1
    }
    assert BackupConfigCreate(dedupe_convergence_timeout_seconds=600)._to_dict() == {
        "dedupeConvergenceTimeoutSeconds": 600
    }


@pytest.mark.parametrize("bad_timeout", [0, -1, 601, True, 1.5, "15"])
def test_backup_config_create_rejects_invalid_dedupe_timeout(bad_timeout: Any) -> None:
    with pytest.raises(ValidationError):
        BackupConfigCreate(dedupe_convergence_timeout_seconds=bad_timeout)


@pytest.mark.parametrize("bad_flag", [1, "true"])
def test_backup_config_create_rejects_non_bool_dedupe_replicas(bad_flag: Any) -> None:
    with pytest.raises(ValidationError):
        BackupConfigCreate(dedupe_replicas=bad_flag)
