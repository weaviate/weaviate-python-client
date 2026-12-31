from datetime import date

import pytest

from weaviate.connect.server_version import _server_support_guidance
from weaviate.util import _ServerVersion


@pytest.mark.parametrize(
    "version_string,expected",
    [
        ("1.2.3.a", _ServerVersion(1, 2, 3)),
        ("1.2.3.4", _ServerVersion(1, 2, 3)),
        ("v1.2.3.4", _ServerVersion(1, 2, 3)),
        ("1.2.3", _ServerVersion(1, 2, 3)),
        ("v1.2.3", _ServerVersion(1, 2, 3)),
        ("1.2", _ServerVersion(1, 2, 0)),
        ("v1.2", _ServerVersion(1, 2, 0)),
        ("1", _ServerVersion(1, 0, 0)),
        ("v1", _ServerVersion(1, 0, 0)),
        ("", _ServerVersion(0, 0, 0)),
    ],
)
def test_server_version_successful_parsing(version_string: str, expected: _ServerVersion) -> None:
    assert _ServerVersion.from_string(version_string) == expected


@pytest.mark.parametrize(
    "version_string",
    [
        "v",
        "1.v2.3",
        "1.2.b3",
    ],
)
def test_server_version_unsuccessful_parsing(version_string: str) -> None:
    with pytest.raises(ValueError):
        _ServerVersion.from_string(version_string)


@pytest.mark.parametrize(
    "is_valid",
    [
        _ServerVersion(1, 2, 3).is_at_least(1, 2, 3),
        _ServerVersion(1, 2, 3).is_at_least(1, 2, 2),
        _ServerVersion(1, 2, 3).is_at_least(1, 1, 3),
        _ServerVersion(1, 2, 3).is_at_least(1, 1, 2),
        _ServerVersion(1, 2, 3).is_at_least(0, 2, 3),
        _ServerVersion(1, 2, 3).is_at_least(0, 2, 2),
        _ServerVersion(1, 2, 3).is_at_least(0, 1, 3),
        _ServerVersion(1, 2, 3).is_at_least(0, 1, 2),
        not _ServerVersion(1, 2, 3).is_at_least(1, 2, 4),
        not _ServerVersion(1, 2, 3).is_at_least(1, 3, 3),
        not _ServerVersion(1, 2, 3).is_at_least(1, 3, 4),
        not _ServerVersion(1, 2, 3).is_at_least(2, 2, 3),
        not _ServerVersion(1, 2, 3).is_at_least(2, 2, 4),
        not _ServerVersion(1, 2, 3).is_at_least(2, 3, 3),
        not _ServerVersion(1, 2, 3).is_at_least(2, 3, 4),
        not _ServerVersion(0, 0, 0).is_at_least(0, 0, 1),
    ],
)
def test_server_version_is_at_least(is_valid: bool) -> None:
    assert is_valid


@pytest.mark.parametrize(
    "version,expected",
    [
        ("1.36.9", False),
        ("1.37.14", False),
        ("1.37.15", True),
        ("1.38.7", False),
        ("1.38.8", True),
        ("1.39.0", True),
        ("1.40.0", True),
    ],
)
def test_server_version_is_at_least_any(version: str, expected: bool) -> None:
    assert (
        _ServerVersion.from_string(version).is_at_least_any((1, 37, 15), (1, 38, 8), (1, 39, 0))
        is expected
    )


def test_server_version_magic_methods() -> None:
    # Test __eq__
    assert _ServerVersion(1, 2, 3) == _ServerVersion(1, 2, 3)
    # Test __neq__
    assert _ServerVersion(1, 2, 3) != _ServerVersion(1, 2, 2)

    # Test __lt__
    assert _ServerVersion(1, 2, 2) < _ServerVersion(1, 2, 3)
    assert _ServerVersion(1, 1, 3) < _ServerVersion(1, 2, 3)
    assert _ServerVersion(0, 2, 3) < _ServerVersion(1, 2, 3)

    # Test __le__
    assert _ServerVersion(1, 2, 3) <= _ServerVersion(1, 2, 3)
    assert _ServerVersion(1, 2, 2) <= _ServerVersion(1, 2, 3)
    assert _ServerVersion(1, 1, 3) <= _ServerVersion(1, 2, 3)
    assert _ServerVersion(0, 2, 3) <= _ServerVersion(1, 2, 3)

    # Test __gt__
    assert _ServerVersion(1, 2, 4) > _ServerVersion(1, 2, 3)
    assert _ServerVersion(1, 3, 3) > _ServerVersion(1, 2, 3)
    assert _ServerVersion(2, 2, 3) > _ServerVersion(1, 2, 3)

    # Test __ge__
    assert _ServerVersion(1, 2, 3) >= _ServerVersion(1, 2, 3)
    assert _ServerVersion(1, 2, 4) >= _ServerVersion(1, 2, 3)
    assert _ServerVersion(1, 3, 3) >= _ServerVersion(1, 2, 3)
    assert _ServerVersion(2, 2, 3) >= _ServerVersion(1, 2, 3)


def test_server_support_guidance() -> None:
    assert _server_support_guidance(_ServerVersion(1, 32, 4), today=date(2026, 12, 30)) == (
        "Weaviate 1.32.4 is no longer supported. "
        "Official support, including bug fixes and security updates, ended 12 months ago.\n\n"
        "For new deployments, use the latest stable release. "
        "Retrieve tag_name from https://api.github.com/repos/weaviate/weaviate/releases/latest "
        "and use that exact version, without the leading v, as your Weaviate Docker image tag.\n\n"
        "For existing deployments, preserve your data. Back up first and upgrade one minor version "
        "at a time. See https://docs.weaviate.io/deploy/migration/."
    )


@pytest.mark.parametrize(
    "version,today,elapsed",
    [
        ("1.38.7", date(2026, 11, 22), None),
        ("1.38.7", date(2026, 11, 23), "less than a month"),
        ("1.38.7", date(2026, 12, 22), "less than a month"),
        ("1.38.7", date(2026, 12, 23), "1 month"),
        ("0.0.0", date(2026, 12, 30), None),
    ],
)
def test_server_support_guidance_elapsed_months(
    version: str, today: date, elapsed: str | None
) -> None:
    guidance = _server_support_guidance(_ServerVersion.from_string(version), today=today)
    expected = f"Weaviate {version} is no longer supported."
    if elapsed is not None:
        expected += (
            f" Official support, including bug fixes and security updates, ended {elapsed} ago."
        )
    assert guidance.split("\n\n", 1)[0] == expected
