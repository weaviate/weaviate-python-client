import inspect
import warnings

import pytest
from pydantic import ValidationError

from weaviate.collections.classes.tenants import (
    Tenant,
    TenantCreate,
    TenantCreateActivityStatus,
    TenantUpdate,
)

TENANT_CLASSES = [Tenant, TenantCreate, TenantUpdate]


@pytest.mark.parametrize("cls", TENANT_CLASSES)
def test_activity_status_absent_from_constructor_signature(cls) -> None:
    assert "activityStatus" not in inspect.signature(cls).parameters
    assert "activity_status" in inspect.signature(cls).parameters


@pytest.mark.parametrize("cls", TENANT_CLASSES)
def test_activity_status_argument_is_deprecated(cls) -> None:
    with pytest.warns(DeprecationWarning, match="activityStatus"):
        tenant = cls(name="tenant1", activityStatus="COLD")

    assert tenant.activity_status.value == "INACTIVE"
    assert tenant.activityStatus == "COLD"
    assert tenant.model_dump() == {"name": "tenant1", "activityStatus": "COLD"}


@pytest.mark.parametrize("cls", TENANT_CLASSES)
def test_activity_status_argument_works_without_deprecation_warning(cls) -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        tenant = cls(name="tenant1", activity_status="INACTIVE")

    assert not [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert tenant.activity_status.value == "INACTIVE"
    assert tenant.activityStatus == "COLD"


@pytest.mark.parametrize("cls", TENANT_CLASSES)
def test_model_dump_produces_same_server_payload(cls) -> None:
    assert cls(name="tenant1").model_dump() == {
        "name": "tenant1",
        "activityStatus": "HOT",
    }
    assert cls(name="tenant1", activity_status="INACTIVE").model_dump() == {
        "name": "tenant1",
        "activityStatus": "COLD",
    }
    assert cls(name="tenant1", activity_status="INACTIVE").model_dump(by_alias=True) == {
        "name": "tenant1",
        "activityStatus": "COLD",
    }


def test_activity_status_argument_is_still_supported() -> None:
    tenant = TenantCreate(name="tenant1", activity_status=TenantCreateActivityStatus.INACTIVE)

    assert tenant.activity_status == TenantCreateActivityStatus.INACTIVE
    assert tenant.model_dump(by_alias=True)["activityStatus"] == "COLD"


@pytest.mark.parametrize("cls", TENANT_CLASSES)
def test_activity_status_takes_precedence_over_deprecated_argument(cls) -> None:
    with pytest.warns(DeprecationWarning, match="activityStatus"):
        tenant = cls(name="tenant1", activity_status="INACTIVE", activityStatus="HOT")

    assert tenant.activity_status.value == "INACTIVE"
    assert tenant.model_dump() == {"name": "tenant1", "activityStatus": "COLD"}


@pytest.mark.parametrize("cls", TENANT_CLASSES)
def test_invalid_activity_status_argument_is_rejected(cls) -> None:
    with pytest.raises(ValidationError, match="activityStatus"):
        cls(name="tenant1", activityStatus="INVALID")
