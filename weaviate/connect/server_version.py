from datetime import UTC, date, datetime
from typing import Optional

from weaviate.util import _ServerVersion

# UTC publication dates for the stable v1.<minor>.0 releases in weaviate/weaviate.
# Append each new stable minor release here to move the support window forward.
_MINOR_RELEASE_DATES = {
    0: "2021-01-14",
    1: "2021-02-10",
    2: "2021-03-15",
    3: "2021-04-23",
    4: "2021-06-09",
    5: "2021-07-13",
    6: "2021-08-11",
    7: "2021-09-01",
    8: "2021-11-30",
    9: "2021-12-10",
    10: "2022-01-27",
    11: "2022-03-14",
    12: "2022-04-05",
    13: "2022-05-03",
    14: "2022-07-07",
    15: "2022-09-07",
    16: "2022-10-31",
    17: "2022-12-20",
    18: "2023-03-07",
    19: "2023-05-04",
    20: "2023-07-06",
    21: "2023-08-17",
    22: "2023-10-27",
    23: "2023-12-18",
    24: "2024-02-27",
    25: "2024-05-10",
    26: "2024-07-23",
    27: "2024-10-16",
    28: "2024-12-11",
    29: "2025-02-17",
    30: "2025-04-03",
    31: "2025-05-30",
    32: "2025-07-15",
    33: "2025-09-25",
    34: "2025-11-05",
    35: "2025-12-18",
    36: "2026-02-24",
    37: "2026-04-16",
    38: "2026-06-05",
    39: "2026-08-04",
    40: "2026-10-07",
    41: "2026-11-23",
}
# The latest three minor releases receive bug fixes and security patches.
_SUPPORTED_MINOR_RELEASE_COUNT = 3
_OLDEST_SUPPORTED_MINOR = max(_MINOR_RELEASE_DATES) - _SUPPORTED_MINOR_RELEASE_COUNT + 1


def _server_support_guidance(version: _ServerVersion, *, today: Optional[date] = None) -> str:
    """Describe when support ended, if known as of the current UTC date, and how to upgrade."""
    support = f"Weaviate {version} is no longer supported."
    if version.major == 1:
        published = _MINOR_RELEASE_DATES.get(version.minor + _SUPPORTED_MINOR_RELEASE_COUNT)
        if published is not None:
            support_end = date.fromisoformat(published)
            today = datetime.now(UTC).date() if today is None else today
            if today >= support_end:
                months = (today.year - support_end.year) * 12 + today.month - support_end.month
                if today.day < support_end.day:
                    months -= 1
                if months == 0:
                    elapsed = "less than a month"
                elif months == 1:
                    elapsed = "1 month"
                else:
                    elapsed = f"{months} months"
                support += (
                    " Official support, including bug fixes and security updates, "
                    f"ended {elapsed} ago."
                )

    return (
        f"{support}\n\n"
        "For new deployments, use the latest stable release. "
        "Retrieve tag_name from https://api.github.com/repos/weaviate/weaviate/releases/latest "
        "and use that exact version, without the leading v, as your Weaviate Docker image tag.\n\n"
        "For existing deployments, preserve your data. Back up first and upgrade one minor version "
        "at a time. See https://docs.weaviate.io/deploy/migration/."
    )
