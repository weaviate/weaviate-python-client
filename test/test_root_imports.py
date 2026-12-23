import pytest

import weaviate


@pytest.mark.parametrize("name", ["Collection", "Tenant"])
def test_retired_root_names_are_missing_attributes(name: str) -> None:
    assert not hasattr(weaviate, name)
    with pytest.raises(AttributeError, match=name):
        getattr(weaviate, name)
