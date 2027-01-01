from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, cast

from pydantic import BaseModel, Field, field_validator

from weaviate.backup.backup_location import _BackupLocationConfig
from weaviate.util import _zero_time_to_none

STORAGE_NAMES = {
    "filesystem",
    "s3",
    "gcs",
    "azure",
}


class BackupCompressionLevel(str, Enum):
    """Which compression level should be used to compress the backup."""

    DEFAULT = "DefaultCompression"
    BEST_SPEED = "BestSpeed"
    BEST_COMPRESSION = "BestCompression"
    ZSTD_BEST_SPEED = "ZstdBestSpeed"
    ZSTD_DEFAULT = "ZstdDefaultCompression"
    ZSTD_BEST_COMPRESSION = "ZstdBestCompression"
    NO_COMPRESSION = "NoCompression"


class BackupStorage(str, Enum):
    """Which backend should be used to write the backup to."""

    FILESYSTEM = "filesystem"
    S3 = "s3"
    GCS = "gcs"
    AZURE = "azure"


class BackupStatus(str, Enum):
    """The status of a backup."""

    STARTED = "STARTED"
    TRANSFERRING = "TRANSFERRING"
    TRANSFERRED = "TRANSFERRED"
    CANCELLING = "CANCELLING"
    FINALIZING = "FINALIZING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELED = "CANCELED"


class _BackupConfigBase(BaseModel):
    CPUPercentage: Optional[int] = Field(default=None, alias="cpu_percentage")

    def _to_dict(self) -> Dict[str, Any]:
        ret = cast(dict, self.model_dump(exclude_none=True))

        for key, val in ret.items():
            if isinstance(val, _BackupLocationConfig):
                ret[key] = val._to_dict()

        return ret


class BackupConfigCreate(_BackupConfigBase):
    """Options to configure the backup when creating a backup."""

    ChunkSize: Optional[int] = Field(
        default=None,
        alias="chunk_size",
        description="DEPRECATED: This parameter no longer has any effect.",
        exclude=True,
    )
    CompressionLevel: Optional[BackupCompressionLevel] = Field(
        default=None, alias="compression_level"
    )
    dedupeReplicas: Optional[bool] = Field(
        default=None,
        alias="dedupe_replicas",
        strict=True,
        description=(
            "If True, shards of replicated collections proven in sync by async-replication "
            "checkpoints are archived by one replica instead of all. Requires Weaviate 1.40.0+, "
            "async replication, BACKUP_DEDUPE_ENABLED=true (or runtime config "
            "backup_dedupe_enabled), and a Weaviate license key on every node."
        ),
    )
    dedupeConvergenceTimeoutSeconds: Optional[int] = Field(
        default=None,
        alias="dedupe_convergence_timeout_seconds",
        ge=1,
        le=600,
        strict=True,
        description=(
            "Seconds the coordinator waits for replica convergence proof before falling back to "
            "archiving every replica (1-600). Only used when dedupe_replicas is True. Requires "
            "Weaviate 1.40.0+."
        ),
    )


class BackupConfigRestore(_BackupConfigBase):
    """Options to configure the backup when restoring a backup."""


class BackupStatusReturn(BaseModel):
    """Return type of the backup status methods."""

    error: Optional[str] = Field(default=None)
    status: BackupStatus
    path: str
    backup_id: str = Field(alias="id")
    size: float = Field(default=0)


class BackupReturn(BackupStatusReturn):
    """Return type of the backup creation and restore methods."""

    collections: List[str] = Field(default_factory=list, alias="classes")


class BackupListReturn(BaseModel):
    """Return type of the backup list method."""

    collections: List[str] = Field(default_factory=list, alias="classes")
    status: BackupStatus
    backup_id: str = Field(alias="id")
    started_at: Optional[datetime] = Field(alias="startedAt", default=None)
    completed_at: Optional[datetime] = Field(alias="completedAt", default=None)
    size: float = Field(default=0)
    # None when the backup is not incremental, and also when the server omits the
    # field: it is only returned to callers Weaviate has confirmed as root.
    incremental_base_backup_id: Optional[str] = Field(default=None)

    @field_validator("completed_at")
    @classmethod
    def _completed_at_unset_to_none(cls, v: Optional[datetime]) -> Optional[datetime]:
        return _zero_time_to_none(v)
