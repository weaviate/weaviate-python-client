from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from weaviate.types import uuid_package


class DebugRESTObject(BaseModel):
    collection: str = Field(..., alias="class")
    creation_time: datetime = Field(..., alias="creationTimeUnix")
    last_update_time: datetime = Field(..., alias="lastUpdateTimeUnix")
    properties: Dict[str, Any] = Field(...)
    tenant: Optional[str] = Field(None)
    uuid: uuid_package.UUID = Field(..., alias="id")
    vector: Optional[list[float]] = Field(None)
    vectors: Optional[Dict[str, list[float]]] = Field(None)


class DistributedTaskUnit(BaseModel):
    """A unit of a distributed task.

    `node_id` is `None` while the unit is pending and unassigned. `id` is `None` when RBAC redacts it for callers without tenant/shard read permissions.
    """

    id: Optional[str] = Field(None)  # noqa: A003
    node_id: Optional[str] = Field(None, alias="nodeId")
    status: str = Field(...)
    progress: Optional[float] = Field(None)
    error: Optional[str] = Field(None)
    updated_at: Optional[datetime] = Field(None, alias="updatedAt")
    finished_at: Optional[datetime] = Field(None, alias="finishedAt")


class DistributedTask(BaseModel):
    """Metadata about a distributed task running in the cluster.

    `finished_nodes` is always a list of node names. It is empty on Weaviate 1.37+, where completion is tracked in `units`. On previous versions, it is empty when no nodes have finished yet.
    """

    id: str = Field(...)  # noqa: A003
    version: int = Field(...)
    status: str = Field(...)
    started_at: datetime = Field(..., alias="startedAt")
    finished_at: Optional[datetime] = Field(None, alias="finishedAt")
    finished_nodes: List[str] = Field(default_factory=list, alias="finishedNodes")
    error: Optional[str] = Field(None)
    payload: Optional[Dict[str, Any]] = Field(None)
    units: Optional[List[DistributedTaskUnit]] = Field(None)

    # A nil slice of FinishedNodes serializes as JSON null, which Pydantic's default_factory does not intercept.
    @field_validator("finished_nodes", mode="before")
    @classmethod
    def _normalize_finished_nodes(cls, value: Any) -> Any:
        return [] if value is None else value
