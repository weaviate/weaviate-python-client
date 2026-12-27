import pytest
from pytest_httpserver import HTTPServer

import weaviate
from weaviate.classes.rbac import Permissions
from weaviate.util import _ServerVersion


@pytest.mark.parametrize("answer", [True, False])
def test_has_permissions(
    weaviate_mock: HTTPServer, weaviate_client: weaviate.WeaviateClient, answer: bool
) -> None:
    weaviate_mock.expect_request(
        "/v1/authz/roles/reader/has-permission", method="POST"
    ).respond_with_json(answer)
    permissions = Permissions.collections(collection="Books", read_config=True)
    assert weaviate_client.roles.has_permissions(permissions=permissions, role="reader") is answer


@pytest.mark.parametrize(
    "principals,header",
    [({}, "false"), ({"user": [], "role": []}, "true")],
    ids=["legacy", "exact"],
)
def test_backup_principals_header_is_set_per_request(
    weaviate_mock: HTTPServer,
    weaviate_client: weaviate.WeaviateClient,
    principals: dict,
    header: str,
) -> None:
    weaviate_client._connection._weaviate_version = _ServerVersion.from_string("1.42.0")
    weaviate_mock.expect_request("/v1/authz/roles", method="POST").respond_with_json({}, status=201)
    weaviate_mock.expect_request("/v1/authz/roles", method="GET").respond_with_json([])

    weaviate_client.roles.create(
        role_name="r", permissions=Permissions.backup(collection="*", manage=True, **principals)
    )
    weaviate_client.roles.list_all()

    sent = [
        (req.method, req.headers.getlist("X-Weaviate-Accept-Backup-Principals"))
        for req, _ in weaviate_mock.log
        if req.path == "/v1/authz/roles"
    ]
    assert sent == [("POST", [header]), ("GET", ["true"])]
