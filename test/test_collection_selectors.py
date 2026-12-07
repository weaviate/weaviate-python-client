from unittest.mock import Mock

import httpx
import pytest

from weaviate.backup.sync import _Backup
from weaviate.classes.backup import BackupStorage
from weaviate.classes.export import ExportFileFormat, ExportStorage
from weaviate.connect.v4 import ConnectionSync
from weaviate.export.sync import _Export
from weaviate.util import _ServerVersion


@pytest.mark.parametrize("operation", ["backup", "restore", "export"])
@pytest.mark.parametrize("field", ["include", "exclude"])
def test_collection_selector_payload(operation: str, field: str) -> None:
    connection = Mock(spec=ConnectionSync)
    connection._weaviate_version = _ServerVersion(1, 41, 0)
    connection.post.return_value = httpx.Response(
        200, json={"id": "job", "status": "STARTED", "path": "/jobs/job", "backend": "filesystem"}
    )
    selectors = ["ns1:Articles", "ns2:newsFeed", "bookReviews"]
    expected = ["ns1:Articles", "ns2:NewsFeed", "BookReviews"]
    # Backup and restore expand wildcard patterns; export matches exact collection names.
    if operation != "export":
        selectors.extend(["ns1:*", "*:news?", "*"])
        expected.extend(["ns1:*", "*:News?", "*"])
    include = selectors if field == "include" else None
    exclude = selectors if field == "exclude" else None

    if operation == "export":
        _Export(connection).create(
            export_id="job",
            backend=ExportStorage.FILESYSTEM,
            file_format=ExportFileFormat.PARQUET,
            include_collections=include,
            exclude_collections=exclude,
        )
    else:
        backup = _Backup(connection)
        submit = backup.create if operation == "backup" else backup.restore
        submit(
            backup_id="job",
            backend=BackupStorage.FILESYSTEM,
            include_collections=include,
            exclude_collections=exclude,
        )

    payload = connection.post.call_args.kwargs["weaviate_object"]
    assert payload[field] == expected


@pytest.mark.parametrize("selector", ["", ":Articles", "ns1:", "ns1:extra:articles"])
def test_malformed_exclusion_is_rejected_before_export(selector: str) -> None:
    connection = Mock(spec=ConnectionSync)
    connection._weaviate_version = _ServerVersion(1, 41, 0)

    with pytest.raises(ValueError, match="collection selector"):
        _Export(connection).create(
            export_id="job",
            backend=ExportStorage.FILESYSTEM,
            file_format=ExportFileFormat.PARQUET,
            exclude_collections=["Articles", selector],
        )
    connection.post.assert_not_called()


def test_non_string_selector_is_rejected_before_backup() -> None:
    connection = Mock(spec=ConnectionSync)
    with pytest.raises(TypeError, match="collection selector"):
        _Backup(connection).create(
            backup_id="job",
            backend=BackupStorage.FILESYSTEM,
            include_collections=[42],  # type: ignore[list-item]
        )
    connection.post.assert_not_called()
