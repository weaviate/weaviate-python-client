import pytest
from pydantic import ValidationError

from weaviate.collections.classes.tenants import (
    Tenant,
    TenantCreate,
    TenantCreateActivityStatus,
    TenantUpdate,
)


@pytest.mark.parametrize("cls", [Tenant, TenantCreate, TenantUpdate])
def test_activity_status_server_spelling_is_rejected(cls) -> None:
    with pytest.raises(ValidationError, match="activityStatus"):
        cls(name="tenant1", activityStatus="HOT")


def test_activity_status_argument_is_still_supported() -> None:
    tenant = TenantCreate(
        name="tenant1", activity_status=TenantCreateActivityStatus.INACTIVE
    )

    assert tenant.activity_status == TenantCreateActivityStatus.INACTIVE
    assert tenant.model_dump(by_alias=True)["activityStatus"] == "COLD"
