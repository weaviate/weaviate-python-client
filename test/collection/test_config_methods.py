from typing import Any, Dict, Optional

import pytest

from weaviate.collections.classes.config import (
    Rerankers,
    Tokenization,
    TokenizerUserDictConfig,
    TokenizerUserDictReplacement,
    VectorIndexType,
    _MultiVectorConfig,
    _MuveraConfig,
    _VectorIndexConfigHFresh,
    _VectorIndexConfigNone,
)
from weaviate.exceptions import SchemaValidationError
from weaviate.collections.classes.config_methods import (
    _collection_config_from_json,
    _collection_config_simple_from_json,
    _collection_configs_simple_from_json,
    _nested_properties_from_config,
    _properties_from_config,
)

HNSW_CONFIG = {
    "skip": False,
    "cleanupIntervalSeconds": 300,
    "maxConnections": 64,
    "efConstruction": 128,
    "ef": -1,
    "dynamicEfMin": 100,
    "dynamicEfMax": 500,
    "dynamicEfFactor": 8,
    "vectorCacheMaxObjects": 1000000000000,
    "flatSearchCutoff": 40000,
    "distance": "cosine",
}


def _schema_with_vector_config(vector_config: Dict[str, Any]) -> Dict[str, Any]:
    """Build a minimal collection schema, as returned by Weaviate, around the given vectorConfig."""
    return {
        "class": "TestCollection",
        "vectorConfig": vector_config,
        "properties": [],
        "invertedIndexConfig": {
            "bm25": {"b": 0.75, "k1": 1.2},
            "cleanupIntervalSeconds": 60,
            "stopwords": {"preset": "en", "additions": None, "removals": None},
        },
        "multiTenancyConfig": {"enabled": False},
        "replicationConfig": {"factor": 1, "deletionStrategy": "NoAutomatedResolution"},
        "shardingConfig": {
            "virtualPerPhysical": 128,
            "desiredCount": 1,
            "actualCount": 1,
            "desiredVirtualCount": 128,
            "actualVirtualCount": 128,
            "key": "_id",
            "strategy": "hash",
            "function": "murmur3",
        },
    }


def test_collection_config_from_json_with_dropped_vector_index() -> None:
    """A vector whose index was dropped is returned without a vectorIndexConfig."""
    # Shape returned by Weaviate after `collection.config.delete_vector_index("dropped")`:
    # the entry stays in the schema, `vectorIndexType` becomes "none" and `vectorIndexConfig`
    # is omitted entirely.
    schema = _schema_with_vector_config(
        {
            "dropped": {"vectorizer": {"none": {}}, "vectorIndexType": "none"},
            "kept": {
                "vectorizer": {"none": {}},
                "vectorIndexType": "hnsw",
                "vectorIndexConfig": HNSW_CONFIG,
            },
        }
    )

    config = _collection_config_from_json(schema)

    assert config.vector_config is not None
    assert isinstance(config.vector_config["dropped"].vector_index_config, _VectorIndexConfigNone)
    assert config.vector_config["dropped"].vector_index_config.vector_index_type() == "none"
    assert not isinstance(config.vector_config["kept"].vector_index_config, _VectorIndexConfigNone)

    # The dropped vector must round-trip back to the "none" index type the server reported.
    as_dict = config.to_dict()
    assert as_dict["vectorConfig"]["dropped"]["vectorIndexType"] == VectorIndexType.NONE.value
    assert "vectorIndexConfig" not in as_dict["vectorConfig"]["dropped"]
    assert as_dict["vectorConfig"]["kept"]["vectorIndexType"] == VectorIndexType.HNSW.value


@pytest.mark.parametrize(
    "multivector",
    [
        {"enabled": True, "aggregation": "maxSim"},
        {
            "enabled": True,
            "aggregation": "maxSim",
            "muvera": {"enabled": True, "ksim": 4, "dprojections": 16, "repetitions": 10},
        },
    ],
)
def test_collection_config_to_dict_keeps_multivector(multivector: Dict[str, Any]) -> None:
    """A multi-vector index must round-trip in the shape the server accepts, or it is recreated as a regular index."""
    schema = _schema_with_vector_config(
        {
            "colbert": {
                "vectorizer": {"none": {}},
                "vectorIndexType": "hnsw",
                "vectorIndexConfig": {**HNSW_CONFIG, "multivector": multivector},
            },
            "regular": {
                "vectorizer": {"none": {}},
                "vectorIndexType": "hnsw",
                "vectorIndexConfig": HNSW_CONFIG,
            },
        }
    )

    as_dict = _collection_config_from_json(schema).to_dict()

    assert as_dict["vectorConfig"]["colbert"]["vectorIndexConfig"]["multivector"] == multivector
    assert "multiVector" not in as_dict["vectorConfig"]["colbert"]["vectorIndexConfig"]
    assert "multivector" not in as_dict["vectorConfig"]["regular"]["vectorIndexConfig"]


HFRESH_CONFIG = {
    "distance": "cosine",
    "maxPostingSizeKB": 48,
    "replicas": 4,
    "searchProbe": 256,
    "rq": {"enabled": True, "bits": 1, "rescoreLimit": 350, "trainingLimit": 0},
}


@pytest.mark.parametrize(
    "multivector,expected",
    [
        (
            {
                "enabled": True,
                "aggregation": "",
                "muvera": {"enabled": True, "ksim": 4, "dprojections": 16, "repetitions": 10},
            },
            _MultiVectorConfig(
                aggregation="",
                encoding=_MuveraConfig(enabled=True, ksim=4, dprojections=16, repetitions=10),
            ),
        ),
        (
            {
                "enabled": True,
                "aggregation": "",
                "muvera": {"enabled": False, "ksim": 4, "dprojections": 16, "repetitions": 10},
            },
            _MultiVectorConfig(aggregation="", encoding=None),
        ),
        (
            {
                "enabled": False,
                "aggregation": "",
                "muvera": {"enabled": False, "ksim": 4, "dprojections": 16, "repetitions": 10},
            },
            None,
        ),
        # servers before 1.40 omit the multivector block for HFresh
        (None, None),
    ],
)
def test_collection_config_from_json_hfresh_multi_vector(
    multivector: Optional[Dict[str, Any]], expected: Optional[_MultiVectorConfig]
) -> None:
    index_config = dict(HFRESH_CONFIG)
    if multivector is not None:
        index_config["multivector"] = multivector
    schema = _schema_with_vector_config(
        {
            "mv": {
                "vectorizer": {"none": {}},
                "vectorIndexType": "hfresh",
                "vectorIndexConfig": index_config,
            }
        }
    )

    config = _collection_config_from_json(schema)

    assert config.vector_config is not None
    vic = config.vector_config["mv"].vector_index_config
    assert isinstance(vic, _VectorIndexConfigHFresh)
    assert vic.multi_vector == expected
    assert vic.max_posting_size_kb == 48
    assert vic.search_probe == 256


def test_collection_config_from_json_missing_vector_index_config_raises() -> None:
    """A non-dropped vector missing its vectorIndexConfig must fail fast, not parse as None."""
    schema = _schema_with_vector_config(
        {"broken": {"vectorizer": {"none": {}}, "vectorIndexType": "hnsw"}}
    )

    with pytest.raises(SchemaValidationError, match="broken"):
        _collection_config_from_json(schema)


def test_collection_config_from_json_unknown_vector_index_type_raises() -> None:
    """An index type the client does not know is reported as such, not as a missing config."""
    # `vectorIndexConfig` is present and populated; only the type is unknown to this client.
    schema = _schema_with_vector_config(
        {
            "future": {
                "vectorizer": {"none": {}},
                "vectorIndexType": "spann",
                "vectorIndexConfig": {"distance": "cosine", "searchListSize": 100},
            }
        }
    )

    with pytest.raises(SchemaValidationError, match="unknown vectorIndexType"):
        _collection_config_from_json(schema)


def _schema_without_any_vector() -> Dict[str, Any]:
    """Schema of a named-vector collection whose vectors were all dropped.

    Once the drops finalize the server removes every `vectorConfig` entry, so the block is
    omitted, and a named-vector collection never has a top-level `vectorizer`, `vectorIndexType`
    or `vectorIndexConfig`. (A legacy single-vector collection cannot reach this shape: the server
    rejects dropping its index, so it always keeps a top-level `vectorizer`.)
    """
    return {
        "class": "TestCollection",
        "properties": [],
        "invertedIndexConfig": {
            "bm25": {"b": 0.75, "k1": 1.2},
            "cleanupIntervalSeconds": 60,
            "stopwords": {"preset": "en", "additions": None, "removals": None},
        },
        "multiTenancyConfig": {"enabled": False},
        "replicationConfig": {"factor": 1, "deletionStrategy": "NoAutomatedResolution"},
        "shardingConfig": {
            "virtualPerPhysical": 128,
            "desiredCount": 1,
            "actualCount": 1,
            "desiredVirtualCount": 128,
            "actualVirtualCount": 128,
            "key": "_id",
            "strategy": "hash",
            "function": "murmur3",
        },
    }


def test_collection_config_from_json_all_vectors_dropped() -> None:
    """A collection whose vectors were all dropped has no top-level vectorizer."""
    config = _collection_config_from_json(_schema_without_any_vector())

    assert config.vectorizer is None
    assert config.vector_index_type is None
    assert config.vector_config is None


def test_collection_config_simple_from_json_all_vectors_dropped() -> None:
    """`collections.list_all()` must not choke on a collection whose vectors were all dropped."""
    config = _collection_config_simple_from_json(_schema_without_any_vector())

    assert config.vectorizer is None
    assert config.vector_config is None


def test_collection_config_simple_from_json_with_none_vectorizer_config() -> None:
    """Test that _collection_configs_simple_from_json handles None vectorizer config."""
    schema = {
        "classes": [
            {
                "class": "TestCollection",
                "vectorConfig": {
                    "default": {
                        "vectorizer": {"text2vec-transformers": None},
                        "vectorIndexType": "hnsw",
                        "vectorIndexConfig": {
                            "skip": False,
                            "cleanupIntervalSeconds": 300,
                            "maxConnections": 64,
                            "efConstruction": 128,
                            "ef": -1,
                            "dynamicEfMin": 100,
                            "dynamicEfMax": 500,
                            "dynamicEfFactor": 8,
                            "vectorCacheMaxObjects": 1000000000000,
                            "flatSearchCutoff": 40000,
                            "distance": "cosine",
                        },
                    }
                },
                "properties": [],
                "invertedIndexConfig": {
                    "bm25": {"b": 0.75, "k1": 1.2},
                    "cleanupIntervalSeconds": 60,
                    "stopwords": {"preset": "en", "additions": None, "removals": None},
                },
                "replicationConfig": {"factor": 1, "deletionStrategy": "NoAutomatedResolution"},
                "shardingConfig": {
                    "virtualPerPhysical": 128,
                    "desiredCount": 1,
                    "actualCount": 1,
                    "desiredVirtualCount": 128,
                    "actualVirtualCount": 128,
                    "key": "_id",
                    "strategy": "hash",
                    "function": "murmur3",
                },
                "vectorIndexType": "hnsw",
                "vectorIndexConfig": {
                    "skip": False,
                    "cleanupIntervalSeconds": 300,
                    "maxConnections": 64,
                    "efConstruction": 128,
                    "ef": -1,
                    "dynamicEfMin": 100,
                    "dynamicEfMax": 500,
                    "dynamicEfFactor": 8,
                    "vectorCacheMaxObjects": 1000000000000,
                    "flatSearchCutoff": 40000,
                    "distance": "cosine",
                },
            }
        ]
    }

    configs = _collection_configs_simple_from_json(schema)
    assert "TestCollection" in configs
    vec_config = configs["TestCollection"].vector_config
    assert vec_config is not None
    assert "default" in vec_config
    assert vec_config["default"].vectorizer.model == {}
    assert vec_config["default"].vectorizer.source_properties is None


def _make_text_prop(name: str, **extra) -> dict:
    base = {
        "name": name,
        "dataType": ["text"],
        "indexFilterable": True,
        "indexSearchable": True,
        "indexRangeFilters": False,
        "tokenization": "word",
    }
    base.update(extra)
    return base


def test_properties_from_config_parses_text_analyzer() -> None:
    schema = {
        "vectorizer": "none",
        "properties": [
            _make_text_prop(
                "title",
                textAnalyzer={"asciiFold": True, "asciiFoldIgnore": ["é"]},
            ),
            _make_text_prop("body"),
        ],
    }
    props = _properties_from_config(schema)
    title = next(p for p in props if p.name == "title")
    body = next(p for p in props if p.name == "body")

    assert title.text_analyzer is not None
    assert title.text_analyzer.ascii_fold is True
    assert title.text_analyzer.ascii_fold_ignore == ["é"]

    assert body.text_analyzer is None

    # The dataclass round-trips back to the wire format.
    assert title.to_dict()["textAnalyzer"] == {
        "asciiFold": True,
        "asciiFoldIgnore": ["é"],
    }
    assert "textAnalyzer" not in body.to_dict()


def test_properties_from_config_text_analyzer_omitted_when_no_ascii_fold() -> None:
    """If the server response omits asciiFold, the client treats text_analyzer as unset."""
    schema = {
        "vectorizer": "none",
        "properties": [
            # Server response with textAnalyzer present but no asciiFold key
            _make_text_prop("title", textAnalyzer={"asciiFoldIgnore": ["é"]}),
        ],
    }
    title = _properties_from_config(schema)[0]
    assert title.text_analyzer is None


def test_nested_properties_from_config_parses_text_analyzer() -> None:
    nested = _nested_properties_from_config(
        [
            _make_text_prop(
                "title",
                textAnalyzer={"asciiFold": True, "asciiFoldIgnore": ["ñ"]},
            ),
        ]
    )
    assert nested[0].text_analyzer is not None
    assert nested[0].text_analyzer.ascii_fold is True
    assert nested[0].text_analyzer.ascii_fold_ignore == ["ñ"]
    assert nested[0].to_dict()["textAnalyzer"] == {
        "asciiFold": True,
        "asciiFoldIgnore": ["ñ"],
    }


def test_properties_from_config_parses_stopword_preset_only() -> None:
    """A property with only stopwordPreset (no asciiFold) must still produce a text_analyzer."""
    schema = {
        "vectorizer": "none",
        "properties": [
            _make_text_prop("title", textAnalyzer={"stopwordPreset": "fr"}),
        ],
    }
    title = _properties_from_config(schema)[0]
    assert title.text_analyzer is not None
    assert title.text_analyzer.ascii_fold is False
    assert title.text_analyzer.ascii_fold_ignore is None
    assert title.text_analyzer.stopword_preset == "fr"


def test_properties_from_config_parses_combined_text_analyzer() -> None:
    schema = {
        "vectorizer": "none",
        "properties": [
            _make_text_prop(
                "title",
                textAnalyzer={
                    "asciiFold": True,
                    "asciiFoldIgnore": ["é"],
                    "stopwordPreset": "fr",
                },
            ),
        ],
    }
    title = _properties_from_config(schema)[0]
    assert title.text_analyzer is not None
    assert title.text_analyzer.ascii_fold is True
    assert title.text_analyzer.ascii_fold_ignore == ["é"]
    assert title.text_analyzer.stopword_preset == "fr"


def _full_schema(class_name: str, **inverted_overrides) -> dict:
    inverted = {
        "bm25": {"b": 0.75, "k1": 1.2},
        "cleanupIntervalSeconds": 60,
        "stopwords": {"preset": "en", "additions": None, "removals": None},
    }
    inverted.update(inverted_overrides)
    return {
        "class": class_name,
        "vectorizer": "none",
        "properties": [],
        "invertedIndexConfig": inverted,
        "replicationConfig": {"factor": 1, "deletionStrategy": "NoAutomatedResolution"},
        "shardingConfig": {
            "virtualPerPhysical": 128,
            "desiredCount": 1,
            "actualCount": 1,
            "desiredVirtualCount": 128,
            "actualVirtualCount": 128,
            "key": "_id",
            "strategy": "hash",
            "function": "murmur3",
        },
        "vectorIndexType": "hnsw",
        "vectorIndexConfig": {
            "skip": False,
            "cleanupIntervalSeconds": 300,
            "maxConnections": 64,
            "efConstruction": 128,
            "ef": -1,
            "dynamicEfMin": 100,
            "dynamicEfMax": 500,
            "dynamicEfFactor": 8,
            "vectorCacheMaxObjects": 1000000000000,
            "flatSearchCutoff": 40000,
            "distance": "cosine",
        },
    }


def test_collection_config_parses_stopword_presets() -> None:
    """The inverted index config exposes stopwordPresets when present in the schema."""
    schema = _full_schema(
        "TestStopwordPresets",
        stopwordPresets={
            "fr": ["le", "la", "les"],
            "es": ["el", "la", "los"],
        },
    )
    full = _collection_config_from_json(schema)
    assert full.inverted_index_config.stopword_presets == {
        "fr": ["le", "la", "les"],
        "es": ["el", "la", "los"],
    }


def test_collection_config_stopword_presets_absent() -> None:
    """If the server response omits stopwordPresets, the parsed value is None."""
    schema = _full_schema("TestNoStopwordPresets")
    full = _collection_config_from_json(schema)
    assert full.inverted_index_config.stopword_presets is None


_TOKENIZER_USER_DICT_WIRE = [
    {
        "tokenizer": "kagome_ja",
        "replacements": [
            {"source": "Weaviate", "target": "We Aviate"},
            {"source": "東京スカイツリー", "target": "東京 スカイツリー"},
        ],
    },
    {"tokenizer": "kagome_kr", "replacements": [{"source": "위비에이트", "target": "위비 에이트"}]},
]


def test_collection_config_parses_tokenizer_user_dict() -> None:
    """The inverted index config exposes tokenizerUserDict when present in the schema."""
    schema = _full_schema("TestTokenizerUserDict", tokenizerUserDict=_TOKENIZER_USER_DICT_WIRE)
    full = _collection_config_from_json(schema)
    assert full.inverted_index_config.tokenizer_user_dict == [
        TokenizerUserDictConfig(
            tokenizer=Tokenization.KAGOME_JA,
            replacements=[
                TokenizerUserDictReplacement(source="Weaviate", target="We Aviate"),
                TokenizerUserDictReplacement(source="東京スカイツリー", target="東京 スカイツリー"),
            ],
        ),
        TokenizerUserDictConfig(
            tokenizer=Tokenization.KAGOME_KR,
            replacements=[TokenizerUserDictReplacement(source="위비에이트", target="위비 에이트")],
        ),
    ]


@pytest.mark.parametrize("value", [None, []])
def test_collection_config_tokenizer_user_dict_absent(value: Optional[list]) -> None:
    """If the server omits tokenizerUserDict (or sends it empty), the parsed value is None."""
    overrides = {} if value is None else {"tokenizerUserDict": value}
    full = _collection_config_from_json(_full_schema("TestNoTokenizerUserDict", **overrides))
    assert full.inverted_index_config.tokenizer_user_dict is None


def test_collection_config_tokenizer_user_dict_to_dict_round_trips() -> None:
    """to_dict() emits the wire shape, so the config can be fed back to create_from_dict()."""
    schema = _full_schema(
        "TestTokenizerUserDictToDict", tokenizerUserDict=_TOKENIZER_USER_DICT_WIRE
    )
    full = _collection_config_from_json(schema)
    assert full.to_dict()["invertedIndexConfig"]["tokenizerUserDict"] == _TOKENIZER_USER_DICT_WIRE


@pytest.mark.parametrize("rescore_factor", [None, -1, 2.5])
def test_collection_config_from_json_quantizer_rescore_factor(
    rescore_factor: Optional[float],
) -> None:
    index_config = dict(HFRESH_CONFIG)
    if rescore_factor is not None:
        index_config["rq"] = {**HFRESH_CONFIG["rq"], "rescoreFactor": rescore_factor}
    schema = _schema_with_vector_config(
        {
            "vec": {
                "vectorizer": {"none": {}},
                "vectorIndexType": "hfresh",
                "vectorIndexConfig": index_config,
            }
        }
    )

    config = _collection_config_from_json(schema)

    assert config.vector_config is not None
    quantizer = config.vector_config["vec"].vector_index_config.quantizer
    assert quantizer is not None
    assert quantizer.rescore_limit == 350
    assert quantizer.rescore_factor == rescore_factor


@pytest.mark.parametrize(
    "parser", [_collection_config_from_json, _collection_config_simple_from_json]
)
@pytest.mark.parametrize(
    "module,expected,model",
    [
        ("reranker-typesafeai", Rerankers.TYPESAFEAI, "jev-latest"),
        ("reranker-openai", Rerankers.OPENAI, "gpt-6-luna"),
    ],
)
def test_collection_config_from_json_with_decision_rerankers(
    parser: Any, module: str, expected: Rerankers, model: str
) -> None:
    """The typesafeai and openai reranker modules parse to their `Rerankers` member and keep the model."""
    schema = _full_schema("TestDecisionRerankers")
    schema["moduleConfig"] = {module: {"model": model}}

    parsed = parser(schema)

    assert parsed.reranker_config.reranker is expected
    assert parsed.reranker_config.model == {"model": model}
