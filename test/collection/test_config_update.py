from datetime import timedelta
from typing import Callable, Optional, Union

import pytest

from test.collection.schema import multi_vector_schema
from weaviate.collections.classes.config import (
    ObjectTTLConfigUpdate,
    Reconfigure,
    RerankerProvider,
    _CollectionConfigUpdate,
)
from weaviate.exceptions import WeaviateInvalidInputError


@pytest.mark.parametrize(
    "offset,expected",
    [(None, None), (0, 0), (timedelta(seconds=120), 120)],
)
def test_object_ttl_update_offset(
    offset: Optional[Union[int, timedelta]], expected: Optional[int]
) -> None:
    update = Reconfigure.ObjectTTL.delete_by_date_property(
        filter_expired_objects=True, ttl_offset=offset
    )
    assert update.defaultTtl == expected
    merged = update.merge_with_existing(
        {
            "enabled": True,
            "deleteOn": "expiresAt",
            "defaultTtl": 3600,
            "filterExpiredObjects": False,
        }
    )
    assert merged["defaultTtl"] == (3600 if expected is None else expected)
    assert merged["filterExpiredObjects"] is True


@pytest.mark.parametrize(
    "schema,should_error",
    [
        (multi_vector_schema(), False),
        (multi_vector_schema("bq"), True),
        (multi_vector_schema("sq"), True),
    ],
)
def test_enabling_pq_multi_vector(schema: dict, should_error: bool) -> None:
    update = _CollectionConfigUpdate(
        vectorizer_config=[
            Reconfigure.NamedVectors.update(
                name="boi",
                vector_index_config=Reconfigure.VectorIndex.hnsw(
                    quantizer=Reconfigure.VectorIndex.Quantizer.pq()
                ),
            )
        ]
    )
    if should_error:
        with pytest.raises(WeaviateInvalidInputError):
            update.merge_with_existing(schema)
        return

    new_schema = update.merge_with_existing(schema)

    assert new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["pq"]["enabled"]
    assert not new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["bq"]["enabled"]
    assert not new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["sq"]["enabled"]

    assert new_schema["vectorConfig"]["yeh"] == schema["vectorConfig"]["yeh"]


@pytest.mark.parametrize(
    "schema,should_error",
    [
        (multi_vector_schema(), False),
        (multi_vector_schema("pq"), True),
        (multi_vector_schema("sq"), True),
    ],
)
def test_enabling_bq_multi_vector(schema: dict, should_error: bool) -> None:
    update = _CollectionConfigUpdate(
        vectorizer_config=[
            Reconfigure.NamedVectors.update(
                name="boi",
                vector_index_config=Reconfigure.VectorIndex.hnsw(
                    quantizer=Reconfigure.VectorIndex.Quantizer.bq()
                ),
            )
        ]
    )
    if should_error:
        with pytest.raises(WeaviateInvalidInputError):
            update.merge_with_existing(schema)
        return

    new_schema = update.merge_with_existing(schema)

    assert not new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["pq"]["enabled"]
    assert new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["bq"]["enabled"]
    assert not new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["sq"]["enabled"]

    assert new_schema["vectorConfig"]["yeh"] == schema["vectorConfig"]["yeh"]


@pytest.mark.parametrize(
    "schema,should_error",
    [
        (multi_vector_schema(), False),
        (multi_vector_schema("pq"), True),
        (multi_vector_schema("bq"), True),
    ],
)
def test_enabling_sq_multi_vector(schema: dict, should_error: bool) -> None:
    update = _CollectionConfigUpdate(
        vectorizer_config=[
            Reconfigure.NamedVectors.update(
                name="boi",
                vector_index_config=Reconfigure.VectorIndex.hnsw(
                    quantizer=Reconfigure.VectorIndex.Quantizer.sq()
                ),
            )
        ]
    )
    if should_error:
        with pytest.raises(WeaviateInvalidInputError):
            update.merge_with_existing(schema)
        return

    new_schema = update.merge_with_existing(schema)

    assert not new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["pq"]["enabled"]
    assert not new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["bq"]["enabled"]
    assert new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["sq"]["enabled"]

    assert new_schema["vectorConfig"]["yeh"] == schema["vectorConfig"]["yeh"]


def test_replication_async_config_replace_on_update() -> None:
    """Test asyncConfig is replaced (not merged) when provided in an update."""
    schema = {
        "factor": 1,
        "asyncEnabled": True,
        "asyncConfig": {"maxWorkers": 8, "hashtreeHeight": 20},
    }
    update = Reconfigure.replication(
        async_config=Reconfigure.Replication.async_config(max_workers=16),
    )
    result = update.merge_with_existing(schema)
    assert result["asyncConfig"] == {"maxWorkers": 16}
    assert "hashtreeHeight" not in result["asyncConfig"]


def test_replication_async_config_preserved_when_async_disabled() -> None:
    """Test asyncConfig is preserved when asyncEnabled is set to False."""
    schema = {
        "factor": 1,
        "asyncEnabled": True,
        "asyncConfig": {"maxWorkers": 8, "hashtreeHeight": 20},
    }
    update = Reconfigure.replication(async_enabled=False)
    result = update.merge_with_existing(schema)
    assert result["asyncEnabled"] is False
    assert result["asyncConfig"] == {"maxWorkers": 8, "hashtreeHeight": 20}


def test_replication_async_config_preserved_when_not_provided() -> None:
    """Test asyncConfig is preserved when not provided in update."""
    schema = {
        "factor": 1,
        "asyncEnabled": True,
        "asyncConfig": {"maxWorkers": 8, "hashtreeHeight": 20},
    }
    update = Reconfigure.replication(factor=2)
    result = update.merge_with_existing(schema)
    assert result["factor"] == 2
    assert result["asyncConfig"] == {"maxWorkers": 8, "hashtreeHeight": 20}


def test_replication_async_config_reset_all_fields() -> None:
    """Passing empty async_config should replace with empty dict (server uses defaults)."""
    schema = {
        "factor": 1,
        "asyncEnabled": True,
        "asyncConfig": {"maxWorkers": 8, "hashtreeHeight": 20},
    }
    update = Reconfigure.replication(
        async_config=Reconfigure.Replication.async_config(),
    )
    result = update.merge_with_existing(schema)
    assert result["asyncConfig"] == {}


@pytest.mark.parametrize(
    "stored,update,expected",
    [
        (
            {
                "enabled": True,
                "deleteOn": "expiresAt",
                "defaultTtl": 3600,
                "filterExpiredObjects": False,
            },
            ObjectTTLConfigUpdate(enabled=True, filterExpiredObjects=True),
            {
                "enabled": True,
                "deleteOn": "expiresAt",
                "defaultTtl": 3600,
                "filterExpiredObjects": True,
            },
        ),
        (
            None,
            Reconfigure.ObjectTTL.delete_by_update_time(time_to_live=3600),
            {"enabled": True, "deleteOn": "_lastUpdateTimeUnix", "defaultTtl": 3600},
        ),
        (
            {
                "enabled": True,
                "deleteOn": "expiresAt",
                "defaultTtl": 3600,
                "filterExpiredObjects": False,
            },
            Reconfigure.ObjectTTL.disable(),
            {
                "enabled": False,
                "deleteOn": "expiresAt",
                "defaultTtl": 3600,
                "filterExpiredObjects": False,
            },
        ),
    ],
)
def test_object_ttl_update_merges_into_objectTtlConfig(
    stored: Optional[dict], update: ObjectTTLConfigUpdate, expected: dict
) -> None:
    schema = {"class": "Test"} if stored is None else {"class": "Test", "objectTtlConfig": stored}
    merged = _CollectionConfigUpdate(object_ttl_config=update).merge_with_existing(schema)
    assert "objectTTLConfig" not in merged
    assert merged["objectTtlConfig"] == expected


def _hfresh_schema(rescore_limit: int = 20) -> dict:
    """An HFresh schema, which mandates RQ and so carries no pq/bq/sq blocks."""
    return {
        "class": "HFreshRQ",
        "vectorConfig": {
            "boi": {
                "vectorizer": {"text2vec-weaviate": {}},
                "vectorIndexType": "hfresh",
                "vectorIndexConfig": {
                    "distance": "cosine",
                    "maxPostingSizeKB": 1024,
                    "searchProbe": 8,
                    "rq": {"enabled": True, "bits": 1, "rescoreLimit": rescore_limit},
                },
            }
        },
    }


def test_updating_rq_on_hfresh_without_pq_block() -> None:
    """An HFresh schema has no pq block, so the quantizer check must not subscript it."""
    schema = _hfresh_schema()
    update = _CollectionConfigUpdate(
        vector_config=Reconfigure.Vectors.update(
            name="boi",
            vector_index_config=Reconfigure.VectorIndex.hfresh(
                quantizer=Reconfigure.VectorIndex.Quantizer.rq(rescore_limit=500)
            ),
        )
    )

    new_schema = update.merge_with_existing(schema)

    assert new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["rq"]["rescoreLimit"] == 500
    assert new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["rq"]["enabled"]


def test_quantizer_check_tolerates_missing_pq_block() -> None:
    """The rq branch of the quantizer check must tolerate a schema with no pq block."""
    schema = _hfresh_schema()
    update = _CollectionConfigUpdate(
        vector_config=Reconfigure.Vectors.update(
            name="boi",
            vector_index_config=Reconfigure.VectorIndex.hfresh(
                quantizer=Reconfigure.VectorIndex.Quantizer.rq()
            ),
        )
    )

    # No KeyError: rq is the quantizer already in use, so the update is allowed through.
    update.merge_with_existing(schema)


def test_switching_quantizer_still_rejected_when_pq_enabled() -> None:
    """The guard itself must be unchanged for schemas that do have a pq block."""
    schema = multi_vector_schema("pq")
    update = _CollectionConfigUpdate(
        vectorizer_config=[
            Reconfigure.NamedVectors.update(
                name="boi",
                vector_index_config=Reconfigure.VectorIndex.hnsw(
                    quantizer=Reconfigure.VectorIndex.Quantizer.rq()
                ),
            )
        ]
    )
    with pytest.raises(WeaviateInvalidInputError):
        update.merge_with_existing(schema)


@pytest.mark.parametrize("use_deprecated_syntax", [False, True])
def test_updating_dropped_vector_index(use_deprecated_syntax: bool) -> None:
    """A vector whose index was dropped has no index config to merge into."""
    schema = multi_vector_schema()
    # shape reported by Weaviate for a vector dropped via `config.delete_vector_index()`
    schema["vectorConfig"]["boi"] = {"vectorizer": {"none": {}}, "vectorIndexType": "none"}

    hnsw = Reconfigure.VectorIndex.hnsw(ef=128)
    update = (
        _CollectionConfigUpdate(
            vectorizer_config=[
                Reconfigure.NamedVectors.update(name="boi", vector_index_config=hnsw)
            ]
        )
        if use_deprecated_syntax
        else _CollectionConfigUpdate(
            vector_config=[Reconfigure.Vectors.update(name="boi", vector_index_config=hnsw)]
        )
    )

    with pytest.raises(WeaviateInvalidInputError, match="delete_vector_index"):
        update.merge_with_existing(schema)


def test_updating_vector_next_to_dropped_vector_index() -> None:
    """Vectors that still have an index remain updatable next to a dropped one."""
    schema = multi_vector_schema()
    schema["vectorConfig"]["boi"] = {"vectorizer": {"none": {}}, "vectorIndexType": "none"}

    update = _CollectionConfigUpdate(
        vector_config=[
            Reconfigure.Vectors.update(
                name="yeh", vector_index_config=Reconfigure.VectorIndex.hnsw(ef=128)
            )
        ]
    )
    new_schema = update.merge_with_existing(schema)

    assert new_schema["vectorConfig"]["yeh"]["vectorIndexConfig"]["ef"] == 128
    assert new_schema["vectorConfig"]["boi"] == {
        "vectorizer": {"none": {}},
        "vectorIndexType": "none",
    }


def test_updating_vector_when_none_left() -> None:
    """Once every vector is dropped the server omits vectorConfig; update must not raise KeyError."""
    update = _CollectionConfigUpdate(
        vector_config=[
            Reconfigure.Vectors.update(
                name="gone", vector_index_config=Reconfigure.VectorIndex.hnsw(ef=128)
            )
        ]
    )

    with pytest.raises(WeaviateInvalidInputError, match="does not exist"):
        update.merge_with_existing({"class": "Test", "properties": []})


def _single_vector_schema(vector_index_type: str) -> dict:
    """A legacy collection with a single, unnamed vector."""
    return {
        "class": "SingleVector",
        "vectorizer": "none",
        "vectorIndexType": vector_index_type,
        "vectorIndexConfig": {"distance": "cosine", "vectorCacheMaxObjects": 1000},
    }


@pytest.mark.parametrize("argument", ["vector_index_config", "vectorizer_config"])
def test_changing_single_vector_index_type_raises(argument: str) -> None:
    """Changing the index type used to be silently dropped for a single vector (#1277)."""
    update = _CollectionConfigUpdate(**{argument: Reconfigure.VectorIndex.dynamic(threshold=1000)})

    with pytest.raises(WeaviateInvalidInputError, match="from 'flat' to 'dynamic'"):
        update.merge_with_existing(_single_vector_schema("flat"))


@pytest.mark.parametrize("use_deprecated_syntax", [False, True])
def test_changing_named_vector_index_type_raises(use_deprecated_syntax: bool) -> None:
    """Changing the index type of a named vector is rejected before reaching the server (#1277)."""
    flat = Reconfigure.VectorIndex.flat(vector_cache_max_objects=1000)
    update = (
        _CollectionConfigUpdate(
            vectorizer_config=[
                Reconfigure.NamedVectors.update(name="boi", vector_index_config=flat)
            ]
        )
        if use_deprecated_syntax
        else _CollectionConfigUpdate(
            vector_config=Reconfigure.Vectors.update(name="boi", vector_index_config=flat)
        )
    )

    with pytest.raises(WeaviateInvalidInputError, match="vector 'boi' from 'hnsw' to 'flat'"):
        update.merge_with_existing(multi_vector_schema())


def test_updating_with_same_vector_index_type_still_works() -> None:
    single = _CollectionConfigUpdate(
        vectorizer_config=Reconfigure.VectorIndex.flat(vector_cache_max_objects=5)
    ).merge_with_existing(_single_vector_schema("flat"))
    assert single["vectorIndexType"] == "flat"
    assert single["vectorIndexConfig"]["vectorCacheMaxObjects"] == 5

    named = _CollectionConfigUpdate(
        vector_config=Reconfigure.Vectors.update(
            name="boi", vector_index_config=Reconfigure.VectorIndex.hnsw(ef=128)
        )
    ).merge_with_existing(multi_vector_schema())
    assert named["vectorConfig"]["boi"]["vectorIndexType"] == "hnsw"
    assert named["vectorConfig"]["boi"]["vectorIndexConfig"]["ef"] == 128


def test_updating_rq_rescore_factor() -> None:
    schema = _hfresh_schema()
    update = _CollectionConfigUpdate(
        vector_config=Reconfigure.Vectors.update(
            name="boi",
            vector_index_config=Reconfigure.VectorIndex.hfresh(
                quantizer=Reconfigure.VectorIndex.Quantizer.rq(rescore_factor=3.5)
            ),
        )
    )

    new_schema = update.merge_with_existing(schema)

    rq = new_schema["vectorConfig"]["boi"]["vectorIndexConfig"]["rq"]
    assert rq["rescoreFactor"] == 3.5
    assert rq["rescoreLimit"] == 20


DECISION_RERANKERS = [
    (Reconfigure.Reranker.typesafeai, "reranker-typesafeai"),
    (Reconfigure.Reranker.openai, "reranker-openai"),
]


@pytest.mark.parametrize("factory,module", DECISION_RERANKERS)
def test_reranker_update_replaces_existing_reranker(
    factory: Callable[[], RerankerProvider], module: str
) -> None:
    update = _CollectionConfigUpdate(reranker_config=factory())
    merged = update.merge_with_existing({"moduleConfig": {"reranker-cohere": {"model": "m"}}})
    assert merged["moduleConfig"] == {module: {}}


@pytest.mark.parametrize("factory,module", DECISION_RERANKERS)
def test_reranker_update_without_existing_module_config(
    factory: Callable[[], RerankerProvider], module: str
) -> None:
    update = _CollectionConfigUpdate(reranker_config=factory())
    assert update.merge_with_existing({})["moduleConfig"] == {module: {}}


@pytest.mark.parametrize("factory,module", DECISION_RERANKERS)
def test_reranker_update_keeps_generative_module(
    factory: Callable[[], RerankerProvider], module: str
) -> None:
    update = _CollectionConfigUpdate(reranker_config=factory())
    merged = update.merge_with_existing(
        {"moduleConfig": {"generative-openai": {"model": "m"}, "reranker-cohere": {"model": "r"}}}
    )
    assert merged["moduleConfig"] == {"generative-openai": {"model": "m"}, module: {}}
