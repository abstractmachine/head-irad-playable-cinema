"""Tests for the Project Visualizer V0 column dashboard.

Covers three layers:
  - services.corpus_stats: ProjectColumn / tiered column data model, the
    persisted stats cache, and the illustration-index fast path that avoids
    re-scanning the whole silhouette catalog.
  - visualizers.project_visualizer's renderer (_ProjectColumnWidget) and its
    async loading pipeline (_ProjectColumnsWorker, loading state, per-tier
    signal updates) — opening the window must never block on project data.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest
from PyQt5.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PyQt5.QtGui import QColor, QFontMetrics
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QScrollArea, QTabBar

import services.corpus_stats as corpus_stats_mod
import services.illustration_index as illustration_index_mod
import services.silhouette_catalog as silhouette_catalog_mod
from tool.project_access import enroll
from styles import theme
from services.corpus_stats import (
    PROJECT_COLUMN_IDS_AND_TITLES,
    ProjectColumn,
    corpus_stats_cache_path,
    get_cached_project_columns,
    get_indexed_field_stats,
    get_illustration_stats,
    get_live_project_columns,
    get_project_columns,
    get_vocabulary_field_counts,
    load_cached_corpus_stats,
    refresh_corpus_stats_cache,
)

EXPECTED_COLUMN_IDS = (
    "movies", "gameplay", "shots", "vocabulary", "silhouettes",
    "engravings",
)


def _write_metadata(project_path, media_type, filenames):
    meta_dir = project_path / "data" / "metadata"
    meta_dir.mkdir(parents=True, exist_ok=True)
    payload = {"version": "1", "media": [{"filename": f, "title": f} for f in filenames]}
    (meta_dir / f"{media_type}.json").write_text(json.dumps(payload), encoding="utf-8")


def _write_annotations(project_path, media_type, filename, shot_count):
    ann_dir = project_path / "data" / "annotations" / "shots" / media_type
    ann_dir.mkdir(parents=True, exist_ok=True)
    payload = [{"shot": {"index": i}} for i in range(shot_count)]
    (ann_dir / f"{filename}.annotations.json").write_text(json.dumps(payload), encoding="utf-8")


def _media_items_datavis(count, media_type="movie"):
    items = [
        {
            "index": index,
            "title": f"{media_type.title()} {index}",
            "filename": f"{media_type}-{index}.mp4",
            "media_type": media_type,
            "media_id": f"{media_type}_{index}",
        }
        for index in range(count)
    ]
    return {"kind": "media_items", "count": len(items), "items": items}


# ---------------------------------------------------------------------------
# Data model — live tier (Movies/Gameplay/Silhouettes/Engravings)
# ---------------------------------------------------------------------------

def test_get_live_project_columns_does_not_traverse_annotations(tmp_path, monkeypatch):
    _write_metadata(tmp_path, "movie", ["a.mp4", "b.mp4"])
    _write_metadata(tmp_path, "gameplay", ["c.mp4"])
    _write_annotations(tmp_path, "movie", "a", 3)
    _write_annotations(tmp_path, "movie", "b", 2)
    monkeypatch.setattr(
        corpus_stats_mod, "_aggregate_annotated_shots",
        lambda _path: pytest.fail("Project live tier traversed shot annotations"),
    )
    monkeypatch.setattr(
        corpus_stats_mod, "get_indexed_field_stats",
        lambda _path, source: {
            "state": "ready",
            "count": 7 if source == "silhouettes" else 3,
            "fields": (
                [{"field": "animals", "count": 7}]
                if source == "silhouettes"
                else [
                    {"field": "animals", "count": 2},
                    {"field": "objects", "count": 1},
                ]
            ),
        },
    )

    columns = get_live_project_columns(str(tmp_path))

    assert [c.id for c in columns] == [
        "movies", "gameplay", "silhouettes", "engravings",
    ]
    by_id = {c.id: c for c in columns}
    assert by_id["movies"].count == 2
    assert by_id["gameplay"].count == 1
    assert by_id["silhouettes"].count == 7
    assert by_id["engravings"].count == 3
    assert all(c.state == "ready" for c in columns)
    assert by_id["movies"].datavis == {
        "kind": "media_items",
        "count": 2,
        "items": [
            {
                "index": 0, "title": "a.mp4", "filename": "a.mp4",
                "media_type": "movie", "media_id": "",
            },
            {
                "index": 1, "title": "b.mp4", "filename": "b.mp4",
                "media_type": "movie", "media_id": "",
            },
        ],
    }
    assert by_id["gameplay"].datavis == {
        "kind": "media_items",
        "count": 1,
        "items": [{
            "index": 0, "title": "c.mp4", "filename": "c.mp4",
            "media_type": "gameplay", "media_id": "",
        }],
    }
    assert by_id["silhouettes"].datavis == {
        "kind": "silhouette_fields",
        "fields": [{"field": "animals", "count": 7}],
    }
    assert by_id["engravings"].datavis == {
        "kind": "engraving_fields",
        "fields": [
            {"field": "animals", "count": 2},
            {"field": "objects", "count": 1},
        ],
    }


def test_media_item_payload_counts_reuse_the_loaded_metadata_collections(monkeypatch, tmp_path):
    calls = []

    def load_metadata(_project_path, media_type):
        calls.append(media_type)
        if media_type == "movie":
            return [
                {
                    "filename": f"movie-{index}.mp4",
                    "title": f"Movie {index}",
                    "year": 1939 + index,
                    "media_id": f"tmdb_{index}",
                }
                for index in range(314)
            ]
        return [
            {
                "filename": "gameplay-a.mp4", "title": "Gameplay A",
                "media_id": "game_a",
            },
            {
                "filename": "gameplay-b.mp4", "title": "Gameplay B",
                "media_id": "game_b",
            },
        ]

    monkeypatch.setattr(corpus_stats_mod, "load_json_metadata", load_metadata)
    monkeypatch.setattr(
        corpus_stats_mod, "get_illustration_stats",
        lambda _path: {"state": "ready", "count": 0, "labels": {}},
    )

    columns = get_live_project_columns(str(tmp_path))
    by_id = {column.id: column for column in columns}

    assert calls == ["movie", "gameplay"]
    assert by_id["movies"].count == 314
    assert by_id["movies"].datavis["count"] == len(by_id["movies"].datavis["items"]) == 314
    assert by_id["movies"].datavis["items"][0] == {
        "index": 0,
        "title": "Movie 0 (1939)",
        "filename": "movie-0.mp4",
        "media_type": "movie",
        "media_id": "tmdb_0",
    }
    assert by_id["gameplay"].count == 2
    assert by_id["gameplay"].datavis["count"] == len(by_id["gameplay"].datavis["items"]) == 2
    assert by_id["gameplay"].datavis["items"][1] == {
        "index": 1,
        "title": "Gameplay B",
        "filename": "gameplay-b.mp4",
        "media_type": "gameplay",
        "media_id": "game_b",
    }


def test_project_media_items_never_read_thumbnail_palettes(tmp_path,
    monkeypatch,
):
    import data.palette as palette_mod

    metadata = {
        "movie": [{
            "filename": "movie.mp4", "title": "Movie", "media_id": "movie_id",
        }],
        "gameplay": [{
            "filename": "gameplay.mp4", "title": "Gameplay", "media_id": "game_id",
        }],
    }
    monkeypatch.setattr(
        corpus_stats_mod, "load_json_metadata",
        lambda _project_path, media_type: metadata[media_type],
    )
    monkeypatch.setattr(
        palette_mod, "load_thumbnail_palette",
        lambda *_args: pytest.fail("Project read a thumbnail palette"),
    )
    monkeypatch.setattr(
        corpus_stats_mod, "get_illustration_stats",
        lambda _path: {"state": "ready", "count": 0, "labels": {}},
    )

    columns = get_live_project_columns(str(tmp_path))
    by_id = {column.id: column for column in columns}

    for column in ("movies", "gameplay"):
        assert "thumbnail_foreground_rgb" not in by_id[column].datavis["items"][0]


def test_get_live_project_columns_without_project_path_are_unavailable():
    columns = get_live_project_columns(None)

    assert all(c.count is None for c in columns)
    assert all(c.state == "unavailable" for c in columns)
    assert all(c.datavis == {"kind": "empty"} for c in columns)


def test_get_live_project_columns_empty_project_reports_zero_not_unavailable(tmp_path, monkeypatch):
    # An empty-but-real project directory has a known answer (zero) for
    # Movies/Gameplay. Shots is cache-owned and is not part of this tier.
    columns = get_live_project_columns(str(tmp_path))
    by_id = {c.id: c for c in columns}

    for col_id in ("movies", "gameplay"):
        assert by_id[col_id].count == 0
        assert by_id[col_id].state == "ready"

    assert by_id["movies"].datavis == {"kind": "media_items", "count": 0, "items": []}
    assert by_id["gameplay"].datavis == {"kind": "media_items", "count": 0, "items": []}
    for col_id, reason in (
        ("silhouettes", "silhouette_index_missing"),
        ("engravings", "engraving_index_missing"),
    ):
        assert by_id[col_id].count is None
        assert by_id[col_id].state == "unavailable"
        assert by_id[col_id].reason == reason
        assert by_id[col_id].datavis == {"kind": "empty"}


def test_indexed_field_stats_combine_media_with_deterministic_order(tmp_path, monkeypatch):
    def query(_project_path, source, media_type):
        assert source == "silhouettes"
        return {
            "status": "ready",
            "count": 3,
            "fields": (
                [{"field": "objects", "count": 2}, {"field": "animals", "count": 1}]
                if media_type == "movie"
                else [{"field": "animals", "count": 2}, {"field": "humans", "count": 1}]
            ),
        }

    monkeypatch.setattr(illustration_index_mod, "query_field_counts", query)

    assert get_indexed_field_stats(str(tmp_path), "silhouettes") == {
        "state": "ready",
        "count": 6,
        "fields": [
            {"field": "animals", "count": 3},
            {"field": "objects", "count": 2},
            {"field": "humans", "count": 1},
        ],
    }


def test_indexed_field_stats_preserve_valid_zero(tmp_path, monkeypatch):
    monkeypatch.setattr(
        illustration_index_mod, "query_field_counts",
        lambda *_args: {"status": "ready", "count": 0, "fields": []},
    )

    assert get_indexed_field_stats(str(tmp_path), "engravings") == {
        "state": "ready", "count": 0, "fields": [],
    }


def test_indexed_field_stats_preserve_values_from_usable_stale_index(tmp_path, monkeypatch):
    monkeypatch.setattr(
        illustration_index_mod, "query_field_counts",
        lambda _project_path, _source, media_type: (
            {
                "status": "stale", "count": 3,
                "fields": [{"field": "objects", "count": 3}],
            }
            if media_type == "movie"
            else {
                "status": "ready", "count": 1,
                "fields": [{"field": "animals", "count": 1}],
            }
        ),
    )

    assert get_indexed_field_stats(str(tmp_path), "silhouettes") == {
        "state": "stale",
        "reason": "silhouette_index_stale",
        "count": 4,
        "fields": [
            {"field": "objects", "count": 3},
            {"field": "animals", "count": 1},
        ],
    }


def test_indexed_field_stats_preserve_synthetic_silhouette_category(tmp_path, monkeypatch):
    monkeypatch.setattr(
        illustration_index_mod, "query_field_counts",
        lambda _project_path, _source, media_type: {
            "status": "ready",
            "count": 2 if media_type == "movie" else 1,
            "fields": (
                [{"field": "<untyped>", "count": 2, "synthetic": True}]
                if media_type == "movie"
                else [{"field": "objects", "count": 1}]
            ),
        },
    )

    assert get_indexed_field_stats(str(tmp_path), "silhouettes") == {
        "state": "ready",
        "count": 3,
        "fields": [
            {"field": "<untyped>", "count": 2, "synthetic": True},
            {"field": "objects", "count": 1},
        ],
    }


@pytest.mark.parametrize(
    ("source", "status", "expected"),
    [
        (
            "silhouettes", "missing",
            {"state": "unavailable", "reason": "silhouette_index_missing"},
        ),
        (
            "engravings", "stale",
            {"state": "stale", "reason": "engraving_index_stale"},
        ),
        (
            "engravings", "error",
            {"state": "unavailable", "reason": "engraving_index_error"},
        ),
    ],
)
def test_indexed_field_stats_surface_unusable_indexes(tmp_path,
    monkeypatch, source, status, expected,
):
    monkeypatch.setattr(
        illustration_index_mod, "query_field_counts",
        lambda *_args: {
            "status": status, "count": 0, "fields": [],
            **({"usable": False} if status == "stale" else {}),
        },
    )

    assert get_indexed_field_stats(str(tmp_path), source) == expected


def test_live_project_columns_keep_usable_stale_index_values(monkeypatch):
    monkeypatch.setattr(corpus_stats_mod, "load_json_metadata", lambda *_args: [])
    monkeypatch.setattr(
        corpus_stats_mod, "get_indexed_field_stats",
        lambda _path, source: {
            "state": "stale",
            "reason": f"{source[:-1]}_index_stale",
            "count": 4,
            "fields": [{"field": "objects", "count": 4}],
        },
    )

    columns = {column.id: column for column in get_live_project_columns("/project")}

    for source, kind in (
        ("silhouettes", "silhouette_fields"),
        ("engravings", "engraving_fields"),
    ):
        assert columns[source].state == "stale"
        assert columns[source].count == 4
        assert columns[source].datavis == {
            "kind": kind,
            "fields": [{"field": "objects", "count": 4}],
        }


def test_live_project_field_payloads_read_only_current_indexes(tmp_path, monkeypatch):
    import services.resource_resolution as resolution

    enroll(tmp_path, approved=True)
    indexed_records = {
        ("silhouettes", "movie"): [
            {"filename_stem": "film", "field": "animals", "label": "horse"},
            {"filename_stem": "film", "field": "objects", "label": "hat"},
        ],
        ("silhouettes", "gameplay"): [
            {"filename_stem": "game", "field": "animals", "label": "dog"},
        ],
        ("engravings", "movie"): [
            {"filename_stem": "film", "field": "humans", "label": "rider"},
            {"filename_stem": "film", "field": "humans", "label": "sheriff"},
        ],
        ("engravings", "gameplay"): [
            {"filename_stem": "game", "field": "animals", "label": "dog"},
        ],
    }
    for source in ("silhouettes", "engravings"):
        for media_type in ("movie", "gameplay"):
            monkeypatch.setattr(
                resolution, "indexed_publications",
                lambda _project, _source, _media_type, *, registry, rows=indexed_records[(source, media_type)]: rows,
            )
            illustration_index_mod.rebuild_index(tmp_path, source, media_type)

    def fail_scan(*_args, **_kwargs):
        pytest.fail("Project refresh traversed a canonical source catalog")

    monkeypatch.setattr(resolution, "indexed_publications", fail_scan)
    monkeypatch.setattr(silhouette_catalog_mod, "scan_catalog", fail_scan)

    columns = {column.id: column for column in get_live_project_columns(str(tmp_path))}

    assert columns["silhouettes"].count == 3
    assert columns["silhouettes"].datavis == {
        "kind": "silhouette_fields",
        "fields": [
            {"field": "animals", "count": 2},
            {"field": "objects", "count": 1},
        ],
    }
    assert columns["engravings"].count == 3
    assert columns["engravings"].datavis == {
        "kind": "engraving_fields",
        "fields": [
            {"field": "humans", "count": 2},
            {"field": "animals", "count": 1},
        ],
    }


# ---------------------------------------------------------------------------
# Data model — cached tier (Shots/Vocabulary)
# ---------------------------------------------------------------------------

def test_get_cached_project_columns_reads_stats_cache(tmp_path, monkeypatch):
    enroll(tmp_path, approved=True)
    fake_stats = {
        "annotated_shots": 5,
        "annotated_shot_types": [
            {"name": "diegetic", "count": 3, "synthetic": False},
            {"name": "<untyped>", "count": 2, "synthetic": True},
        ],
        "vocabulary_terms": 1832,
    }
    monkeypatch.setattr(
        corpus_stats_mod, "get_corpus_stats_state",
        lambda p, **kwargs: {"state": "ready", "stats": fake_stats},
    )
    monkeypatch.setattr(
        corpus_stats_mod, "load_vocabulary_index",
        lambda p, media_type, **kwargs: {
            "meta": {"total_tokens": 1832, "vocabulary_fields": ["objects"]},
            "fields": {"objects": {str(index): 1 for index in range(1832)}},
        },
    )
    monkeypatch.setattr(corpus_stats_mod, "vocabulary_cache_is_stale", lambda p, media_type, **kwargs: False)

    columns = get_cached_project_columns(str(tmp_path))

    assert [c.id for c in columns] == ["shots", "vocabulary"]
    counts = {c.id: c.count for c in columns}
    assert counts == {"shots": 5, "vocabulary": 1832}
    assert all(c.state == "ready" for c in columns)
    assert columns[0].datavis == {
        "kind": "shot_types",
        "fields": fake_stats["annotated_shot_types"],
    }
    assert sum(field["count"] for field in columns[0].datavis["fields"]) == columns[0].count
    assert columns[1].datavis == {
        "kind": "vocabulary_fields",
        "fields": [{"field": "objects", "count": 1832}],
    }


def test_get_cached_project_columns_keeps_stale_vocabulary_distinct(tmp_path, monkeypatch):
    enroll(tmp_path, approved=True)
    monkeypatch.setattr(
        corpus_stats_mod, "get_corpus_stats_state",
        lambda p, **kwargs: {
            "state": "ready",
            "stats": {
                "annotated_shots": 0, "annotated_shot_types": [],
                "vocabulary_terms": 2,
            },
        },
    )
    monkeypatch.setattr(
        corpus_stats_mod, "load_vocabulary_index",
        lambda p, media_type, **kwargs: {
            "meta": {"total_tokens": 2, "vocabulary_fields": ["objects"]},
            "fields": {"objects": {"chair": {}, "table": {}}},
        },
    )
    monkeypatch.setattr(corpus_stats_mod, "vocabulary_cache_is_stale", lambda p, media_type, **kwargs: True)

    columns = get_cached_project_columns(str(tmp_path))

    assert columns[1].count is None
    assert columns[1].state == "stale"
    assert columns[1].reason == "vocabulary_index_stale"
    assert columns[1].datavis == {"kind": "empty"}
    assert (columns[0].id, columns[0].count, columns[0].state) == (
        "shots", 0, "ready",
    )


def test_get_cached_project_columns_uses_vocabulary_index_not_snapshot_count(tmp_path, monkeypatch):
    enroll(tmp_path, approved=True)
    monkeypatch.setattr(
        corpus_stats_mod, "get_corpus_stats_state",
        lambda p, **kwargs: {
            "state": "ready",
            "stats": {
                "annotated_shots": 0, "annotated_shot_types": [],
                "vocabulary_terms": 3,
            },
        },
    )
    monkeypatch.setattr(
        corpus_stats_mod, "load_vocabulary_index",
        lambda p, media_type, **kwargs: {
            "meta": {"total_tokens": 2, "vocabulary_fields": ["objects"]},
            "fields": {"objects": {"chair": {}, "table": {}}},
        },
    )
    monkeypatch.setattr(corpus_stats_mod, "vocabulary_cache_is_stale", lambda *args, **kwargs: False)

    columns = get_cached_project_columns(str(tmp_path))

    assert columns[1].count == 2
    assert columns[1].state == "ready"
    assert columns[1].datavis["fields"] == [{"field": "objects", "count": 2}]
    assert (columns[0].id, columns[0].count) == ("shots", 0)


def test_get_cached_project_columns_rejects_mismatched_shot_type_total(tmp_path, monkeypatch):
    enroll(tmp_path, approved=True)
    monkeypatch.setattr(
        corpus_stats_mod, "get_corpus_stats_state",
        lambda _path, **kwargs: {
            "state": "ready",
            "stats": {
                "annotated_shots": 3,
                "annotated_shot_types": [
                    {"name": "diegetic", "count": 2, "synthetic": False},
                ],
                "vocabulary_terms": 0,
            },
        },
    )
    monkeypatch.setattr(
        corpus_stats_mod, "load_vocabulary_index",
        lambda *_args, **kwargs: {"meta": {"total_tokens": 0}, "fields": {}},
    )
    monkeypatch.setattr(corpus_stats_mod, "vocabulary_cache_is_stale", lambda *_args, **kwargs: False)

    shots = get_cached_project_columns(str(tmp_path))[0]

    assert shots.count is None
    assert shots.state == "stale"
    assert shots.reason == "shot_type_stats_invalid"
    assert shots.datavis == {"kind": "empty"}


def test_vocabulary_field_counts_sort_by_count_and_match_primary_total(tmp_path, monkeypatch):
    monkeypatch.setattr(
        corpus_stats_mod, "load_vocabulary_index",
        lambda p, media_type: {
            "meta": {
                "total_tokens": 6,
                "vocabulary_fields": ["settings", "objects", "animals"],
            },
            "fields": {
                "objects": {"chair": {}, "table": {}, "lamp": {}},
                "animals": {"horse": {}},
                "settings": {"interior": {}, "exterior": {}},
            },
        },
    )

    assert get_vocabulary_field_counts(str(tmp_path), expected_total=6) == [
        {"field": "objects", "count": 3},
        {"field": "settings", "count": 2},
        {"field": "animals", "count": 1},
    ]


def test_vocabulary_field_counts_surface_total_discrepancy(tmp_path, monkeypatch):
    monkeypatch.setattr(
        corpus_stats_mod, "load_vocabulary_index",
        lambda p, media_type: {
            "meta": {"total_tokens": 3, "vocabulary_fields": ["objects"]},
            "fields": {"objects": {"chair": {}, "table": {}}},
        },
    )

    with pytest.raises(ValueError, match="field total 2 does not match index total 3"):
        get_vocabulary_field_counts(str(tmp_path), expected_total=3)


def test_get_cached_project_columns_unavailable_without_cache(tmp_path, monkeypatch):
    enroll(tmp_path, approved=True)
    monkeypatch.setattr(corpus_stats_mod, "get_corpus_stats_state", lambda p, **kwargs: {"state": "missing"})

    columns = get_cached_project_columns(str(tmp_path))

    assert all(c.count is None for c in columns)
    assert all(c.state == "unavailable" for c in columns)
    assert [c.reason for c in columns] == ["corpus_stats_missing", "vocabulary_index_missing"]


def test_get_cached_project_columns_stale_without_recomputing(tmp_path, monkeypatch):
    enroll(tmp_path, approved=True)
    monkeypatch.setattr(
        corpus_stats_mod, "get_corpus_stats_state",
        lambda p, **kwargs: {"state": "stale", "stats": {"vocabulary_terms": 1}},
    )

    columns = get_cached_project_columns(str(tmp_path))

    assert all(c.count is None for c in columns)
    assert [c.state for c in columns] == ["stale", "unavailable"]
    assert [c.reason for c in columns] == ["corpus_stats_stale", "vocabulary_index_missing"]


# ---------------------------------------------------------------------------
# Data model — combined + the fixed header order used for GUI placeholders
# ---------------------------------------------------------------------------

def test_get_project_columns_combines_both_tiers_in_fixed_order(monkeypatch):
    monkeypatch.setattr(
        corpus_stats_mod, "get_corpus_stats_state",
        lambda p, **kwargs: {"state": "ready", "stats": {"vocabulary_terms": 1}},
    )

    columns = get_project_columns(None)  # live tier -> unavailable, cached tier -> ready

    assert [c.id for c in columns] == list(EXPECTED_COLUMN_IDS)
    assert [c.title for c in columns] == [
        "Movies", "Gameplay", "Shots", "Vocabulary", "Silhouettes", "Engravings",
    ]
    assert all(c.datavis == {"kind": "empty"} for c in columns)


def test_project_column_ids_and_titles_matches_get_project_columns_order():
    columns = get_project_columns(None)

    assert PROJECT_COLUMN_IDS_AND_TITLES == tuple((c.id, c.title) for c in columns)
    assert "segments" not in EXPECTED_COLUMN_IDS
    assert "flipbooks" not in EXPECTED_COLUMN_IDS
    assert "illustrations" not in EXPECTED_COLUMN_IDS


# ---------------------------------------------------------------------------
# Persisted stats cache
# ---------------------------------------------------------------------------

def test_refresh_corpus_stats_cache_writes_and_load_reads_it_back(tmp_path, monkeypatch):
    enroll(tmp_path, approved=True)
    fake_stats = {
        "movie_videos": 9,
        "annotated_shots": 5,
        "annotated_shot_types": [
            {"name": "diegetic", "count": 4, "synthetic": False},
            {"name": "<untyped>", "count": 1, "synthetic": True},
        ],
        "vocabulary_terms": 5,
    }
    monkeypatch.setattr(corpus_stats_mod, "get_corpus_stats", lambda p, **kwargs: fake_stats)

    result = refresh_corpus_stats_cache(str(tmp_path))

    assert result == fake_stats
    assert corpus_stats_cache_path(str(tmp_path)).exists()
    assert load_cached_corpus_stats(str(tmp_path)) == fake_stats


def test_load_cached_corpus_stats_missing_file_returns_none(tmp_path):
    assert load_cached_corpus_stats(str(tmp_path)) is None


def test_load_cached_corpus_stats_wrong_schema_version_returns_none(tmp_path):
    path = corpus_stats_cache_path(str(tmp_path))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": -1, "stats": {"a": 1}}), encoding="utf-8")

    assert load_cached_corpus_stats(str(tmp_path)) is None


# ---------------------------------------------------------------------------
# Illustration index — never falls back to scanning the silhouette catalog
# ---------------------------------------------------------------------------

def test_get_illustration_stats_ready_combines_both_media_types(tmp_path, monkeypatch):
    monkeypatch.setattr(
        illustration_index_mod, "load_index",
        lambda project_path, source, media_type: {"status": "ready", "count": 10, "usable": True},
    )
    monkeypatch.setattr(
        illustration_index_mod, "query_facets",
        lambda project_path, source, media_type: {"labels": [{"label": "horse", "count": 7}]},
    )

    result = get_illustration_stats(str(tmp_path))

    # Summed across both media types (movie + gameplay), since the fake
    # index reports the same values for either.
    assert result["state"] == "ready"
    assert result["count"] == 20
    assert result["labels"] == {"horse": 14}


def test_get_illustration_stats_missing_index_reports_unavailable_without_scanning(tmp_path, monkeypatch):
    monkeypatch.setattr(
        illustration_index_mod, "load_index",
        lambda project_path, source, media_type: {"status": "missing", "count": 0, "usable": False},
    )

    def _fail(*args, **kwargs):
        raise AssertionError("audit_catalog must never be called")

    monkeypatch.setattr(silhouette_catalog_mod, "audit_catalog", _fail)

    result = get_illustration_stats(str(tmp_path))

    assert result == {"state": "unavailable", "reason": "illustration_index_missing"}


def test_get_illustration_stats_stale_index_reports_stale_without_scanning(tmp_path, monkeypatch):
    def _load_index(project_path, source, media_type):
        if media_type == "movie":
            return {"status": "stale", "count": 5, "usable": True}
        return {"status": "ready", "count": 3, "usable": True}

    monkeypatch.setattr(illustration_index_mod, "load_index", _load_index)
    monkeypatch.setattr(
        illustration_index_mod, "query_facets",
        lambda project_path, source, media_type: {"labels": []},
    )

    def _fail(*args, **kwargs):
        raise AssertionError("audit_catalog must never be called")

    monkeypatch.setattr(silhouette_catalog_mod, "audit_catalog", _fail)

    result = get_illustration_stats(str(tmp_path))

    assert result == {
        "state": "stale",
        "reason": "illustration_index_stale",
        "count": 8,
        "labels": {},
    }


def test_stale_project_column_keeps_status_and_previous_datavis(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    column = ProjectColumn(
        id="silhouettes", title="Silhouettes", count=4,
        datavis={
            "kind": "silhouette_fields",
            "fields": [
                {"field": "objects", "count": 3},
                {"field": "animals", "count": 1},
            ],
        },
        state="stale", reason="silhouette_index_stale",
    )
    widget = _ProjectColumnWidget(column)
    try:
        widget.resize(140, 258)
        widget.show()
        app.processEvents()

        assert widget._count_label.text() == "INDEX STALE"
        assert f"background: {theme.WARNING_COLOR}" in widget._count_label.styleSheet()
        assert [cell.field_label.text() for cell in widget._datavis_widget._field_cells] == [
            "objects", "animals",
        ]
        assert [cell.count_label.text() for cell in widget._datavis_widget._field_cells] == [
            "3", "1",
        ]
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_stale_tooltip_uses_scoped_statistics_evidence(tmp_path, monkeypatch, app):
    from services.corpus_stats import get_corpus_stats_state
    from visualizers.project_visualizer import _ProjectColumnWidget
    from tool.project_access import canonical_registry
    import sqlite3

    enroll(tmp_path, approved=True)
    registry = canonical_registry(tmp_path)
    metadata = tmp_path / "data/metadata/movie.json"
    metadata.parent.mkdir(parents=True, exist_ok=True)
    metadata.write_text(json.dumps({"media": [{"filename": "Film.mp4", "media_id": "tmdb_1"}]}))
    with sqlite3.connect(registry) as database:
        database.execute("INSERT INTO annotation_layouts VALUES(?,?,?,?,?,?)", (
            "movie", "tmdb_1", "Film.mp4", "media-first-v1", 1,
            json.dumps({".annotations.json": "1" * 64}),
        ))
    monkeypatch.setattr(corpus_stats_mod, "get_corpus_stats", lambda *args, **kwargs: {
        "annotated_shots": 0, "annotated_shot_types": [],
    })
    refresh_corpus_stats_cache(tmp_path, registry=registry)
    with sqlite3.connect(registry) as database:
        database.execute("UPDATE annotation_layouts SET artifacts=?,revision=revision+1", (json.dumps({".annotations.json": "2" * 64}),))
    result = get_corpus_stats_state(tmp_path, registry=registry, shots_only=True)
    column = get_cached_project_columns(tmp_path, registry=registry)[0]
    widget = _ProjectColumnWidget(column)
    try:
        assert widget._count_label.text() == "STATS STALE"
        assert widget._count_label.toolTip() == result["message"]
        widget.set_column(ProjectColumn("shots", "Shots", 0, {"kind": "empty"}))
        assert widget._count_label.toolTip() == ""
    finally:
        widget.close()
        widget.deleteLater()


def test_get_illustration_stats_no_project_path_is_unavailable():
    assert get_illustration_stats(None) == {"state": "unavailable", "reason": "no_project"}


# ---------------------------------------------------------------------------
# Renderer: visualizers/project_visualizer.py
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


@pytest.fixture
def fake_prefs(monkeypatch, app, tmp_path, request):
    import visualizers.project_visualizer as project_visualizer

    existing = set(app.topLevelWidgets())
    store = {}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: store.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: store.__setitem__(key, value))
    monkeypatch.setattr("services.backup_mirror.backup_status", lambda *args: {})
    write_error_log = project_visualizer._write_error_log
    monkeypatch.setattr(
        project_visualizer, "_write_error_log",
        lambda project, *args: write_error_log(project, *args)
        if request.node.name == "test_index_failure_writes_log_and_opens_it_without_a_dialog"
        and str(project) == str(tmp_path) else None,
    )
    yield store
    for window in set(app.topLevelWidgets()) - existing:
        worker = getattr(window, "_project_columns_worker", None)
        if worker is not None:
            assert worker.wait(5000), "fixture Project worker did not drain"
        window.close()
        window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_project_visualizer_headers_appear_immediately_in_loading_state(tmp_path, app, fake_prefs, monkeypatch):
    fake_prefs["path"] = str(tmp_path)
    # Prevent the real background thread from running so we can inspect the
    # window in its just-constructed, pre-worker-completion state.
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        widgets = window._project_column_widgets
        assert list(widgets.keys()) == list(EXPECTED_COLUMN_IDS)

        layout = window._browser.layout()
        assert layout.count() == 6
        assert all(layout.stretch(i) == 1 for i in range(6))  # equal-width, responsive grid

        for col_id, title in PROJECT_COLUMN_IDS_AND_TITLES:
            widget = widgets[col_id]
            assert widget.column.state == "loading"
            assert widget._header_label.text() == title.upper()
            assert widget._count_label.text() == "loading…"
            assert widget._loading_bar._active is True
    finally:
        window.close()


def test_project_reactivation_preserves_populated_columns(tmp_path, app, fake_prefs, monkeypatch):
    from unittest.mock import Mock
    from PyQt5.QtWidgets import QWidget
    from visualizers.project_visualizer import ProjectVisualizer

    fake_prefs["path"] = str(tmp_path)
    starts = Mock()
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", starts)
    window = ProjectVisualizer()
    other = QWidget()
    try:
        window.show()
        app.processEvents()
        starts.assert_called_once()
        columns = [
            ProjectColumn(
                id=col_id, title=title, count=3,
                datavis=_media_items_datavis(3) if col_id == "movies" else {"kind": "empty"},
                state="ready",
            )
            for col_id, title in PROJECT_COLUMN_IDS_AND_TITLES
        ]
        window._on_columns_tier_ready(window._project_load_generation, columns)
        worker = window._project_columns_worker
        generation = window._project_load_generation
        widgets = dict(window._project_column_widgets)
        cells = list(widgets["movies"]._datavis_widget.findChildren(QWidget))
        updates = []
        for col_id, widget in widgets.items():
            monkeypatch.setattr(widget, "set_column", lambda column, key=col_id: updates.append(key))
        reads = Mock()
        monkeypatch.setattr(corpus_stats_mod, "get_live_project_columns", reads)
        monkeypatch.setattr(corpus_stats_mod, "get_cached_project_columns", reads)
        monkeypatch.setattr(illustration_index_mod, "query_page", reads)
        for _ in range(3):
            other.show()
            other.activateWindow()
            QTest.keyClick(other, Qt.Key_F1)
            app.processEvents()
            other.activateWindow()
            QTest.mouseClick(widgets["engravings"]._count_label, Qt.LeftButton)
            window.activateWindow()
            QApplication.sendEvent(window, QEvent(QEvent.ActivationChange))
            QApplication.sendEvent(window, QEvent(QEvent.FocusIn))
            window.hide()
            window.show()
            QTest.qWait(60)
        starts.assert_called_once()
        reads.assert_not_called()
        assert updates == []
        assert window._project_load_generation == generation
        assert window._project_columns_worker is worker
        assert window._project_load_state == "loaded"
        assert not window._column_loading_timer.isActive()
        assert window._project_column_widgets == widgets
        assert widgets["movies"]._datavis_widget.findChildren(QWidget) == cells
        for column in columns:
            assert widgets[column.id].column is column
            assert not widgets[column.id]._loading_bar._active
    finally:
        other.close()
        other.deleteLater()
        window.close()


@pytest.mark.parametrize("completion", ["illustration", "vocabulary", "statistics"])
def test_project_explicit_index_completion_updates_engraving_count(
    tmp_path, app, fake_prefs, monkeypatch, completion,
):
    from visualizers.project_visualizer import ProjectVisualizer

    fake_prefs["path"] = str(tmp_path)
    engraving_count = 2
    reads = []

    def columns(tier):
        reads.append(tier)
        ids = {"movies", "gameplay", "silhouettes", "engravings"} if tier == "live" else {"shots", "vocabulary"}
        return [
            ProjectColumn(
                id=col_id, title=title,
                count=engraving_count if col_id == "engravings" else 1,
                datavis={"kind": "empty"}, state="ready",
            )
            for col_id, title in PROJECT_COLUMN_IDS_AND_TITLES if col_id in ids
        ]

    monkeypatch.setattr(corpus_stats_mod, "get_live_project_columns", lambda path: columns("live"))
    monkeypatch.setattr(corpus_stats_mod, "get_cached_project_columns", lambda path: columns("cached"))
    window = ProjectVisualizer()
    try:
        window.show()
        assert window._project_columns_worker.wait(1000)
        app.processEvents()
        widgets = dict(window._project_column_widgets)
        assert widgets["engravings"].column.count == 2
        assert window._project_load_state == "loaded"
        assert reads == ["live", "cached"]
        engraving_count = 3
        if completion == "illustration":
            window._illustration_proc = SimpleNamespace(poll=lambda: 0)
            window._poll_illustration_cli()
        elif completion == "vocabulary":
            window._vocabulary_proc = SimpleNamespace(poll=lambda: 0)
            window._poll_vocabulary_cli()
        else:
            window._finish_index_all()
        assert window._project_columns_worker.wait(1000)
        app.processEvents()
        assert window._project_load_generation == 2
        assert window._project_load_state == "loaded"
        assert window._project_column_widgets == widgets
        assert widgets["engravings"].column.count == 3
        assert widgets["engravings"]._count_label.text() == "3"
        assert reads == ["live", "cached", "live", "cached"]
        assert not window._column_loading_timer.isActive()
    finally:
        window.close()


def test_project_tools_section_contains_scoped_actions_and_index_all(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        assert window._tools_section._title == "Tools"
        assert window._tools_section._pref_key == "project_section_tools"
        assert window.thumbnail_palettes_btn.text() == "Index Thumbnails"
        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.text() == "Index Vocabulary"
        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.index_illustrations_btn.text() == "Index Illustrations"
        assert window.index_illustrations_btn.isEnabled()
        assert window.index_statistics_btn.text() == "Index Statistics"
        assert window.index_stale_btn.text() == "Index Stale"
        assert not window.index_stale_btn.isEnabled()
        assert window.index_all_btn.text() == "Index All"
        assert window.index_all_btn.isEnabled()
        buttons_layout = window._tools_buttons_widget.layout()
        assert buttons_layout.count() == 6
        assert buttons_layout.itemAtPosition(0, 0).widget() is window.thumbnail_palettes_btn
        assert buttons_layout.itemAtPosition(0, 1).widget() is window.rebuild_vocabulary_btn
        assert buttons_layout.itemAtPosition(1, 0).widget() is window.index_illustrations_btn
        assert buttons_layout.itemAtPosition(1, 1).widget() is window.index_statistics_btn
        assert buttons_layout.itemAtPosition(2, 0).widget() is window.index_stale_btn
        assert buttons_layout.itemAtPosition(2, 1).widget() is window.index_all_btn
        assert buttons_layout.columnMinimumWidth(0) == buttons_layout.columnMinimumWidth(1)
        assert buttons_layout.columnStretch(0) == buttons_layout.columnStretch(1) == 1
        assert not window._thumbnail_palette_poll_timer.isActive()
        assert not window._vocabulary_poll_timer.isActive()
        assert not window._illustration_poll_timer.isActive()
        assert not window._index_all_poll_timer.isActive()
    finally:
        window.close()


def test_project_inspector_tab_shows_f1_suffix(tmp_path, app, fake_prefs, monkeypatch):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        tab_bar = window._inspector_shell.tabbed_panel().tab_bar()
        assert tab_bar.count() == 1
        assert tab_bar.tabText(0) == "Project"
        shortcut = tab_bar.tabButton(0, QTabBar.RightSide)
        assert isinstance(shortcut, QLabel)
        assert shortcut.text() == "F1"
        assert f"color: {theme.TEXT_DIM};" in shortcut.styleSheet()
    finally:
        window.close()


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_thumbnail_palette_cli_uses_canonical_argv_and_current_project(tmp_path,
    monkeypatch, media_type,
):
    from visualizers.project_visualizer import (
        _CLI_PATH,
        _start_thumbnail_palette_cli,
    )

    sentinel = object()
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return sentinel

    monkeypatch.setattr(
        "visualizers.project_visualizer.subprocess.Popen", fake_popen,
    )
    output_stream = object()

    result = _start_thumbnail_palette_cli(
        str(tmp_path), media_type, output_stream,
    )

    assert result is sentinel
    assert calls == [(
        [
            sys.executable,
            str(_CLI_PATH),
            "index", "palette", "create",
            "--thumbnail", "--all",
            "--media", media_type,
        ],
        {
            "cwd": str(tmp_path),
            "stdout": output_stream,
            "stderr": subprocess.STDOUT,
        },
    )]


def test_vocabulary_cli_uses_canonical_argv_and_current_project(tmp_path, monkeypatch):
    from visualizers.project_visualizer import _CLI_PATH, _start_vocabulary_cli

    sentinel = object()
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return sentinel

    monkeypatch.setattr(
        "visualizers.project_visualizer.subprocess.Popen", fake_popen,
    )
    output_stream = object()

    result = _start_vocabulary_cli(str(tmp_path), output_stream)

    assert result is sentinel
    assert calls == [(
        [
            sys.executable,
            str(_CLI_PATH),
            "index", "vocabulary", "--all", "--force",
        ],
        {
            "cwd": str(tmp_path),
            "stdout": output_stream,
            "stderr": subprocess.STDOUT,
        },
    )]


def test_statistics_cli_uses_only_stats_force(tmp_path, monkeypatch):
    from visualizers.project_visualizer import _CLI_PATH, _start_statistics_cli
    calls = []
    monkeypatch.setattr(
        "visualizers.project_visualizer.subprocess.Popen",
        lambda argv, **kwargs: calls.append((argv, kwargs)),
    )
    output = object()
    _start_statistics_cli(str(tmp_path), output)
    assert calls == [(
        [sys.executable, str(_CLI_PATH), "index", "stats", "--force"],
        {"cwd": str(tmp_path), "stdout": output, "stderr": subprocess.STDOUT},
    )]


@pytest.mark.parametrize("returncode", [0, 1])
def test_index_statistics_runs_alone_and_reports_failure(
    tmp_path, app, fake_prefs, monkeypatch, returncode,
):
    import visualizers.project_visualizer as project_mod
    fake_prefs["path"] = str(tmp_path)
    process = SimpleNamespace(poll=lambda: returncode)
    launches = []
    def start(project_path, output):
        launches.append(project_path)
        output.write(b"statistics output")
        return process
    monkeypatch.setattr(project_mod, "_start_statistics_cli", start)
    for name in ("_start_thumbnail_palette_cli", "_start_vocabulary_cli", "_start_illustration_cli"):
        monkeypatch.setattr(project_mod, name, lambda *_args: pytest.fail("unrelated indexing"))
    window = project_mod.ProjectVisualizer()
    refreshes, failures = [], []
    monkeypatch.setattr(window, "_start_project_columns_load", lambda **kwargs: refreshes.append(kwargs))
    monkeypatch.setattr(window, "_report_tools_failure", lambda *args: failures.append(args))
    try:
        QTest.mouseClick(window.index_statistics_btn, Qt.LeftButton)
        assert launches == [str(tmp_path)]
        assert window.index_statistics_btn.text() == "indexing"
        assert not window.index_all_btn.isEnabled()
        window._on_index_all()
        assert launches == [str(tmp_path)]
        window._poll_index_all_cli()
        assert window.index_statistics_btn.text() == "Index Statistics"
        assert window.index_all_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert refreshes == ([{"force": True}] if returncode == 0 else [])
        assert failures == ([] if returncode == 0 else [
            ("Indexing failed", "Statistics failed:\n\nstatistics output"),
        ])
    finally:
        window.close()


def test_illustration_cli_uses_both_media_and_current_project(tmp_path, monkeypatch):
    from visualizers.project_visualizer import _CLI_PATH, _start_illustration_cli

    sentinel = object()
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return sentinel

    monkeypatch.setattr(
        "visualizers.project_visualizer.subprocess.Popen", fake_popen,
    )
    output_stream = object()

    result = _start_illustration_cli(str(tmp_path), output_stream)

    assert result is sentinel
    assert calls == [(
        [
            sys.executable,
            str(_CLI_PATH),
            "index", "illustration", "--media", "both",
        ],
        {
            "cwd": str(tmp_path),
            "stdout": output_stream,
            "stderr": subprocess.STDOUT,
        },
    )]


@pytest.mark.parametrize("source", ["shot", "silhouettes"])
def test_untyped_audit_cli_uses_canonical_argv_and_current_project(tmp_path,
    monkeypatch, source,
):
    from visualizers.project_visualizer import _CLI_PATH, _start_untyped_audit_cli

    sentinel = object()
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return sentinel

    monkeypatch.setattr(
        "visualizers.project_visualizer.subprocess.Popen", fake_popen,
    )

    result = _start_untyped_audit_cli(str(tmp_path), source)

    assert result is sentinel
    assert calls == [(
        [
            sys.executable,
            str(_CLI_PATH),
            "index", "untyped", "--source", source,
        ],
        {"cwd": str(tmp_path)},
    )]


def test_vocabulary_tool_runs_once_then_refreshes_project_columns(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    process = FakeProcess()
    launches = []

    def fake_start(project_path, output_stream):
        launches.append((project_path, output_stream))
        return process

    monkeypatch.setattr(
        "visualizers.project_visualizer._start_vocabulary_cli", fake_start,
    )
    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.rebuild_vocabulary_btn, Qt.LeftButton)

        assert len(launches) == 1
        assert launches[0][0] == str(tmp_path)
        assert not window.rebuild_vocabulary_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.text() == "indexing"
        assert not window.thumbnail_palettes_btn.isEnabled()
        assert not window.index_illustrations_btn.isEnabled()
        assert not window.project_browse_btn.isEnabled()
        assert window._tools_loading_bar._active
        assert window._vocabulary_poll_timer.isActive()

        window._on_rebuild_vocabulary()
        window._on_thumbnail_palettes()
        assert len(launches) == 1

        process.returncode = 0
        window._poll_vocabulary_cli()

        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.text() == "Index Vocabulary"
        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.index_illustrations_btn.isEnabled()
        assert window.project_browse_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._vocabulary_poll_timer.isActive()
        assert refreshes == [True]
    finally:
        window.close()


def test_vocabulary_tool_restores_buttons_and_surfaces_cli_failure(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    process = FakeProcess()

    def fake_start(_project_path, output_stream):
        output_stream.write(b"Vocabulary rebuild failed in CLI")
        return process

    messages = []
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_vocabulary_cli", fake_start,
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer.QMessageBox.critical",
        lambda parent, title, message: messages.append((title, message)),
    )
    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.rebuild_vocabulary_btn, Qt.LeftButton)
        process.returncode = 1
        window._poll_vocabulary_cli()

        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.text() == "Index Vocabulary"
        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.index_illustrations_btn.isEnabled()
        assert window.project_browse_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._vocabulary_poll_timer.isActive()
        assert refreshes == []
        assert messages == [(
            "Vocabulary rebuild failed",
            "Vocabulary rebuild failed in CLI",
        )]
    finally:
        window.close()


def test_thumbnail_palette_tool_runs_both_media_once_then_refreshes(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    launches = []

    def fake_start(project_path, media_type, output_stream):
        process = FakeProcess()
        launches.append((project_path, media_type, output_stream, process))
        return process

    monkeypatch.setattr(
        "visualizers.project_visualizer._start_thumbnail_palette_cli",
        fake_start,
    )
    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.thumbnail_palettes_btn, Qt.LeftButton)

        assert [(path, media) for path, media, _output, _proc in launches] == [
            (str(tmp_path), "movie"),
        ]
        assert not window.thumbnail_palettes_btn.isEnabled()
        assert window.thumbnail_palettes_btn.text() == "indexing"
        assert not window.rebuild_vocabulary_btn.isEnabled()
        assert not window.index_illustrations_btn.isEnabled()
        assert window._tools_loading_bar._active
        assert window._thumbnail_palette_poll_timer.isActive()
        assert not window.project_browse_btn.isEnabled()

        QTest.mouseClick(window.thumbnail_palettes_btn, Qt.LeftButton)
        window._on_thumbnail_palettes()
        assert len(launches) == 1

        launches[0][3].returncode = 0
        window._poll_thumbnail_palette_cli()
        assert [(path, media) for path, media, _output, _proc in launches] == [
            (str(tmp_path), "movie"),
            (str(tmp_path), "gameplay"),
        ]
        assert refreshes == []

        launches[1][3].returncode = 0
        window._poll_thumbnail_palette_cli()

        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.thumbnail_palettes_btn.text() == "Index Thumbnails"
        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.index_illustrations_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._thumbnail_palette_poll_timer.isActive()
        assert window.project_browse_btn.isEnabled()
        assert refreshes == [True]
    finally:
        window.close()


def test_thumbnail_palette_tool_restores_button_and_surfaces_cli_failure(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    process = FakeProcess()
    launches = []

    def fake_start(project_path, media_type, output_stream):
        launches.append((project_path, media_type))
        output_stream.write(b"SAM3 palette build failed")
        return process

    messages = []
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_thumbnail_palette_cli",
        fake_start,
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer.QMessageBox.critical",
        lambda parent, title, message: messages.append((title, message)),
    )
    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.thumbnail_palettes_btn, Qt.LeftButton)
        process.returncode = 1
        window._poll_thumbnail_palette_cli()

        assert launches == [
            (str(tmp_path), "movie"),
            (str(tmp_path), "gameplay"),
        ]
        assert not window.thumbnail_palettes_btn.isEnabled()
        assert messages == []

        process.returncode = 0
        window._poll_thumbnail_palette_cli()

        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.thumbnail_palettes_btn.text() == "Index Thumbnails"
        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.index_illustrations_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._thumbnail_palette_poll_timer.isActive()
        assert window.project_browse_btn.isEnabled()
        assert refreshes == []
        assert len(messages) == 1
        assert messages[0][0] == "Thumbnail Palettes failed"
        assert "Movie thumbnail palettes failed" in messages[0][1]
        assert "SAM3 palette build failed" in messages[0][1]
    finally:
        window.close()


def test_illustration_tool_indexes_both_media_then_refreshes(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    process = FakeProcess()
    launches = []

    def fake_start(project_path, output_stream):
        launches.append((project_path, output_stream))
        return process

    monkeypatch.setattr(
        "visualizers.project_visualizer._start_illustration_cli", fake_start,
    )
    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.index_illustrations_btn, Qt.LeftButton)

        assert len(launches) == 1
        assert launches[0][0] == str(tmp_path)
        assert not window.index_illustrations_btn.isEnabled()
        assert window.index_illustrations_btn.text() == "indexing"
        assert not window.thumbnail_palettes_btn.isEnabled()
        assert not window.rebuild_vocabulary_btn.isEnabled()
        assert not window.project_browse_btn.isEnabled()
        assert window._tools_loading_bar._active
        assert window._illustration_poll_timer.isActive()

        window._on_index_illustrations()
        window._on_thumbnail_palettes()
        window._on_rebuild_vocabulary()
        assert len(launches) == 1

        process.returncode = 0
        window._poll_illustration_cli()

        assert window.index_illustrations_btn.isEnabled()
        assert window.index_illustrations_btn.text() == "Index Illustrations"
        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.project_browse_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._illustration_poll_timer.isActive()
        assert refreshes == [True]
    finally:
        window.close()


def test_illustration_tool_restores_controls_and_surfaces_cli_failure(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    process = FakeProcess()

    def fake_start(_project_path, output_stream):
        output_stream.write(b"Illustration index failed in CLI")
        return process

    messages = []
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_illustration_cli", fake_start,
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer.QMessageBox.critical",
        lambda parent, title, message: messages.append((title, message)),
    )
    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.index_illustrations_btn, Qt.LeftButton)
        process.returncode = 1
        window._poll_illustration_cli()

        assert window.index_illustrations_btn.isEnabled()
        assert window.index_illustrations_btn.text() == "Index Illustrations"
        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.project_browse_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._illustration_poll_timer.isActive()
        assert refreshes == []
        assert messages == [(
            "Illustration indexing failed",
            "Illustration index failed in CLI",
        )]
    finally:
        window.close()


def test_index_all_runs_every_index_in_order_then_refreshes(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    launches = []

    def launch(kind, media_type=None):
        process = FakeProcess()
        launches.append((kind, media_type, process))
        return process

    monkeypatch.setattr(
        "visualizers.project_visualizer._start_thumbnail_palette_cli",
        lambda project_path, media_type, output: launch("thumbnail", media_type),
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_vocabulary_cli",
        lambda project_path, output: launch("vocabulary"),
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_illustration_cli",
        lambda project_path, output: launch("illustration"),
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_statistics_cli",
        lambda project_path, output: launch("statistics"),
    )

    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.index_all_btn, Qt.LeftButton)

        assert [(kind, media) for kind, media, _proc in launches] == [
            ("thumbnail", "movie"),
        ]
        assert window.index_all_btn.text() == "indexing"
        assert not window.index_all_btn.isEnabled()
        assert not window.thumbnail_palettes_btn.isEnabled()
        assert not window.rebuild_vocabulary_btn.isEnabled()
        assert not window.index_illustrations_btn.isEnabled()
        assert not window.project_browse_btn.isEnabled()
        assert window._tools_loading_bar._active
        assert window._index_all_poll_timer.isActive()

        launches[-1][2].returncode = 0
        window._poll_index_all_cli()
        assert [(kind, media) for kind, media, _proc in launches] == [
            ("thumbnail", "movie"),
            ("thumbnail", "gameplay"),
        ]

        launches[-1][2].returncode = 0
        window._poll_index_all_cli()
        assert launches[-1][:2] == ("vocabulary", None)

        launches[-1][2].returncode = 0
        window._poll_index_all_cli()
        assert launches[-1][:2] == ("illustration", None)

        launches[-1][2].returncode = 0
        window._poll_index_all_cli()
        assert launches[-1][:2] == ("statistics", None)
        assert refreshes == []
        launches[-1][2].returncode = 0
        window._poll_index_all_cli()

        assert window.index_all_btn.text() == "Index All"
        assert window.index_all_btn.isEnabled()
        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.index_illustrations_btn.isEnabled()
        assert window.project_browse_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._index_all_poll_timer.isActive()
        assert refreshes == [True]
    finally:
        window.close()


def test_index_all_continues_after_failure_then_reports_without_refresh(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import ProjectVisualizer

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

    launches = []

    def fake_thumbnail(_project_path, media_type, _output):
        process = FakeProcess()
        launches.append(("thumbnail", media_type, process))
        return process

    def fake_vocabulary(_project_path, output):
        process = FakeProcess()
        output.write(b"Vocabulary failed in CLI")
        launches.append(("vocabulary", None, process))
        return process

    def fake_illustration(_project_path, _output):
        process = FakeProcess()
        launches.append(("illustration", None, process))
        return process

    monkeypatch.setattr(
        "visualizers.project_visualizer._start_thumbnail_palette_cli",
        fake_thumbnail,
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_vocabulary_cli", fake_vocabulary,
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_illustration_cli", fake_illustration,
    )
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_statistics_cli",
        lambda project, output: fake_illustration(project, output),
    )
    messages = []
    monkeypatch.setattr(
        "visualizers.project_visualizer.QMessageBox.critical",
        lambda parent, title, message: messages.append((title, message)),
    )

    window = ProjectVisualizer()
    refreshes = []
    monkeypatch.setattr(
        window, "_start_project_columns_load",
        lambda *, force=False: refreshes.append(force),
    )
    try:
        QTest.mouseClick(window.index_all_btn, Qt.LeftButton)
        launches[-1][2].returncode = 0
        window._poll_index_all_cli()
        launches[-1][2].returncode = 0
        window._poll_index_all_cli()
        launches[-1][2].returncode = 1
        window._poll_index_all_cli()

        assert launches[-1][:2] == ("illustration", None)
        assert window._tools_loading_bar._active

        launches[-1][2].returncode = 0
        window._poll_index_all_cli()
        launches[-1][2].returncode = 0
        window._poll_index_all_cli()

        assert window.index_all_btn.text() == "Index All"
        assert window.index_all_btn.isEnabled()
        assert window.thumbnail_palettes_btn.isEnabled()
        assert window.rebuild_vocabulary_btn.isEnabled()
        assert window.index_illustrations_btn.isEnabled()
        assert window.project_browse_btn.isEnabled()
        assert not window._tools_loading_bar._active
        assert not window._index_all_poll_timer.isActive()
        assert refreshes == []
        assert messages == [(
            "Indexing failed",
            "Vocabulary failed:\n\nVocabulary failed in CLI",
        )]
    finally:
        window.close()


def test_project_visualizer_first_show_uses_saved_geometry_while_loading(tmp_path,
    app, fake_prefs, monkeypatch,
):
    from PyQt5.QtCore import QRect
    from PyQt5.QtWidgets import QApplication

    class _DesktopScreen:
        @staticmethod
        def availableGeometry():
            return QRect(0, 0, 1920, 1080)

    fake_prefs["path"] = str(tmp_path)
    fake_prefs["window_project"] = [40, 50, 1000, 650, 0, 0]
    monkeypatch.setattr(
        QApplication, "primaryScreen", staticmethod(lambda: _DesktopScreen()),
    )
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        assert not window.isVisible()

        window.show()

        geometry = window.geometry()
        assert (
            geometry.x(), geometry.y(), geometry.width(), geometry.height(),
        ) == (40, 50, 1000, 650)
        assert window._shown_as_project is True
        assert all(
            widget.column.state == "loading"
            for widget in window._project_column_widgets.values()
        )
    finally:
        window.close()


def test_project_visualizer_datavis_body_is_borderless_at_multiple_widths(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        first_widget = window._project_column_widgets[EXPECTED_COLUMN_IDS[0]]
        assert "border:" not in first_widget.styleSheet()
        assert "border: 1px" in first_widget._header_label.styleSheet()
        assert "border-left: 1px" in first_widget._count_label.styleSheet()
        assert "border-right: 1px" in first_widget._count_label.styleSheet()
        assert "border-bottom: 1px" in first_widget._count_label.styleSheet()
        assert "border" not in first_widget._datavis_widget.styleSheet()

        expected_color = QColor(theme.CANVAS_BG)
        for window_width in (900, 1500):
            window.resize(window_width, 700)
            app.processEvents()

            browser = window._browser
            datavis = first_widget._datavis_widget
            body_y = datavis.mapTo(browser, QPoint(0, datavis.height() // 2)).y()
            image = browser.grab().toImage()

            assert image.width() == browser.width()
            assert all(image.pixelColor(x, body_y) == expected_color for x in range(image.width()))
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_visualizer_header_count_rows_are_equal_and_datavis_follows(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        widget = window._project_column_widgets["movies"]
        for window_height in (560, 800):
            window.resize(1000, window_height)
            app.processEvents()

            header = widget._header_label.geometry()
            loading_gap = widget._loading_gap.geometry()
            count = widget._count_label.geometry()
            datavis = widget._datavis_widget.geometry()

            assert header.height() == count.height() == 28
            assert loading_gap.height() == theme.INSPECTOR_GAP
            assert loading_gap.top() == header.bottom() + 1
            assert count.top() == loading_gap.bottom() + 1
            assert datavis.top() == count.bottom() + 1
            assert datavis.bottom() == widget.rect().bottom()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_media_datavis_uses_canonical_horizontal_content_gutters(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )

    from visualizers.project_visualizer import (
        _PROJECT_COLUMN_SPACING,
        _project_datavis_horizontal_insets,
        ProjectVisualizer,
    )

    window = ProjectVisualizer()
    try:
        window.show()
        movies = window._project_column_widgets["movies"]
        gameplay = window._project_column_widgets["gameplay"]
        shots = window._project_column_widgets["shots"]
        movies.set_column(ProjectColumn(
            id="movies", title="Movies", count=3,
            datavis=_media_items_datavis(3), state="ready",
        ))
        gameplay.set_column(ProjectColumn(
            id="gameplay", title="Gameplay", count=2,
            datavis=_media_items_datavis(2, "gameplay"), state="ready",
        ))

        left_inset, right_inset = _project_datavis_horizontal_insets()
        assert right_inset + _PROJECT_COLUMN_SPACING + left_inset == theme.INSPECTOR_GAP

        browser = window._browser
        for window_width in (900, 1200, 1500):
            window.resize(window_width, 700)
            app.processEvents()

            movie_cell, next_movie_cell = movies._datavis_widget._media_item_cells[:2]
            gameplay_cell = gameplay._datavis_widget._media_item_cells[0]
            movie_content = movies._datavis_widget._content_widget
            gameplay_content = gameplay._datavis_widget._content_widget
            shots_content = shots._datavis_widget._content_widget

            assert movie_cell.geometry().left() == 0
            assert movie_cell.width() == movie_content.width()
            assert gameplay_cell.geometry().left() == 0
            assert gameplay_cell.width() == gameplay_content.width()
            assert next_movie_cell.y() == movie_cell.geometry().bottom() + 1

            movie_count_bottom = movies._count_label.mapTo(
                browser, movies._count_label.rect().bottomLeft()
            ).y()
            movie_cell_top = movie_cell.mapTo(browser, QPoint(0, 0)).y()
            assert movie_cell_top - movie_count_bottom - 1 == theme.INSPECTOR_GAP

            movie_datavis_left = movies._datavis_widget.mapTo(browser, QPoint(0, 0)).x()
            movie_datavis_right = movie_datavis_left + movies._datavis_widget.width() - 1
            movie_cell_left = movie_cell.mapTo(browser, QPoint(0, 0)).x()
            movie_cell_right = movie_cell_left + movie_cell.width() - 1
            gameplay_cell_left = gameplay_cell.mapTo(browser, QPoint(0, 0)).x()
            gameplay_cell_right = gameplay_cell_left + gameplay_cell.width() - 1
            shots_content_left = shots_content.mapTo(browser, QPoint(0, 0)).x()

            assert movie_cell_left - movie_datavis_left == left_inset
            assert movie_datavis_right - movie_cell_right == right_inset
            assert gameplay_cell_left - movie_cell_right - 1 == theme.INSPECTOR_GAP
            assert shots_content_left - gameplay_cell_right - 1 == theme.INSPECTOR_GAP

            image = browser.grab().toImage()
            sample_y = movie_cell.mapTo(
                browser, QPoint(0, movie_cell.height() // 2)
            ).y()
            gap_pixels = range(movie_cell_right + 1, gameplay_cell_left)
            assert all(
                image.pixelColor(x, sample_y) == QColor(theme.CANVAS_BG)
                for x in gap_pixels
            )
            assert all(
                image.pixelColor(x, sample_y) != QColor(theme.UI_BORDER)
                for x in gap_pixels
            )
            outer_pixels = list(range(movie_datavis_left, movie_cell_left)) + list(
                range(movie_cell_right + 1, movie_datavis_right + 1)
            )
            assert outer_pixels
            assert all(
                image.pixelColor(x, sample_y) == QColor(theme.CANVAS_BG)
                for x in outer_pixels
            )
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_rounding_fills_exact_available_height():
    from visualizers.project_visualizer import _proportional_heights

    heights = _proportional_heights([1, 1, 1], 10)

    assert heights == [3, 3, 4]
    assert sum(heights) == 10


def test_vocabulary_datavis_minima_redistribute_remaining_height():
    from visualizers.project_visualizer import _proportional_heights

    heights = _proportional_heights([8, 1, 1], 100, minimum_height=20)

    assert heights == [60, 20, 20]
    assert sum(heights) == 100


def test_movies_media_items_render_314_equal_gapless_cells_with_exact_pixel_fill(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, theme.INSPECTOR_GAP + 314 * 2)
        datavis.set_datavis(_media_items_datavis(314))
        datavis.show()
        app.processEvents()

        cells = datavis._media_item_cells
        assert len(cells) == 314
        assert all(cell.isVisible() for cell in cells)
        assert all(cell.height() == 2 for cell in cells)
        assert cells[0].y() == theme.INSPECTOR_GAP
        assert all(
            cells[index].y() == cells[index - 1].y() + cells[index - 1].height()
            for index in range(1, len(cells))
        )
        assert cells[-1].y() + cells[-1].height() == datavis.height()
        assert all(not cell._title_label.isVisible() for cell in cells)

        image = datavis.grab().toImage()
        for y in range(theme.INSPECTOR_GAP):
            assert image.pixelColor(datavis.width() // 2, y) == QColor(theme.CANVAS_BG)
        colors = (QColor(theme.CELL_BG), QColor(theme.PANEL_BG))
        for index, cell in enumerate(cells):
            for y in range(cell.y(), cell.y() + cell.height()):
                assert image.pixelColor(datavis.width() // 2, y) == colors[index % 2]
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_gameplay_media_items_render_two_equal_contiguous_alternating_cells(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, theme.INSPECTOR_GAP + 200)
        datavis.set_datavis(_media_items_datavis(2, "gameplay"))
        datavis.show()
        app.processEvents()

        first, second = datavis._media_item_cells
        content = datavis._content_widget
        assert first.geometry().getRect() == (
            0, theme.INSPECTOR_GAP, content.width(), 100,
        )
        assert second.geometry().getRect() == (
            0, theme.INSPECTOR_GAP + 100, content.width(), 100,
        )
        assert second.y() == first.y() + first.height()
        assert second.y() + second.height() == datavis.height()

        image = datavis.grab().toImage()
        x = datavis.width() // 2
        assert image.pixelColor(x, theme.INSPECTOR_GAP - 1) == QColor(theme.CANVAS_BG)
        assert image.pixelColor(x, first.y()) == QColor(theme.CELL_BG)
        assert image.pixelColor(x, first.y() + first.height() - 1) == QColor(theme.CELL_BG)
        assert image.pixelColor(x, second.y()) == QColor(theme.PANEL_BG)
        assert image.pixelColor(x, datavis.height() - 1) == QColor(theme.PANEL_BG)
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_media_items_ignore_obsolete_thumbnail_foreground(app, media_type):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        payload = _media_items_datavis(2, media_type)
        payload["items"][0]["thumbnail_foreground_rgb"] = [12, 34, 56]
        payload["items"][1]["thumbnail_foreground_rgb"] = None
        datavis.resize(140, theme.INSPECTOR_GAP + 200)
        datavis.set_datavis(payload)
        datavis.show()
        app.processEvents()

        first, second = datavis._media_item_cells
        image = datavis.grab().toImage()
        x = datavis.width() // 2
        assert image.pixelColor(x, first.y()) == QColor(theme.CELL_BG)
        assert image.pixelColor(x, second.y()) == QColor(theme.PANEL_BG)

        replacement = _media_items_datavis(1, media_type)
        replacement["items"][0]["thumbnail_foreground_rgb"] = None
        datavis.set_datavis(replacement)
        app.processEvents()

        assert datavis.grab().toImage().pixelColor(
            x, datavis._media_item_cells[0].y()
        ) == QColor(theme.CELL_BG)
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_project_neutral_rendering_leaves_existing_palettes_untouched(tmp_path, app, media_type):
    from data.palette import save_thumbnail_palette
    from visualizers.project_visualizer import _ProjectDatavisWidget

    metadata = [
        {"filename": "first.mp4", "media_id": "game_first"},
        {"filename": "second.mp4", "media_id": "game_second"},
    ]
    cache = save_thumbnail_palette(str(tmp_path), "game_first", media_type, {
        "source": "thumbnail", "method": "semantic-figure",
        "thumbnail": {"foreground": {"rgb": [2, 3, 4]}},
    })
    original = cache.read_bytes()
    datavis = _ProjectDatavisWidget()
    datavis.resize(140, theme.INSPECTOR_GAP + 200)
    datavis.show()
    try:
        def display():
            datavis.set_datavis(corpus_stats_mod._media_items_datavis(metadata, media_type))
            app.processEvents()
            image = datavis.grab().toImage()
            return [image.pixelColor(datavis.width() // 2, cell.y()) for cell in datavis._media_item_cells]

        assert display() == [QColor(theme.CELL_BG), QColor(theme.PANEL_BG)]
        assert cache.read_bytes() == original
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_media_items_one_item_fills_every_pixel_after_canonical_top_gap(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, 103)
        datavis.set_datavis(_media_items_datavis(1))
        datavis.show()
        app.processEvents()

        cell = datavis._media_item_cells[0]
        assert cell.geometry().getRect() == (
            0, theme.INSPECTOR_GAP, datavis._content_widget.width(), 100,
        )
        assert cell.y() + cell.height() == datavis.height()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_media_items_zero_hides_cells_and_leaves_canvas_empty(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, 103)
        datavis.set_datavis(_media_items_datavis(2))
        datavis.set_datavis(_media_items_datavis(0))
        datavis.show()
        app.processEvents()

        assert datavis._media_items == []
        assert not any(cell.isVisible() for cell in datavis._media_item_cells)
        image = datavis.grab().toImage()
        for y in range(datavis.height()):
            assert image.pixelColor(datavis.width() // 2, y) == QColor(theme.CANVAS_BG)
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_media_items_responsive_resize_redistributes_only_rounding_pixels(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.set_datavis(_media_items_datavis(3))
        datavis.show()
        for height, expected_heights in (
            (theme.INSPECTOR_GAP + 300, [100, 100, 100]),
            (theme.INSPECTOR_GAP + 301, [101, 100, 100]),
            (theme.INSPECTOR_GAP + 302, [101, 101, 100]),
        ):
            datavis.resize(140, height)
            app.processEvents()

            cells = datavis._media_item_cells
            assert [cell.height() for cell in cells] == expected_heights
            assert cells[0].y() == theme.INSPECTOR_GAP
            assert all(
                cells[index].y() == cells[index - 1].y() + cells[index - 1].height()
                for index in range(1, len(cells))
            )
            assert cells[-1].y() + cells[-1].height() == datavis.height()
            assert max(expected_heights) - min(expected_heights) <= 1
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(("media_type", "title"), [
    ("movie", "Dodge City"),
    ("gameplay", "Red Dead Redemption 2"),
])
def test_media_item_cell_shows_inline_title_when_it_fits(
    app, media_type, title,
):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    item = {
        "index": 0,
        "title": title,
        "filename": f"{media_type}-item.mp4",
        "media_type": media_type,
        "media_id": f"{media_type}_stable_id",
    }
    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(260, 103)
        datavis.set_datavis({"kind": "media_items", "count": 1, "items": [item]})
        datavis.show()
        app.processEvents()

        cell = datavis._media_item_cells[0]
        assert cell.item is item
        assert cell._title_label.isVisible()
        assert cell._title_label.text() == title
        assert cell._title_label.font().pointSize() == theme.font_ui().pointSize()
        assert cell._title_label.alignment() == (Qt.AlignLeft | Qt.AlignVCenter)
        assert not datavis._media_title_popup.isVisible()

        QApplication.sendEvent(cell, QEvent(QEvent.Enter))
        app.processEvents()
        assert f"color: {theme.ACCENT_TEXT};" in cell._title_label.styleSheet()
        assert not datavis._media_title_popup.isVisible()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_media_item_cell_word_wraps_title_when_its_height_fits(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    title = "This longer media title wraps inside the available cell height"
    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, theme.INSPECTOR_GAP + 200)
        datavis.set_datavis({
            "kind": "media_items",
            "count": 1,
            "items": [{
                "index": 0, "title": title, "filename": "wrapped.mp4",
                "media_type": "movie", "media_id": "tmdb_1",
            }],
        })
        datavis.show()
        app.processEvents()

        cell = datavis._media_item_cells[0]
        assert QFontMetrics(cell._title_label.font()).horizontalAdvance(title) > cell.width()
        assert cell._title_label.wordWrap()
        assert cell._title_label.isVisible()
        assert cell._title_label.heightForWidth(cell.width()) <= cell.height()

        QApplication.sendEvent(cell, QEvent(QEvent.Enter))
        assert not datavis._media_title_popup.isVisible()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_compact_media_item_title_popup_matches_cell_width_and_position(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    first_title = "This title is too long for the compact media cell"
    second_title = "Another title that must open above its compact media cell"
    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, theme.INSPECTOR_GAP + 40)
        datavis.set_datavis({
            "kind": "media_items",
            "count": 2,
            "items": [
                {
                    "index": 0, "title": first_title, "filename": "first.mp4",
                    "media_type": "movie", "media_id": "tmdb_1",
                },
                {
                    "index": 1, "title": second_title, "filename": "second.mp4",
                    "media_type": "movie", "media_id": "tmdb_2",
                },
            ],
        })
        datavis.show()
        app.processEvents()

        first, second = datavis._media_item_cells
        popup = datavis._media_title_popup
        assert not first._title_label.isVisible()
        assert not second._title_label.isVisible()

        QApplication.sendEvent(first, QEvent(QEvent.Enter))
        app.processEvents()
        assert popup.isVisible()
        assert popup.width() == first.width()
        assert popup._title_label.text() == first_title
        assert f"background: {theme.ACCENT}" in popup.styleSheet()
        assert f"color: {theme.ACCENT_TEXT};" in popup._title_label.styleSheet()
        assert popup.pos() == first.mapToGlobal(
            QPoint(0, first.height() + theme.INSPECTOR_GAP)
        )

        QApplication.sendEvent(first, QEvent(QEvent.Leave))
        assert not popup.isVisible()

        QApplication.sendEvent(second, QEvent(QEvent.Enter))
        app.processEvents()
        second_origin = second.mapToGlobal(QPoint(0, 0))
        assert popup.isVisible()
        assert popup.width() == second.width()
        assert popup.x() == second_origin.x()
        assert popup.y() + popup.height() == second_origin.y() - theme.INSPECTOR_GAP

        datavis.close()
        assert not popup.isVisible()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_compact_media_popup_hides_when_datavis_is_left(
    app,
):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, theme.INSPECTOR_GAP + 20)
        datavis.set_datavis({
            "kind": "media_items",
            "count": 1,
            "items": [
                {
                    "index": 0, "title": "A compact title that cannot fit here", "filename": "first.mp4",
                    "media_type": "movie", "media_id": "tmdb_1",
                },
            ],
        })
        datavis.show()
        app.processEvents()

        cell = datavis._media_item_cells[0]
        QApplication.sendEvent(cell, QEvent(QEvent.Enter))
        assert datavis._media_title_popup.isVisible()
        QApplication.sendEvent(datavis, QEvent(QEvent.Leave))
        assert not datavis._media_title_popup.isVisible()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(("media_type", "filename"), [
    ("movie", "dodge-city.mp4"),
    ("gameplay", "rdr2-session.mp4"),
])
def test_media_item_clicks_use_canonical_shotlist_navigation(tmp_path,
    app, fake_prefs, monkeypatch, media_type, filename,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)
    opened = []
    monkeypatch.setattr(
        "visualizers.shot_visualizer.open_at_shot",
        lambda project_path, item_filename, *, media_type: opened.append(
            (project_path, item_filename, media_type)
        ),
    )

    from visualizers.project_visualizer import ProjectVisualizer

    item = {
        "index": 0,
        "title": "Selected Item",
        "filename": filename,
        "media_type": media_type,
        "media_id": f"{media_type}_stable_id",
    }
    window = ProjectVisualizer()
    try:
        window.resize(1600, 700)
        window.show()
        widget = window._project_column_widgets[
            "movies" if media_type == "movie" else "gameplay"
        ]
        widget.set_column(ProjectColumn(
            id=widget.column.id,
            title=widget.column.title,
            count=1,
            datavis={"kind": "media_items", "count": 1, "items": [item]},
            state="ready",
        ))
        app.processEvents()
        cell = widget._datavis_widget._media_item_cells[0]

        QTest.mouseMove(cell)
        app.processEvents()
        assert f"background: {theme.ACCENT}" in cell.styleSheet()
        QTest.mouseDClick(cell, Qt.LeftButton)
        assert opened == [(str(tmp_path), filename, media_type)]

        QApplication.sendEvent(cell, QEvent(QEvent.Leave))
        assert f"background: {theme.CELL_BG}" in cell.styleSheet()

        QTest.mouseClick(cell, Qt.LeftButton)
        assert opened == [
            (str(tmp_path), filename, media_type),
            (str(tmp_path), filename, media_type),
        ]
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_media_item_click_opens_only_the_activated_cell(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)
    opened = []
    monkeypatch.setattr(
        "visualizers.shot_visualizer.open_at_shot",
        lambda project_path, filename, *, media_type: opened.append(filename),
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.resize(1000, 700)
        window.show()
        widget = window._project_column_widgets["movies"]
        widget.set_column(ProjectColumn(
            id="movies", title="Movies", count=2,
            datavis={
                "kind": "media_items", "count": 2,
                "items": [
                    {
                        "index": 0, "title": "First", "filename": "first.mp4",
                        "media_type": "movie", "media_id": "tmdb_1",
                    },
                    {
                        "index": 1, "title": "Second", "filename": "second.mp4",
                        "media_type": "movie", "media_id": "tmdb_2",
                    },
                ],
            },
            state="ready",
        ))
        app.processEvents()

        first, second = widget._datavis_widget._media_item_cells
        QTest.mouseClick(second, Qt.LeftButton)

        assert first.item["filename"] == "first.mp4"
        assert second.item["filename"] == "second.mp4"
        assert opened == ["second.mp4"]
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(
    ("column_id", "expected_subcommand", "expected_kwargs"),
    [
        ("movies", "catalog", {"media_type": "movie"}),
        ("gameplay", "catalog", {"media_type": "gameplay"}),
        ("shots", "shotlist", {}),
        ("vocabulary", "mosaic", {}),
        ("silhouettes", "illustration", {"source_tab": "silhouettes"}),
        ("engravings", "illustration", {"source_tab": "engravings"}),
    ],
)
def test_project_column_header_click_and_double_click_open_expected_visualizer(tmp_path,
    app, fake_prefs, monkeypatch, column_id, expected_subcommand, expected_kwargs,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    launched = []
    window = ProjectVisualizer()
    try:
        monkeypatch.setattr(
            window,
            "_launch",
            lambda subcommand, **kwargs: launched.append((subcommand, kwargs)),
        )
        window.resize(1000, 700)
        window.show()
        app.processEvents()

        header = window._project_column_widgets[column_id]._header_label
        QTest.mouseClick(header, Qt.LeftButton)
        QTest.mouseDClick(header, Qt.LeftButton)

        assert launched
        assert all(call == (expected_subcommand, expected_kwargs) for call in launched)
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_column_headers_use_token_driven_hover_style(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    widget = _ProjectColumnWidget(ProjectColumn(
        id="movies", title="Movies", count=1,
        datavis={"kind": "empty"}, state="ready",
    ))
    try:
        widget.show()
        app.processEvents()
        header = widget._header_label
        assert header.cursor().shape() == Qt.PointingHandCursor
        assert f"background: {theme.ACCENT};" in header.styleSheet()
        assert f"color: {theme.ACCENT_TEXT};" in header.styleSheet()
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_launch_selects_requested_tab_in_existing_metadata_window(tmp_path,
    app, fake_prefs, monkeypatch,
):
    from unittest.mock import MagicMock

    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)
    monkeypatch.setattr("visualizers._window_helpers.raise_existing_window", lambda _subcommand: True)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    existing_metadata = MagicMock()
    window._windows["catalog"] = existing_metadata
    try:
        window._launch("catalog", media_type="gameplay")
        existing_metadata.select_media_type.assert_called_once_with("gameplay")
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_catalog_visualizer_selects_requested_initial_media_tab(app, fake_prefs, tmp_path):
    from visualizers.catalog_visualizer import CatalogVisualizer

    fake_prefs["path"] = str(tmp_path)
    window = CatalogVisualizer(str(tmp_path), media_type="gameplay")
    try:
        assert window.windowTitle() == "Catalog"
        assert window._inspector.currentIndex() == 1
        assert window._browser_stack.currentIndex() == 1

        window.select_media_type("movie")
        assert window._inspector.currentIndex() == 0
        assert window._browser_stack.currentIndex() == 0
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("delivered", [True, False])
def test_f3_uses_canonical_shotlist_ipc_and_launches_only_when_needed(
    app, fake_prefs, tmp_path, monkeypatch, delivered,
):
    from unittest.mock import Mock
    from PyQt5.QtGui import QKeyEvent
    from tool.shortcuts import KeyboardManager
    from visualizers.project_visualizer import ProjectVisualizer

    fake_prefs["path"] = str(tmp_path)
    registry = tmp_path / "resources.sqlite3"
    monkeypatch.setattr("tool.project_access.canonical_registry", lambda project: registry)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)
    window = ProjectVisualizer()
    send = Mock(return_value=delivered)
    spawn = Mock()
    monkeypatch.setattr("visualizers.shot_visualizer.ipc_send_raise", send)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(QApplication, "topLevelWidgets", staticmethod(lambda: [window]))
    try:
        event = QKeyEvent(QEvent.KeyPress, Qt.Key_F3, Qt.NoModifier)
        assert KeyboardManager().eventFilter(window, event)
        send.assert_called_once_with(
            str(tmp_path), registry=registry,
        )
        if delivered:
            spawn.assert_not_called()
        else:
            command = spawn.call_args.args[0]
            assert "--all" in command
            assert "--filenames" not in command
            assert command[command.index("--project") + 1] == str(tmp_path)
            assert command[command.index("--resource-registry") + 1] == str(registry)
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_metadata_deferred_thumbnail_update_is_cancelled_on_destruction(app, fake_prefs, tmp_path, monkeypatch):
    from visualizers.catalog_visualizer import CatalogVisualizer

    fake_prefs["path"] = str(tmp_path)
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda error_type, error, traceback: errors.append(error))
    window = CatalogVisualizer(str(tmp_path))
    app.processEvents()
    window._fit_splitter_width()
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert errors == []


def test_project_launch_selects_requested_scope_and_type_in_existing_mosaic(tmp_path,
    app, fake_prefs, monkeypatch,
):
    from unittest.mock import MagicMock

    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)
    monkeypatch.setattr("visualizers._window_helpers.raise_existing_window", lambda _subcommand: True)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    existing_mosaic = MagicMock()
    window._windows["mosaic"] = existing_mosaic
    try:
        window._launch("mosaic", media_type="--all", shot_type="graphics")
        existing_mosaic.navigate_to.assert_called_once_with(
            media_type="--all", field=None, shot_type="graphics",
        )
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_launch_selects_exact_field_in_existing_mosaic(tmp_path,
    app, fake_prefs, monkeypatch,
):
    from unittest.mock import MagicMock

    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)
    monkeypatch.setattr("visualizers._window_helpers.raise_existing_window", lambda _subcommand: True)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    existing_mosaic = MagicMock()
    window._windows["mosaic"] = existing_mosaic
    try:
        window._launch("mosaic", field="project-only")

        existing_mosaic.navigate_to.assert_called_once_with(
            media_type="movie", field="project-only", shot_type=None,
        )
        existing_mosaic.reset_mock()
        window._launch("mosaic")
        existing_mosaic.navigate_to.assert_not_called()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_constructs_new_mosaic_with_requested_initial_field(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    from visualizers.project_visualizer import ProjectVisualizer
    import visualizers.mosaic_visualizer as mosaic_mod

    mosaic = MagicMock()
    monkeypatch.setattr(mosaic_mod, "MosaicVisualizer", mosaic)
    owner = SimpleNamespace()

    result = ProjectVisualizer._create_in_process_window(
        owner,
        "mosaic",
        str(tmp_path),
        field="wearing",
    )

    assert result is mosaic.return_value
    mosaic.assert_called_once_with(
        str(tmp_path),
        media_type="movie",
        shot_type=None,
        initial_field="wearing",
    )


def test_project_vocabulary_cell_click_and_double_click_open_mosaic_at_field(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    launched = []
    window = ProjectVisualizer()
    try:
        monkeypatch.setattr(
            window,
            "_launch",
            lambda subcommand, **kwargs: launched.append((subcommand, kwargs)),
        )
        window.resize(1600, 700)
        window.show()
        column = window._project_column_widgets["vocabulary"]
        column.set_column(ProjectColumn(
            id="vocabulary", title="Vocabulary", count=5,
            datavis={"kind": "vocabulary_fields", "fields": [
                {"field": "objects", "count": 4},
                {"field": "wearing", "count": 1},
            ]},
            state="ready",
        ))
        app.processEvents()

        cell = column._datavis_widget._field_cells[1]
        assert cell.cursor().shape() == Qt.PointingHandCursor
        QTest.mouseMove(cell, QPoint(5, 5))
        app.processEvents()
        image = column._datavis_widget.grab().toImage()
        point = cell.mapTo(column._datavis_widget, QPoint(5, 5))
        assert image.pixelColor(point) == QColor(theme.ACCENT)
        QTest.mouseClick(cell, Qt.LeftButton)
        QTest.mouseDClick(cell, Qt.LeftButton)

        assert launched
        assert all(call == ("mosaic", {"field": "wearing"}) for call in launched)
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_vocabulary_cell_hover_uses_theme_accent(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(160, 150)
        datavis.set_datavis({
            "kind": "vocabulary_fields",
            "fields": [{"field": "objects", "count": 1}],
        })
        datavis.show()
        app.processEvents()

        cell = datavis._field_cells[0]
        assert cell.cursor().shape() == Qt.PointingHandCursor
        QTest.mouseMove(cell, QPoint(5, 5))
        app.processEvents()
        image = datavis.grab().toImage()
        point = cell.mapTo(datavis, QPoint(5, 5))
        assert image.pixelColor(point) == QColor(theme.ACCENT)
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("shot_type", ["diegetic", "<untyped>"])
def test_project_shot_type_cell_click_and_double_click_open_mosaic_at_type(tmp_path,
    app, fake_prefs, monkeypatch, shot_type,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    launched = []
    window = ProjectVisualizer()
    try:
        monkeypatch.setattr(
            window,
            "_launch",
            lambda subcommand, **kwargs: launched.append((subcommand, kwargs)),
        )
        window.resize(1600, 700)
        window.show()
        column = window._project_column_widgets["shots"]
        column.set_column(ProjectColumn(
            id="shots", title="Shots", count=2,
            datavis={"kind": "shot_types", "fields": [
                {"name": "diegetic", "count": 1, "synthetic": False},
                {"name": "<untyped>", "count": 1, "synthetic": True},
            ]},
            state="ready",
        ))
        app.processEvents()

        index = 0 if shot_type == "diegetic" else 1
        cell = column._datavis_widget._field_cells[index]
        assert cell.cursor().shape() == Qt.PointingHandCursor
        QTest.mouseMove(cell, QPoint(5, 5))
        app.processEvents()
        image = column._datavis_widget.grab().toImage()
        point = cell.mapTo(column._datavis_widget, QPoint(5, 5))
        assert image.pixelColor(point) == QColor(theme.ACCENT)
        QTest.mouseClick(cell, Qt.LeftButton)
        QTest.mouseDClick(cell, Qt.LeftButton)

        expected = ("mosaic", {"media_type": "--all", "shot_type": shot_type})
        assert launched
        assert all(call == expected for call in launched)
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(
    ("column_id", "datavis_kind", "source_tab"),
    [
        ("silhouettes", "silhouette_fields", "silhouettes"),
        ("engravings", "engraving_fields", "engravings"),
    ],
)
def test_project_illustration_field_cell_click_and_double_click_open_filtered_source(tmp_path,
    app, fake_prefs, monkeypatch, column_id, datavis_kind, source_tab,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from services.illustration_index import ALL_MEDIA
    from visualizers.project_visualizer import ProjectVisualizer

    launched = []
    window = ProjectVisualizer()
    try:
        monkeypatch.setattr(
            window,
            "_launch",
            lambda subcommand, **kwargs: launched.append((subcommand, kwargs)),
        )
        window.resize(1600, 700)
        window.show()
        column = window._project_column_widgets[column_id]
        column.set_column(ProjectColumn(
            id=column_id, title=column.column.title, count=5,
            datavis={"kind": datavis_kind, "fields": [
                {"field": "objects", "count": 4},
                {"field": "wearing", "count": 1},
            ]},
            state="ready",
        ))
        app.processEvents()

        cell = column._datavis_widget._field_cells[1]
        QTest.mouseClick(cell, Qt.LeftButton)
        QTest.mouseDClick(cell, Qt.LeftButton)

        expected = (
            "illustration",
            {"media_type": ALL_MEDIA, "source_tab": source_tab, "field": "wearing"},
        )
        assert launched
        assert all(call == expected for call in launched)
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(("counts", "height", "expected_heights", "expected_y"), [
    ([3, 1], 199, [144, 49], [3, 150]),
    ([8, 1, 1], 109, [52, 24, 24], [3, 58, 85]),
])
def test_vocabulary_datavis_normal_geometry_is_unchanged(
    app, counts, height, expected_heights, expected_y,
):
    from visualizers.project_visualizer import _VocabularyDatavisWidget

    datavis = _VocabularyDatavisWidget()
    try:
        datavis.resize(140, height)
        datavis.set_datavis({
            "kind": "vocabulary_fields",
            "fields": [
                {"field": f"field-{index}", "count": count}
                for index, count in enumerate(counts)
            ],
        })
        app.processEvents()

        cells = datavis._field_cells
        assert [cell.height() for cell in cells] == expected_heights
        assert [cell.y() for cell in cells] == expected_y
        assert cells[-1].y() + cells[-1].height() == height
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(("width", "height"), [(140, 199), (60, 98), (140, 7)])
def test_shot_types_match_vocabulary_pixels_and_geometry(app, width, height):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    rows = [("diegetic", 3200), ("title", 20), ("future-mode", 1)]
    vocabulary = _ProjectDatavisWidget()
    shot_types = _ProjectDatavisWidget()
    try:
        for datavis in (vocabulary, shot_types):
            datavis.resize(width, height)
            datavis.show()
        vocabulary.set_datavis({
            "kind": "vocabulary_fields",
            "fields": [{"field": name, "count": count} for name, count in rows],
        })
        shot_types.set_datavis({
            "kind": "shot_types",
            "fields": [
                {"name": name, "count": count, "synthetic": False}
                for name, count in rows
            ],
        })
        app.processEvents()

        vocabulary_cells = vocabulary._field_cells
        shot_type_cells = shot_types._field_cells
        assert [cell.geometry() for cell in shot_type_cells] == [
            cell.geometry() for cell in vocabulary_cells
        ]
        assert [cell.field_label.text() for cell in shot_type_cells] == [
            cell.field_label.text() for cell in vocabulary_cells
        ]
        assert [cell.count_label.text() for cell in shot_type_cells] == [
            cell.count_label.text() for cell in vocabulary_cells
        ]
        assert [cell.styleSheet() for cell in shot_type_cells] == [
            cell.styleSheet() for cell in vocabulary_cells
        ]
        assert shot_types.grab().toImage() == vocabulary.grab().toImage()
    finally:
        for datavis in (vocabulary, shot_types):
            datavis.close()
            datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("kind", ["silhouette_fields", "engraving_fields"])
@pytest.mark.parametrize(("width", "height"), [(140, 199), (60, 98), (140, 7)])
def test_indexed_field_kinds_match_vocabulary_pixels_and_geometry(
    app, kind, width, height,
):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    rows = [("animals", 3200), ("objects", 20), ("wearing", 1)]
    vocabulary = _ProjectDatavisWidget()
    indexed = _ProjectDatavisWidget()
    try:
        for datavis in (vocabulary, indexed):
            datavis.resize(width, height)
            datavis.show()
        vocabulary.set_datavis({
            "kind": "vocabulary_fields",
            "fields": [{"field": name, "count": count} for name, count in rows],
        })
        indexed.set_datavis({
            "kind": kind,
            "fields": [{"field": name, "count": count} for name, count in rows],
        })
        app.processEvents()

        vocabulary_cells = vocabulary._field_cells
        indexed_cells = indexed._field_cells
        assert [cell.geometry() for cell in indexed_cells] == [
            cell.geometry() for cell in vocabulary_cells
        ]
        assert [cell.field_label.text() for cell in indexed_cells] == [
            cell.field_label.text() for cell in vocabulary_cells
        ]
        assert [cell.count_label.text() for cell in indexed_cells] == [
            cell.count_label.text() for cell in vocabulary_cells
        ]
        assert [cell.styleSheet() for cell in indexed_cells] == [
            cell.styleSheet() for cell in vocabulary_cells
        ]
        assert indexed.findChildren(QScrollArea) == []
        assert indexed.grab().toImage() == vocabulary.grab().toImage()
    finally:
        for datavis in (vocabulary, indexed):
            datavis.close()
            datavis.deleteLater()
        app.processEvents()


def test_shot_types_resize_proportionally_with_canonical_gaps_and_compact_counts(app):
    from visualizers.project_visualizer import _COLUMN_ROW_H, _ProjectColumnWidget

    widget = _ProjectColumnWidget(ProjectColumn(
        id="shots", title="Shots", count=1_003_201,
        datavis={
            "kind": "shot_types",
            "fields": [
                {"name": "diegetic", "count": 1_000_000, "synthetic": False},
                {"name": "<untyped>", "count": 3200, "synthetic": True},
                {"name": "future-mode", "count": 1, "synthetic": False},
            ],
        },
        state="ready",
    ))
    try:
        widget.show()
        previous_heights = None
        for widget_height in (258, 458):
            widget.resize(140, widget_height)
            app.processEvents()

            datavis = widget._datavis_widget
            cells = datavis._field_cells
            heights = [cell.height() for cell in cells]
            assert datavis.height() == widget_height - 2 * _COLUMN_ROW_H - theme.INSPECTOR_GAP
            assert sum(heights) + len(cells) * theme.INSPECTOR_GAP == datavis.height()
            assert cells[0].y() == theme.INSPECTOR_GAP
            assert all(
                cells[index].y()
                == cells[index - 1].geometry().bottom() + 1 + theme.INSPECTOR_GAP
                for index in range(1, len(cells))
            )
            assert cells[-1].geometry().bottom() == datavis.rect().bottom()
            if previous_heights is not None:
                assert heights != previous_heights
            previous_heights = heights

        assert [cell.field_label.text() for cell in cells] == [
            "diegetic", "<untyped>", "future-mode",
        ]
        assert [cell.count_label.text() for cell in cells] == ["1M", "3.2k", "1"]
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_shot_types_narrow_column_keeps_untyped_label_and_count(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(113, 600)
        datavis.set_datavis({
            "kind": "shot_types",
            "fields": [
                {"name": "diegetic", "count": 274464, "synthetic": False},
                {"name": "<untyped>", "count": 7288, "synthetic": True},
                {"name": "graphics", "count": 1764, "synthetic": False},
            ],
        })
        datavis.show()
        app.processEvents()

        untyped = datavis._field_cells[1]
        assert untyped.field_label.text() == "<untyped>"
        assert untyped.count_label.text() == "7.3k"
        assert untyped.count_label.geometry().right() == datavis.rect().right() - 1

        for width in (140, 113, 100, 113):
            datavis.resize(width, 600)
            app.processEvents()
        assert untyped.field_label.text() == "<untyped>"
        assert untyped.count_label.text() == "7.3k"
        assert untyped.count_label.geometry().right() == datavis.rect().right() - 1
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_shot_types_synthetic_untyped_cell_uses_warning_without_geometry_change(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    try:
        datavis.resize(140, 100)
        datavis.set_datavis({
            "kind": "shot_types",
            "fields": [
                {"name": "<untyped>", "count": 1, "synthetic": True},
                {"name": "untyped", "count": 1, "synthetic": False},
            ],
        })
        datavis.show()
        app.processEvents()

        synthetic, literal = datavis._field_cells
        assert synthetic.field_label.text() == "<untyped>"
        assert literal.field_label.text() == "untyped"
        assert f"background: {theme.WARNING_COLOR};" in synthetic.styleSheet()
        assert f"background: {theme.WARNING_COLOR};" in synthetic.field_label.styleSheet()
        assert f"background: {theme.WARNING_COLOR};" in synthetic.count_label.styleSheet()
        assert f"color: {theme.TEXT};" in literal.field_label.styleSheet()
        assert theme.WARNING_COLOR not in literal.styleSheet()
        assert theme.WARNING_COLOR not in literal.field_label.styleSheet()
        assert theme.WARNING_COLOR not in literal.count_label.styleSheet()
        assert synthetic.geometry().size() == literal.geometry().size()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_shot_type_cells_emit_exact_type_including_synthetic_untyped(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    datavis = _ProjectDatavisWidget()
    shot_types = []
    audits = []
    datavis.shotTypeActivated.connect(shot_types.append)
    datavis.syntheticActivated.connect(audits.append)
    try:
        datavis.resize(140, 100)
        datavis.set_datavis({
            "kind": "shot_types",
            "fields": [
                {"name": "<untyped>", "count": 1, "synthetic": True},
                {"name": "untyped", "count": 1, "synthetic": False},
            ],
        })
        datavis.show()
        app.processEvents()

        synthetic, literal = datavis._field_cells
        QTest.mouseDClick(
            datavis, Qt.LeftButton, Qt.NoModifier, literal.geometry().center(),
        )
        assert shot_types == ["untyped"]
        assert audits == []

        QTest.mouseDClick(
            datavis, Qt.LeftButton, Qt.NoModifier, synthetic.geometry().center(),
        )
        assert shot_types == ["untyped", "<untyped>"]
        assert audits == []
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_project_maps_untyped_datavis_kinds_to_cli_sources(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )
    launches = []
    monkeypatch.setattr(
        "visualizers.project_visualizer._start_untyped_audit_cli",
        lambda project_path, source: launches.append((project_path, source)),
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window._open_untyped_audit("shot_types")
        window._open_untyped_audit("silhouette_fields")
        window._open_untyped_audit("vocabulary_fields")

        assert launches == [
            (str(tmp_path), "shot"),
            (str(tmp_path), "silhouettes"),
        ]
    finally:
        window.close()


def test_shot_types_extreme_density_is_contained_and_display_only(app):
    from visualizers.project_visualizer import _ProjectDatavisWidget

    activated = []
    datavis = _ProjectDatavisWidget()
    datavis.mediaItemActivated.connect(activated.append)
    try:
        datavis.resize(140, 7)
        datavis.set_datavis({
            "kind": "shot_types",
            "fields": [
                {"name": f"type-{index}", "count": 1, "synthetic": False}
                for index in range(100)
            ],
        })
        datavis.show()
        app.processEvents()

        cells = datavis._field_cells
        assert len(cells) == 100
        assert all(cell.height() == 0 for cell in cells)
        assert all(
            0 <= cell.y() <= cell.y() + cell.height() <= datavis.height()
            for cell in cells
        )
        assert cells[-1].y() + cells[-1].height() == datavis.height()
        assert datavis.findChildren(QScrollArea) == []
        assert all(cell.testAttribute(Qt.WA_TransparentForMouseEvents) for cell in cells)
        assert all(cell.toolTip() == "" and not hasattr(cell, "activated") for cell in cells)
        QTest.mouseDClick(cells[0], Qt.LeftButton)
        assert activated == []
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(("height", "expected_y"), [
    (4 * theme.INSPECTOR_GAP, [3, 6, 9, 12]),
    (4 * theme.INSPECTOR_GAP - 1, [2, 5, 8, 11]),
])
def test_vocabulary_datavis_gap_capacity_boundary_is_contained(
    app, height, expected_y,
):
    from visualizers.project_visualizer import _VocabularyDatavisWidget

    datavis = _VocabularyDatavisWidget()
    try:
        datavis.resize(140, height)
        datavis.set_datavis({
            "kind": "vocabulary_fields",
            "fields": [
                {"field": f"field-{index}", "count": 1}
                for index in range(4)
            ],
        })
        app.processEvents()

        cells = datavis._field_cells
        assert [cell.y() for cell in cells] == expected_y
        assert all(cell.height() == 0 for cell in cells)
        assert all(
            0 <= cell.y() <= cell.y() + cell.height() <= datavis.height()
            for cell in cells
        )
        assert cells[-1].y() + cells[-1].height() == datavis.height()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_very_large_field_count_compresses_gaps_within_bounds(app):
    from visualizers.project_visualizer import _VocabularyDatavisWidget

    datavis = _VocabularyDatavisWidget()
    try:
        datavis.resize(140, 7)
        datavis.set_datavis({
            "kind": "vocabulary_fields",
            "fields": [
                {"field": f"field-{index}", "count": 1}
                for index in range(100)
            ],
        })
        app.processEvents()

        cells = datavis._field_cells
        gap_heights = [cells[0].y()] + [
            cells[index].y() - (
                cells[index - 1].y() + cells[index - 1].height()
            )
            for index in range(1, len(cells))
        ]
        assert len(cells) == 100
        assert all(cell.height() == 0 for cell in cells)
        assert all(0 <= gap <= theme.INSPECTOR_GAP for gap in gap_heights)
        assert sum(gap_heights) == datavis.height()
        assert all(
            0 <= cell.y() <= cell.y() + cell.height() <= datavis.height()
            for cell in cells
        )
        assert cells[-1].y() + cells[-1].height() == datavis.height()
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_zero_height_has_no_negative_or_overflowing_geometry(app):
    from visualizers.project_visualizer import _VocabularyDatavisWidget

    datavis = _VocabularyDatavisWidget()
    try:
        datavis.resize(140, 0)
        datavis.set_datavis({
            "kind": "vocabulary_fields",
            "fields": [
                {"field": f"field-{index}", "count": 1}
                for index in range(10)
            ],
        })
        app.processEvents()

        assert datavis.height() == 0
        assert all(
            cell.y() == 0 and cell.height() == 0
            for cell in datavis._field_cells
        )
        assert all(
            cell.y() + cell.height() <= datavis.height()
            for cell in datavis._field_cells
        )
    finally:
        datavis.close()
        datavis.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_cells_resize_proportionally_and_render_labels(app):
    from visualizers.project_visualizer import _COLUMN_ROW_H, _ProjectColumnWidget

    column = ProjectColumn(
        id="vocabulary", title="Vocabulary", count=4,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [
                {"field": "objects", "count": 3},
                {"field": "settings", "count": 1},
            ],
        },
        state="ready",
    )
    widget = _ProjectColumnWidget(column)
    try:
        widget.show()
        cells = widget._datavis_widget._field_cells
        for widget_height, expected_heights in ((258, [144, 49]), (458, [294, 99])):
            widget.resize(140, widget_height)
            app.processEvents()

            datavis = widget._datavis_widget
            assert datavis.height() == widget_height - 2 * _COLUMN_ROW_H - theme.INSPECTOR_GAP
            assert [cell.height() for cell in cells] == expected_heights
            assert cells[0].y() == theme.INSPECTOR_GAP
            assert cells[1].y() == (
                cells[0].y() + cells[0].height() + theme.INSPECTOR_GAP
            )
            assert (
                sum(cell.height() for cell in cells)
                + len(cells) * theme.INSPECTOR_GAP
                == datavis.height()
            )
            assert cells[-1].geometry().bottom() == datavis.rect().bottom()
            assert cells[0].field_label.text() == "objects"
            assert cells[1].field_label.text() == "settings"
            assert cells[0].count_label.text() == "3"
            assert cells[1].count_label.text() == "1"
            assert f"color: {theme.TEXT_DIM}" in cells[0].count_label.styleSheet()
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_enforces_readable_minimum_and_formats_exact_count(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    column = ProjectColumn(
        id="vocabulary", title="Vocabulary", count=100,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [
                {"field": "dominant", "count": 3200},
                {"field": "tiny", "count": 1},
            ],
        },
        state="ready",
    )
    widget = _ProjectColumnWidget(column)
    try:
        widget.resize(140, 258)
        widget.show()
        app.processEvents()

        cells = widget._datavis_widget._field_cells
        minimum = widget._datavis_widget._minimum_cell_height
        assert [cell.height() for cell in cells] == [
            widget._datavis_widget.height() - 2 * theme.INSPECTOR_GAP - minimum,
            minimum,
        ]
        assert cells[-1].geometry().bottom() == widget._datavis_widget.rect().bottom()
        assert cells[0].field_label.text() == "dominant"
        assert cells[0].count_label.text() == "3.2k"
        assert cells[1].field_label.text() == "tiny"
        assert cells[1].count_label.text() == "1"

        widget.resize(140, 98)
        app.processEvents()
        assert [cell.height() for cell in cells] == [32, 1]
        assert cells[-1].geometry().bottom() == widget._datavis_widget.rect().bottom()
        assert cells[0].field_label.text() == "dominant"
        assert cells[0].count_label.text() == "3.2k"
        assert cells[1].field_label.text() == ""
        assert cells[1].count_label.text() == ""
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_impossible_density_stays_contained_without_scroll(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    fields = [
        {"field": f"field-{index}", "count": 1}
        for index in range(20)
    ]
    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=20,
        datavis={"kind": "vocabulary_fields", "fields": fields},
        state="ready",
    ))
    try:
        widget.resize(140, 158)
        widget.show()
        app.processEvents()

        datavis = widget._datavis_widget
        cells = datavis._field_cells
        total_gap_height = len(cells) * theme.INSPECTOR_GAP
        assert sum(cell.height() for cell in cells) + total_gap_height == datavis.height() == 99
        assert cells[0].y() == theme.INSPECTOR_GAP
        assert all(
            cells[index].y() == (
                cells[index - 1].geometry().bottom() + 1 + theme.INSPECTOR_GAP
            )
            for index in range(1, len(cells))
        )
        assert cells[-1].geometry().bottom() == datavis.rect().bottom()
        assert all(cell.field_label.text() == "" for cell in cells)
        assert all(cell.count_label.text() == "" for cell in cells)
        assert datavis.findChildren(QScrollArea) == []
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_suppresses_a_line_that_cannot_fit_its_width(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=1,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [{"field": "a-very-long-vocabulary-field", "count": 1234}],
        },
        state="ready",
    ))
    try:
        widget.resize(60, 258)
        widget.show()
        app.processEvents()

        cell = widget._datavis_widget._field_cells[0]
        assert cell.y() == theme.INSPECTOR_GAP
        assert cell.height() + theme.INSPECTOR_GAP == widget._datavis_widget.height()
        assert cell.field_label.text() == ""
        assert cell.count_label.text() == ""
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_vocabulary_datavis_zero_is_empty(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=1,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [{"field": "objects", "count": 1}],
        },
        state="ready",
    ))
    try:
        cells = widget._datavis_widget._field_cells

        widget.set_column(ProjectColumn(
            id="vocabulary", title="Vocabulary", count=0,
            datavis={"kind": "vocabulary_fields", "fields": []}, state="ready",
        ))
        assert widget._count_label.text() == "0"
        assert widget._datavis_widget._fields == []
        assert not any(cell.isVisible() for cell in cells)
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_vocabulary_uses_canonical_inspector_colors(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=1,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [{"field": "objects", "count": 1}],
        },
        state="ready",
    ))
    try:
        widget.resize(140, 258)
        widget.show()
        app.processEvents()
        image = widget.grab().toImage()

        def background_color(child):
            point = child.mapTo(widget, QPoint(5, 5))
            return image.pixelColor(point)

        assert background_color(widget._header_label) == QColor(theme.TITLE_BG)
        assert background_color(widget._count_label) == QColor(theme.PANEL_BG)
        cell = widget._datavis_widget._field_cells[0]
        assert background_color(cell) == QColor(theme.CELL_BG)
        assert background_color(cell.count_label) == QColor(theme.CELL_BG)
        assert f"color: {theme.TEXT_DIM}" in cell.count_label.styleSheet()
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_vocabulary_reuses_canonical_inspector_cell_geometry_and_font(app):
    from visualizers.components.metadata_block import (
        INSPECTOR_ROW_HEIGHT,
        table_ui_cell_style,
    )
    from visualizers.project_visualizer import (
        _LauncherButton,
        _PROJECT_ROW_SEAM_H,
        _ProjectColumnWidget,
        _project_row_side_style,
    )

    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=2,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [
                {"field": "objects", "count": 1},
                {"field": "settings", "count": 1},
            ],
        },
        state="ready",
    ))
    reference = QLabel("Inspector cell")
    launcher = _LauncherButton("Metadata", "F2")
    try:
        widget.resize(140, 258)
        widget.show()
        cells = widget._datavis_widget._field_cells
        reference.setStyleSheet(table_ui_cell_style(
            "", "", include_minimum_height=False,
        ))
        reference.show()
        launcher.show()
        app.processEvents()

        assert widget._datavis_widget._minimum_cell_height == INSPECTOR_ROW_HEIGHT
        assert cells[0].field_label.styleSheet() == reference.styleSheet()
        assert cells[0].field_label.font().family() == reference.font().family() == theme.FAMILY_UI
        assert cells[0].field_label.font().pointSize() == reference.font().pointSize() == theme.BASE_PT
        assert cells[0].field_label.font().weight() == reference.font().weight()
        assert cells[0].count_label.font() == cells[0].field_label.font()
        assert f"color: {theme.TEXT_DIM}" in launcher._shortcut_label.styleSheet()
        assert f"color: {theme.TEXT_DIM}" in cells[0].count_label.styleSheet()
        assert cells[0].field_label.alignment() == Qt.AlignLeft | Qt.AlignVCenter
        assert cells[0].count_label.alignment() == Qt.AlignRight | Qt.AlignVCenter
        cell_margins = cells[0].layout().contentsMargins()
        launcher_margins = launcher.layout().contentsMargins()
        assert cell_margins.left() == launcher_margins.left()
        assert cell_margins.top() == launcher_margins.top()
        assert cell_margins.bottom() == launcher_margins.bottom()
        assert cell_margins.right() == _PROJECT_ROW_SEAM_H
        assert cells[0].layout().spacing() == launcher.layout().spacing()
        assert cells[0].rect() == cells[0].contentsRect()
        assert widget._count_label.rect() == widget._count_label.contentsRect()
        assert _project_row_side_style() in cells[0].styleSheet()
        assert "border-bottom" not in cells[0].styleSheet()
        assert "border: none" in cells[0].field_label.styleSheet()
        assert "border: none" in cells[0].count_label.styleSheet()
        assert cells[0].field_label.contentsRect().left() == 0
        assert cells[0].field_label.geometry().right() < cells[0].count_label.geometry().left()
        assert cells[0].count_label.geometry().right() == (
            cells[0].rect().right() - _PROJECT_ROW_SEAM_H
        )
        assert cells[0].count_label.width() == cells[1].count_label.width()
        assert cells[1].y() == (
            cells[0].geometry().bottom() + 1 + theme.INSPECTOR_GAP
        )
    finally:
        launcher.close()
        launcher.deleteLater()
        reference.close()
        reference.deleteLater()
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_vocabulary_header_count_and_datavis_use_full_column_width(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=1,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [{"field": "objects", "count": 1}],
        },
        state="ready",
    ))
    try:
        for width in (90, 140, 240):
            widget.resize(width, 258)
            widget.show()
            app.processEvents()

            cell = widget._datavis_widget._field_cells[0]
            assert widget._header_label.geometry().left() == 0
            assert widget._count_label.geometry().left() == 0
            assert widget._datavis_widget.geometry().left() == 0
            assert cell.geometry().left() == 0
            assert {
                widget._header_label.width(),
                widget._count_label.width(),
                widget._datavis_widget.width(),
                cell.width(),
            } == {width}
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_vocabulary_rows_use_one_full_width_canonical_gap(app):
    from visualizers.project_visualizer import (
        _COLUMN_ROW_H,
        _PROJECT_ROW_SEAM_H,
        _ProjectColumnWidget,
    )

    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=2,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [
                {"field": "objects", "count": 1},
                {"field": "settings", "count": 1},
            ],
        },
        state="ready",
    ))
    try:
        widget.resize(140, 258)
        widget.show()
        app.processEvents()

        datavis = widget._datavis_widget
        first, last = datavis._field_cells
        assert last.y() == (
            first.geometry().bottom() + 1 + theme.INSPECTOR_GAP
        )
        assert "border-bottom" not in first.styleSheet()
        assert f"border: {_PROJECT_ROW_SEAM_H}px solid {theme.UI_BORDER}" in widget._header_label.styleSheet()
        assert f"border-bottom: {_PROJECT_ROW_SEAM_H}px solid {theme.UI_BORDER}" in widget._count_border_style
        assert f"border-bottom: {_PROJECT_ROW_SEAM_H}px solid {theme.UI_BORDER}" in widget._count_label.styleSheet()
        assert f"border-left: {_PROJECT_ROW_SEAM_H}px solid {theme.UI_BORDER}" in widget._count_label.styleSheet()
        assert f"border-right: {_PROJECT_ROW_SEAM_H}px solid {theme.UI_BORDER}" in widget._count_label.styleSheet()
        assert widget._count_label.height() == _COLUMN_ROW_H
        assert (
            sum(cell.height() for cell in (first, last))
            + 2 * theme.INSPECTOR_GAP
            == datavis.height()
        )

        image = datavis.grab().toImage()
        assert first.y() == theme.INSPECTOR_GAP
        for y in range(theme.INSPECTOR_GAP):
            for x in (0, 1, 8, datavis.width() // 2, datavis.width() - 2, datavis.width() - 1):
                assert image.pixelColor(x, y) == QColor(theme.CANVAS_BG)
        assert image.pixelColor(2, theme.INSPECTOR_GAP) == QColor(theme.CELL_BG)
        assert image.pixelColor(datavis.width() - 2, theme.INSPECTOR_GAP) == QColor(theme.CELL_BG)
        gap_top = first.geometry().bottom() + 1
        gap_bottom = last.y() - 1
        assert gap_bottom - gap_top + 1 == theme.INSPECTOR_GAP
        assert image.pixelColor(2, gap_top - 1) == QColor(theme.CELL_BG)
        for y in range(gap_top, gap_bottom + 1):
            for x in (0, 1, 8, datavis.width() // 2, datavis.width() - 2, datavis.width() - 1):
                assert image.pixelColor(x, y) == QColor(theme.CANVAS_BG)
        assert image.pixelColor(2, gap_bottom + 1) == QColor(theme.CELL_BG)
        assert image.pixelColor(datavis.width() - 2, gap_top - 1) == QColor(theme.CELL_BG)
        assert image.pixelColor(datavis.width() - 2, gap_bottom + 1) == QColor(theme.CELL_BG)
        assert image.pixelColor(2, datavis.height() - 1) == QColor(theme.CELL_BG)

        column_image = widget.grab().toImage()
        header_gap_top = widget._header_label.geometry().bottom() + 1
        assert widget._loading_gap.geometry().getRect() == (
            0, header_gap_top, widget.width(), theme.INSPECTOR_GAP,
        )
        for y in range(header_gap_top, header_gap_top + theme.INSPECTOR_GAP):
            for x in (0, 1, 8, widget.width() // 2, widget.width() - 2, widget.width() - 1):
                assert column_image.pixelColor(x, y) == QColor(theme.CANVAS_BG)
        assert widget._count_label.geometry().top() == header_gap_top + theme.INSPECTOR_GAP

        datavis_top = datavis.geometry().top()
        assert datavis_top == widget._count_label.geometry().bottom() + 1
        assert column_image.pixelColor(2, datavis_top - 1) == QColor(theme.UI_BORDER)
        assert column_image.pixelColor(widget.width() // 2, datavis_top - 1) == QColor(theme.UI_BORDER)
        assert column_image.pixelColor(widget.width() - 2, datavis_top - 1) == QColor(theme.UI_BORDER)
        for y in range(datavis_top, datavis_top + theme.INSPECTOR_GAP):
            for x in (0, 1, 8, widget.width() // 2, widget.width() - 2, widget.width() - 1):
                assert column_image.pixelColor(x, y) == QColor(theme.CANVAS_BG)
        assert column_image.pixelColor(2, datavis_top + theme.INSPECTOR_GAP) == QColor(theme.CELL_BG)
        assert column_image.pixelColor(
            widget.width() - 2, datavis_top + theme.INSPECTOR_GAP,
        ) == QColor(theme.CELL_BG)
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_vocabulary_count_matches_other_project_counts(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    vocabulary = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=8400,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [{"field": "objects", "count": 8400}],
        },
        state="ready",
    ))
    movies = _ProjectColumnWidget(ProjectColumn(
        id="movies", title="Movies", count=8400,
        datavis={"kind": "empty"}, state="ready",
    ))
    try:
        for widget in (vocabulary, movies):
            widget.resize(140, 258)
            widget.show()
        app.processEvents()

        vocab_count = vocabulary._count_label
        movies_count = movies._count_label
        assert vocab_count.geometry() == movies_count.geometry()
        assert vocab_count.rect() == movies_count.rect()
        assert vocab_count.contentsRect() == movies_count.contentsRect()
        assert vocab_count.minimumHeight() == movies_count.minimumHeight()
        assert vocab_count.maximumHeight() == movies_count.maximumHeight()
        assert vocab_count.font() == movies_count.font()
        assert vocab_count.styleSheet() == movies_count.styleSheet()
        assert vocab_count.text() == movies_count.text() == "8.4k"
    finally:
        for widget in (vocabulary, movies):
            widget.close()
            widget.deleteLater()
        app.processEvents()


def test_project_vocabulary_count_width_uses_styled_label_size_hint(app):
    from visualizers.project_visualizer import _ProjectColumnWidget

    widget = _ProjectColumnWidget(ProjectColumn(
        id="vocabulary", title="Vocabulary", count=2433,
        datavis={
            "kind": "vocabulary_fields",
            "fields": [{"field": "action", "count": 2433}],
        },
        state="ready",
    ))
    try:
        widget.resize(140, 258)
        widget.show()
        app.processEvents()

        count_label = widget._datavis_widget._field_cells[0].count_label
        assert count_label.text() == "2.4k"
        assert count_label.width() >= count_label.sizeHint().width()
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_project_visualizer_splitter_has_no_extra_browser_inspector_gap(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        for window_width in (900, 1200, 1500):
            window.resize(window_width, 700)
            app.processEvents()

            splitter = window._splitter
            browser = window._browser
            inspector = window._inspector_shell
            handle = splitter.handle(1)

            browser_right = browser.mapTo(splitter, QPoint(0, 0)).x() + browser.width()
            handle_left = handle.mapTo(splitter, QPoint(0, 0)).x()
            handle_right = handle_left + handle.width()
            inspector_left = inspector.mapTo(splitter, QPoint(0, 0)).x()

            assert handle.width() == splitter.handleWidth()
            assert browser_right == handle_left
            assert handle_right == inspector_left
            assert inspector_left - browser_right == splitter.handleWidth()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_visualizer_hidden_hub_defers_dashboard_until_shown(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    starts = []
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: starts.append(self.generation),
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        assert starts == []
        assert window._project_columns_worker is None
        assert not window._column_loading_timer.isActive()
        window.show()
        app.processEvents()
        assert starts == [1]
        assert window._project_load_generation == 1
        assert window._project_load_state == "loading"
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_visualizer_show_does_not_restart_running_initial_load(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    release_worker = threading.Event()
    worker_started = threading.Event()

    def blocked_live_columns(_project_path):
        worker_started.set()
        assert release_worker.wait(5), "test did not release Project worker"
        return [
            ProjectColumn(
                id=col_id, title=title, count=1,
                datavis={"kind": "empty"}, state="ready",
            )
            for col_id, title in PROJECT_COLUMN_IDS_AND_TITLES
            if col_id in ("movies", "gameplay", "silhouettes", "engravings")
        ]

    monkeypatch.setattr(corpus_stats_mod, "get_live_project_columns", blocked_live_columns)
    monkeypatch.setattr(
        corpus_stats_mod,
        "get_cached_project_columns",
        lambda _project_path: [
            ProjectColumn(
                id=col_id, title=title, count=1,
                datavis={"kind": "empty"}, state="ready",
            )
            for col_id, title in PROJECT_COLUMN_IDS_AND_TITLES
            if col_id in ("shots", "vocabulary")
        ],
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        assert worker_started.wait(1), "Project worker did not start"
        worker = window._project_columns_worker
        assert worker.isRunning()

        window.show()
        app.processEvents()

        assert window._project_columns_worker is worker
        assert window._project_load_generation == 1
        assert window._project_load_state == "loading"
        assert all(
            widget._loading_bar._active
            for widget in window._project_column_widgets.values()
        )

        release_worker.set()
        assert worker.wait(5000), "Project worker did not finish"
        app.processEvents()
        assert window._project_load_state == "loaded"
    finally:
        release_worker.set()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_project_visualizer_show_hide_does_not_restart_loaded_initial_load(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    starts = []
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: starts.append(self.generation),
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        window._on_columns_tier_ready(window._project_load_generation, [
            ProjectColumn(
                id=col_id, title=title, count=1,
                datavis={"kind": "empty"}, state="ready",
            )
            for col_id, title in PROJECT_COLUMN_IDS_AND_TITLES
        ])
        assert window._project_load_state == "loaded"

        window.show()
        app.processEvents()
        window.hide()
        app.processEvents()
        window.show()
        app.processEvents()

        assert starts == [1]
        assert window._project_load_generation == 1
        assert window._project_load_state == "loaded"
        assert all(
            widget.column.state == "ready"
            for widget in window._project_column_widgets.values()
        )
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("project_path", [None, ""])
def test_project_columns_worker_reports_unselected_project(project_path, app, monkeypatch):
    from visualizers.project_visualizer import _ProjectColumnsWorker

    monkeypatch.setattr(
        corpus_stats_mod, "get_live_project_columns",
        lambda *_args: pytest.fail("unselected project must not be read"),
    )
    results = []
    worker = _ProjectColumnsWorker(project_path, generation=23)
    worker.tier_failed.connect(lambda *values: results.append(values))
    worker.start()
    assert worker.wait(1000)
    app.processEvents()
    assert results == [
        (23, "live", "No project selected"),
        (23, "cached", "No project selected"),
    ]


def test_project_columns_worker_reports_unexpected_entry_error(tmp_path, app, monkeypatch):
    from visualizers.project_visualizer import _ProjectColumnsWorker

    def fail_entry(_project):
        raise TypeError("invalid entry context")

    monkeypatch.setattr("tool.project_access.operation", fail_entry)
    results = []
    worker = _ProjectColumnsWorker(str(tmp_path), generation=24)
    worker.tier_failed.connect(lambda *values: results.append(values))
    worker.start()
    assert worker.wait(1000)
    app.processEvents()
    assert results == [
        (24, "live", "TypeError: invalid entry context"),
        (24, "cached", "TypeError: invalid entry context"),
    ]


def test_project_columns_worker_emits_generation_with_both_tiers(tmp_path, app, monkeypatch):
    from visualizers.project_visualizer import _ProjectColumnsWorker

    live_columns = [
        ProjectColumn(
            id="movies", title="Movies", count=12,
            datavis={"kind": "empty"}, state="ready",
        ),
    ]
    cached_columns = [
        ProjectColumn(
            id="vocabulary", title="Vocabulary", count=1832,
            datavis={"kind": "empty"}, state="ready",
        ),
    ]
    monkeypatch.setattr(corpus_stats_mod, "get_live_project_columns", lambda _path: live_columns)
    monkeypatch.setattr(corpus_stats_mod, "get_cached_project_columns", lambda _path: cached_columns)

    results = []
    worker = _ProjectColumnsWorker(str(tmp_path), generation=17)
    worker.tier_ready.connect(
        lambda generation, columns: results.append((generation, columns))
    )

    worker.run()

    assert results == [(17, live_columns), (17, cached_columns)]


def test_project_columns_worker_reports_live_failure_and_still_attempts_cached(tmp_path,
    app, monkeypatch,
):
    from visualizers.project_visualizer import _ProjectColumnsWorker

    cached_columns = [
        ProjectColumn(
            id="vocabulary", title="Vocabulary", count=1832,
            datavis={"kind": "empty"}, state="ready",
        ),
    ]

    def fail_live(_path):
        raise RuntimeError("live failed")

    monkeypatch.setattr(corpus_stats_mod, "get_live_project_columns", fail_live)
    monkeypatch.setattr(corpus_stats_mod, "get_cached_project_columns", lambda _path: cached_columns)

    events = []
    worker = _ProjectColumnsWorker(str(tmp_path), generation=17)
    worker.tier_ready.connect(
        lambda generation, columns: events.append(("ready", generation, columns))
    )
    worker.tier_failed.connect(
        lambda generation, tier, message: events.append(
            ("failed", generation, tier, message)
        )
    )

    worker.run()

    assert events == [
        ("failed", 17, "live", "RuntimeError: live failed"),
        ("ready", 17, cached_columns),
    ]


def test_project_columns_worker_reports_cached_failure_after_live_result(tmp_path,
    app, monkeypatch,
):
    from visualizers.project_visualizer import _ProjectColumnsWorker

    live_columns = [
        ProjectColumn(
            id="movies", title="Movies", count=12,
            datavis={"kind": "empty"}, state="ready",
        ),
    ]

    def fail_cached(_path):
        raise ValueError("cached failed")

    monkeypatch.setattr(corpus_stats_mod, "get_live_project_columns", lambda _path: live_columns)
    monkeypatch.setattr(corpus_stats_mod, "get_cached_project_columns", fail_cached)

    events = []
    worker = _ProjectColumnsWorker(str(tmp_path), generation=23)
    worker.tier_ready.connect(
        lambda generation, columns: events.append(("ready", generation, columns))
    )
    worker.tier_failed.connect(
        lambda generation, tier, message: events.append(
            ("failed", generation, tier, message)
        )
    )

    worker.run()

    assert events == [
        ("ready", 23, live_columns),
        ("failed", 23, "cached", "ValueError: cached failed"),
    ]


def test_project_visualizer_live_failure_settles_tier_and_preserves_cached_results(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        generation = window._project_load_generation
        cached_columns = [
            ProjectColumn(
                id="shots", title="Shots", count=4821,
                datavis={"kind": "empty"}, state="ready",
            ),
            ProjectColumn(
                id="vocabulary", title="Vocabulary", count=1832,
                datavis={"kind": "empty"}, state="ready",
            ),
        ]
        window._on_columns_tier_ready(generation, cached_columns)
        window._on_columns_tier_failed(generation, "live", "RuntimeError: live failed")

        widgets = window._project_column_widgets
        for col_id in (
            "movies", "gameplay", "silhouettes", "engravings",
        ):
            assert widgets[col_id].column.count is None
            assert widgets[col_id].column.state == "unavailable"
            assert widgets[col_id].column.reason == "live_tier_error"
        assert widgets["shots"].column.count == 4821
        assert widgets["shots"].column.state == "ready"
        assert widgets["vocabulary"].column.count == 1832
        assert window._project_load_state == "loaded"
        assert not window._column_loading_timer.isActive()
        assert all(
            widget.column.state != "loading"
            for widget in widgets.values()
        )
    finally:
        window.close()


def test_project_visualizer_cached_failure_settles_tier_and_preserves_live_results(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        generation = window._project_load_generation
        live_columns = [
            ProjectColumn(
                id="movies", title="Movies", count=0,
                datavis={"kind": "empty"}, state="ready",
            ),
            ProjectColumn(
                id="gameplay", title="Gameplay", count=3,
                datavis={"kind": "empty"}, state="ready",
            ),
            ProjectColumn(
                id="silhouettes", title="Silhouettes", count=7,
                datavis={"kind": "silhouette_fields", "fields": [
                    {"field": "animals", "count": 7},
                ]}, state="ready",
            ),
            ProjectColumn(
                id="engravings", title="Engravings", count=0,
                datavis={"kind": "engraving_fields", "fields": []}, state="ready",
            ),
        ]
        window._on_columns_tier_ready(generation, live_columns)
        window._on_columns_tier_failed(generation, "cached", "ValueError: cached failed")

        widgets = window._project_column_widgets
        assert widgets["movies"].column.count == 0
        assert widgets["movies"].column.state == "ready"
        assert widgets["movies"]._count_label.text() == "0"
        assert widgets["gameplay"].column.count == 3
        assert widgets["silhouettes"].column.count == 7
        assert widgets["engravings"].column.count == 0
        for col_id in ("shots", "vocabulary"):
            assert widgets[col_id].column.count is None
            assert widgets[col_id].column.state == "unavailable"
            assert widgets[col_id].column.reason == "cached_tier_error"
            assert widgets[col_id]._count_label.text() == "ACCESS ERROR"
            assert widgets[col_id]._count_label.toolTip() == "ValueError: cached failed"
        assert window._project_load_state == "loaded"
        assert not window._column_loading_timer.isActive()
        assert all(
            widget.column.state != "loading"
            for widget in widgets.values()
        )
    finally:
        window.close()


def test_project_visualizer_ignores_stale_generation_tier_failure(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        current_generation = window._project_load_generation
        current_worker = window._project_columns_worker
        window._on_columns_tier_failed(
            current_generation - 1, "live", "RuntimeError: old failure",
        )

        assert window._project_load_generation == current_generation
        assert window._project_columns_worker is current_worker
        assert window._project_load_state == "loading"
        assert window._column_loading_timer.isActive()
        assert all(
            widget.column.state == "loading"
            for widget in window._project_column_widgets.values()
        )
    finally:
        window.close()


def test_project_visualizer_rejects_older_generation_without_affecting_current_load(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        current_generation = window._project_load_generation
        current_worker = window._project_columns_worker
        window._on_columns_tier_ready(current_generation - 1, [
            ProjectColumn(
                id="movies", title="Movies", count=12,
                datavis={"kind": "empty"}, state="ready",
            ),
        ])

        assert window._project_load_generation == current_generation
        assert window._project_columns_worker is current_worker
        assert window._project_load_state == "loading"
        assert window._column_loading_timer.isActive()
        assert all(
            widget.column.state == "loading"
            for widget in window._project_column_widgets.values()
        )

        window._on_columns_tier_ready(current_generation, [
            ProjectColumn(
                id="movies", title="Movies", count=99,
                datavis={"kind": "empty"}, state="ready",
            ),
        ])
        assert window._project_column_widgets["movies"]._count_label.text() == "99"
    finally:
        window.close()


def test_project_visualizer_old_live_tier_cannot_overwrite_new_generation(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        old_generation = window._project_load_generation
        window._start_project_columns_load(force=True)
        current_generation = window._project_load_generation
        assert current_generation == old_generation + 1

        window._on_columns_tier_ready(current_generation, [
            ProjectColumn(
                id="movies", title="Movies", count=99,
                datavis={"kind": "empty"}, state="ready",
            ),
        ])
        window._on_columns_tier_ready(old_generation, [
            ProjectColumn(
                id="movies", title="Movies", count=12,
                datavis={"kind": "empty"}, state="ready",
            ),
        ])

        widget = window._project_column_widgets["movies"]
        assert widget.column.count == 99
        assert widget._count_label.text() == "99"
        assert window._project_load_generation == current_generation
        assert window._project_load_state == "loading"
        assert window._column_loading_timer.isActive()
    finally:
        window.close()


def test_project_visualizer_old_cached_tier_cannot_overwrite_new_generation(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        old_generation = window._project_load_generation
        window._start_project_columns_load(force=True)
        current_generation = window._project_load_generation
        assert current_generation == old_generation + 1

        window._on_columns_tier_ready(current_generation, [
            ProjectColumn(
                id="vocabulary", title="Vocabulary", count=1832,
                datavis={"kind": "empty"}, state="ready",
            ),
        ])
        window._on_columns_tier_ready(old_generation, [
            ProjectColumn(
                id="vocabulary", title="Vocabulary", count=7,
                datavis={"kind": "empty"}, state="ready",
            ),
        ])

        widget = window._project_column_widgets["vocabulary"]
        assert widget.column.count == 1832
        assert widget._count_label.text() == "1.8k"
        assert window._project_load_generation == current_generation
        assert window._project_load_state == "loading"
        assert window._column_loading_timer.isActive()
    finally:
        window.close()


def test_project_visualizer_current_generation_tier_updates_only_matching_columns(tmp_path,
    app, fake_prefs, monkeypatch,
):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        live_columns = [
            ProjectColumn(id="movies", title="Movies", count=12, datavis={"kind": "empty"}, state="ready"),
            ProjectColumn(id="gameplay", title="Gameplay", count=3, datavis={"kind": "empty"}, state="ready"),
            ProjectColumn(id="silhouettes", title="Silhouettes", count=91, datavis={"kind": "empty"}, state="ready"),
            ProjectColumn(id="engravings", title="Engravings", count=28, datavis={"kind": "empty"}, state="ready"),
        ]
        window._on_columns_tier_ready(window._project_load_generation, live_columns)

        widgets = window._project_column_widgets
        assert widgets["movies"].column.state == "ready"
        assert widgets["movies"]._count_label.text() == "12"
        # The cached tier hasn't arrived yet — those columns stay loading.
        assert widgets["vocabulary"].column.state == "loading"
        assert widgets["vocabulary"]._loading_bar._active is True
        assert window._column_loading_timer.isActive()

        cached_columns = [
            ProjectColumn(id="shots", title="Shots", count=4821, datavis={"kind": "empty"}, state="ready"),
            ProjectColumn(id="vocabulary", title="Vocabulary", count=1832, datavis={"kind": "empty"}, state="ready"),
        ]
        window._on_columns_tier_ready(window._project_load_generation, cached_columns)

        # All six columns resolved — the shared loading timer stops.
        assert not window._column_loading_timer.isActive()
    finally:
        window.close()


def test_project_visualizer_unavailable_column_shows_compact_index_status(tmp_path, app, fake_prefs, monkeypatch):
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr("visualizers.project_visualizer._ProjectColumnsWorker.start", lambda self: None)

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window._on_columns_tier_ready(window._project_load_generation, [
            ProjectColumn(id="vocabulary", title="Vocabulary", count=None, datavis={"kind": "empty"}, state="unavailable", reason="corpus_stats_missing"),
        ])
        widget = window._project_column_widgets["vocabulary"]
        assert widget._count_label.text() == "→ INDEX"
        assert "\n" not in widget._count_label.text()
        assert "—" not in widget._count_label.text()
        assert "INDEX REQUIRED" not in widget._count_label.text()
        assert widget._loading_bar._active is False

        widget.set_column(ProjectColumn(
            id="vocabulary", title="Vocabulary", count=None,
            datavis={"kind": "empty"}, state="stale", reason="vocabulary_index_stale",
        ))
        assert widget._count_label.text() == "INDEX STALE"
        assert "\n" not in widget._count_label.text()
        assert "\u2014" not in widget._count_label.text()
        assert widget.column.state == "stale"
    finally:
        window.close()


def test_project_visualizer_worker_populates_columns_end_to_end(tmp_path, app, fake_prefs, monkeypatch):
    """Real QThread run, not mocked — proves the signal wiring actually works."""
    fake_prefs["path"] = str(tmp_path)
    monkeypatch.setattr(
        corpus_stats_mod, "get_live_project_columns",
        lambda p: [ProjectColumn(id="movies", title="Movies", count=314, datavis={"kind": "empty"}, state="ready"),
                   ProjectColumn(id="gameplay", title="Gameplay", count=2, datavis={"kind": "empty"}, state="ready"),
                   ProjectColumn(id="silhouettes", title="Silhouettes", count=883723, datavis={"kind": "empty"}, state="ready"),
                   ProjectColumn(id="engravings", title="Engravings", count=4123, datavis={"kind": "empty"}, state="ready")],
    )
    monkeypatch.setattr(
        corpus_stats_mod, "get_cached_project_columns",
        lambda p: [ProjectColumn(id="shots", title="Shots", count=285500, datavis={"kind": "empty"}, state="ready"),
               ProjectColumn(id="vocabulary", title="Vocabulary", count=8418, datavis={"kind": "empty"}, state="ready")],
    )

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        assert window._project_columns_worker.wait(5000), "worker did not finish in time"
        app.processEvents()

        widgets = window._project_column_widgets
        assert widgets["movies"]._count_label.text() == "314"
        assert widgets["shots"]._count_label.text() == "285.5k"
        assert all(w.column.state == "ready" for w in widgets.values())
        assert not window._column_loading_timer.isActive()
    finally:
        window.close()


def test_project_visualizer_browse_restarts_column_loading(app, fake_prefs, monkeypatch, tmp_path):
    monkeypatch.setattr(
        corpus_stats_mod, "get_live_project_columns",
        lambda p: [ProjectColumn(id="movies", title="Movies", count=1, datavis={"kind": "empty"}, state="ready"),
                   ProjectColumn(id="gameplay", title="Gameplay", count=1, datavis={"kind": "empty"}, state="ready"),
                   ProjectColumn(id="shots", title="Shots", count=1, datavis={"kind": "empty"}, state="ready")],
    )
    monkeypatch.setattr(corpus_stats_mod, "get_cached_project_columns", lambda p: [])

    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    try:
        window.show()
        assert window._project_columns_worker.wait(5000)
        app.processEvents()

        monkeypatch.setattr(
            corpus_stats_mod, "get_live_project_columns",
            lambda p: [ProjectColumn(id="movies", title="Movies", count=99, datavis={"kind": "empty"}, state="ready"),
                       ProjectColumn(id="gameplay", title="Gameplay", count=1, datavis={"kind": "empty"}, state="ready"),
                       ProjectColumn(id="shots", title="Shots", count=1, datavis={"kind": "empty"}, state="ready")],
        )
        monkeypatch.setattr(
            "visualizers.project_visualizer.QFileDialog.getExistingDirectory",
            lambda *a, **k: str(tmp_path),
        )
        window._on_browse()

        assert window._project_column_widgets["movies"].column.state == "loading"
        assert window._project_load_generation == 2
        assert window._project_load_state == "loading"
        assert window._project_columns_worker.wait(5000)
        app.processEvents()

        assert window._project_column_widgets["movies"]._count_label.text() == "99"
    finally:
        window.close()


@pytest.mark.parametrize("count, expected", [
    (None, "\u2014"),
    (0, "0"),
    (999, "999"),
    (1000, "1k"),
    (1800, "1.8k"),
    (1445, "1.4k"),
    (2433, "2.4k"),
    (3972, "4k"),
    (48000, "48k"),
    (48213, "48.2k"),
    (285473, "285.5k"),
    (898557, "898.6k"),
    (1_000_000, "1M"),
    (1_200_000, "1.2M"),
    (2_500_000, "2.5M"),
])
def test_format_column_count(count, expected):
    from visualizers.project_visualizer import _format_column_count

    assert _format_column_count(count) == expected


# ---------------------------------------------------------------------------
# Backup section: shared guarded mirror workflow
# ---------------------------------------------------------------------------

def _build_project_window(monkeypatch, fake_prefs, tmp_path):
    fake_prefs["path"] = str(tmp_path)
    fake_prefs["backup_path"] = str(tmp_path)
    monkeypatch.setattr(
        "visualizers.project_visualizer._ProjectColumnsWorker.start",
        lambda self: None,
    )
    from visualizers.project_visualizer import ProjectVisualizer

    window = ProjectVisualizer()
    _wait_backup(QApplication.instance(), window)
    return window


def _backup_preview(tmp_path, *, deleting=False, blocked=False):
    return {'context': {'destination': str(tmp_path / 'external')},
            'actions': {'copy': {'count': 2}, 'update': {'count': 1},
                        'delete': {'count': int(deleting)}, 'check': {'count': 3}},
            'source_file_count': 6, 'estimated_delete_recovery_bytes': 123,
            'bytes_to_transfer': 456, 'capacity_bytes': 10000,
            'available_bytes': 1000, 'required_capacity_bytes': 500,
            'apply_blocked': ['Explicit adoption required'] if blocked else [],
            'plan': str(tmp_path / 'plan.sqlite3'), 'plan_digest': 'fixture-digest'}


def _wait_backup(app, window):
    from PyQt5.QtCore import QElapsedTimer
    from PyQt5.QtTest import QTest
    timer = QElapsedTimer()
    timer.start()
    while window._backup_active and timer.elapsed() < 5000:
        app.processEvents()
        QTest.qWait(1)
    assert not window._backup_active


@pytest.mark.parametrize('confirm,deleting,delete_confirm', [
    (False, False, False), (True, False, False),
    (True, True, False), (True, True, True),
])
def test_backup_button_preview_confirm_and_shared_execute(
    app, fake_prefs, monkeypatch, tmp_path, confirm, deleting, delete_confirm,
):
    from PyQt5.QtWidgets import QMessageBox
    from services import backup_mirror
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    preview = _backup_preview(tmp_path, deleting=deleting)
    calls, dialogs = [], []

    def prepare(project, configured, **options):
        calls.append(('preview', project, configured))
        options['progress']({'phase': 'preview', 'entries': 6})
        return preview

    def execute(project, configured, reviewed, **options):
        assert reviewed is preview
        assert options['approve_delete'] == deleting
        calls.append(('execute', project, configured))
        options['progress']({'phase': 'verify', 'files_verified': 6})
        return {'files_verified': 6}

    def question(*args):
        raise AssertionError('Ordinary confirmation must be inline')

    def warning(parent, title, text, buttons, default):
        assert default == QMessageBox.No
        dialogs.append(text)
        return QMessageBox.Yes if delete_confirm else QMessageBox.No

    monkeypatch.setattr(backup_mirror, 'prepare_mirror', prepare)
    monkeypatch.setattr(backup_mirror, 'execute_preview', execute)
    monkeypatch.setattr(QMessageBox, 'question', question)
    monkeypatch.setattr(QMessageBox, 'warning', warning)
    try:
        window.backup_btn.click()
        _wait_backup(app, window)
        assert window.backup_btn.text() == 'Confirm'
        summary = window.backup_status.text()
        assert 'Copy: 2; update: 1' in summary
        assert '456 bytes' in summary and 'available: 1,000 bytes' in summary
        assert not window.backup_verify_btn.isEnabled()
        if confirm:
            window.backup_btn.click()
            if not deleting or delete_confirm:
                assert window.backup_btn.text().startswith('Mirroring')
                _wait_backup(app, window)
            else:
                assert window.backup_btn.text() == 'Confirm'
                window.backup_cancel_btn.click()
        else:
            window.backup_cancel_btn.click()
        expected = ['preview', 'execute'] if confirm and (not deleting or delete_confirm) else ['preview']
        assert [call[0] for call in calls] == expected
        assert all(call[1:] == (str(tmp_path), str(tmp_path)) for call in calls)
        assert str(tmp_path / 'external') in summary
        assert len(dialogs) == int(confirm and deleting)
        assert ('Done:' in window.backup_status.text()) == ('execute' in expected)
        assert window.backup_browse_btn.isEnabled() and window.project_browse_btn.isEnabled()
        assert not window._backup_loading_timer.isActive()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize('stage', ['preview', 'execute', 'blocked'])
def test_backup_reports_blockers_and_service_errors(app, fake_prefs, monkeypatch, tmp_path, stage):
    from services import backup_mirror
    from PyQt5.QtWidgets import QMessageBox
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    def fail(*args, **options):
        raise backup_mirror.MirrorError('fixture device or stale plan failure')

    monkeypatch.setattr(backup_mirror, 'prepare_mirror', fail if stage == 'preview' else
                        lambda *args, **options: _backup_preview(tmp_path, blocked=stage == 'blocked'))
    monkeypatch.setattr(backup_mirror, 'execute_preview', fail)
    try:
        window._on_backup_run()
        _wait_backup(app, window)
        if stage == 'execute':
            assert window.backup_btn.text() == 'Confirm'
            window._on_backup_run()
            _wait_backup(app, window)
        assert 'Done:' not in window.backup_status.text()
        assert ('BLOCKED' if stage == 'blocked' else 'fixture device or stale plan failure') in window.backup_status.text()
        assert window.backup_btn.text() == 'Retry'
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_backup_worker_responsive_cancel_duplicate_and_close(app, fake_prefs, monkeypatch, tmp_path):
    import threading
    from PyQt5.QtCore import QThread, QTimer
    from services import backup_mirror
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    entered, release = threading.Event(), threading.Event()
    calls, ticks = [], []

    def prepare(*args, **options):
        assert QThread.currentThread() != app.thread()
        calls.append('preview')
        entered.set()
        release.wait(5)
        backup_mirror.checkpoint(options['progress'], options['cancelled'], 'preview')
        raise AssertionError('Cancellation must stop preview')

    monkeypatch.setattr(backup_mirror, 'prepare_mirror', prepare)
    try:
        window._on_backup_run()
        assert window.backup_btn.text().startswith('Preparing')
        assert entered.wait(2)
        QTimer.singleShot(0, lambda: ticks.append('responsive'))
        app.processEvents()
        assert ticks == ['responsive']
        window._on_backup_run()
        assert calls == ['preview']
        window._cancel_backup()
        assert not window.backup_btn.isEnabled()
        assert not window.close()
        assert window._backup_worker.isRunning()
    finally:
        release.set()
        _wait_backup(app, window)
        assert 'Cancelled' in window.backup_status.text()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_backup_path_resolution_is_deferred_to_worker(app, fake_prefs, monkeypatch, tmp_path):
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    try:
        fake_prefs['backup_path'] = '/nonexistent/old-mount/backups/project'
        window._refresh_backup_button()
        assert window.backup_btn.isEnabled()
        assert not hasattr(window, '_backup_proc')
        fake_prefs['backup_path'] = ''
        window._refresh_backup_button()
        assert not window.backup_btn.isEnabled()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_backup_layout_path_selection_and_long_path(app, fake_prefs, monkeypatch, tmp_path):
    from visualizers.project_visualizer import QFileDialog
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    try:
        window.show()
        long_path = str(tmp_path / ('long-destination-' * 30))
        fake_prefs['backup_path'] = long_path
        window._refresh_backup_button()
        app.processEvents()
        assert window.backup_browse_btn.text() == 'Path'
        assert window.backup_browse_btn.mapTo(window, QPoint()).x() < window.backup_path_edit.mapTo(window, QPoint()).x()
        assert window.backup_path_edit.toolTip() == long_path
        assert window.backup_path_edit.text() != long_path
        assert window.backup_btn.text() == 'Mirror' and window.backup_verify_btn.text() == 'Verify'
        assert abs(window.backup_btn.width() - window.backup_verify_btn.width()) <= 1
        assert window.backup_path_edit.width() < window.width()
        monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: '')
        window.backup_browse_btn.click()
        assert fake_prefs['backup_path'] == long_path
        monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: str(tmp_path / 'new-destination'))
        window.backup_browse_btn.click()
        _wait_backup(app, window)
        assert fake_prefs['backup_path'] == str(tmp_path / 'new-destination')
        assert window.backup_path_edit.toolTip() == fake_prefs['backup_path']
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize('outcome', ['success', 'partial', 'error'])
def test_backup_verify_shared_service_progress_and_result(app, fake_prefs, monkeypatch, tmp_path, outcome):
    from services import backup_mirror
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    calls = []
    def forbidden(*args, **kwargs):
        raise AssertionError('Verify must never synchronize or plan')
    def verify(project, configured, **options):
        calls.append((project, configured, options['full']))
        options['progress']({'phase': 'verify', 'files_verified': 4, 'total_files': 8, 'sqlite_databases_verified': 2})
        if outcome == 'error':
            raise backup_mirror.MirrorError('USB disconnected after checksums')
        return {'full_payload_verified': outcome == 'success', 'verification': {'files_verified': 8}}
    monkeypatch.setattr(backup_mirror, 'prepare_mirror', forbidden)
    monkeypatch.setattr(backup_mirror, 'execute_preview', forbidden)
    monkeypatch.setattr(backup_mirror, 'restore_verification', verify)
    try:
        window.backup_verify_btn.click()
        assert window.backup_verify_btn.text().startswith('Preparing')
        assert not window.backup_btn.isEnabled() and not window.backup_verify_btn.isEnabled()
        window._on_backup_run()
        window._on_backup_verify()
        _wait_backup(app, window)
        assert calls == [(str(tmp_path), str(tmp_path), True)]
        assert ('Done: full verification' in window.backup_status.text()) == (outcome == 'success')
        assert window.backup_verify_btn.text() == ('Verify' if outcome == 'success' else 'Retry')
        window._backup_state = 'verify'
        window._on_backup_progress({'phase': 'verify', 'files_verified': 4, 'total_files': 8, 'sqlite_databases_verified': 2})
        assert '50.0%' in window.backup_status.text() and 'SQLite: 2' in window.backup_status.text()
        window._on_backup_progress({'phase': 'population', 'entries': 100})
        assert '%' not in window.backup_status.text()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_backup_full_verify_close_requests_safe_cancellation(app, fake_prefs, monkeypatch, tmp_path):
    import threading
    from services import backup_mirror
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    entered, release = threading.Event(), threading.Event()
    def verify(*args, **options):
        entered.set()
        release.wait(5)
        backup_mirror.checkpoint(options['progress'], options['cancelled'], 'population')
        raise AssertionError('Cancelled verification must not report success')
    monkeypatch.setattr(backup_mirror, 'restore_verification', verify)
    try:
        window._on_backup_verify()
        assert entered.wait(2)
        assert not window.close()
        assert window._backup_worker.isRunning()
        assert 'safe checkpoint' in window.backup_status.text()
    finally:
        release.set()
        _wait_backup(app, window)
        assert 'Cancelled' in window.backup_status.text()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_backup_history_reopens_and_refreshes_for_new_destination(app, fake_prefs, monkeypatch, tmp_path):
    from services import backup_mirror
    from visualizers.project_visualizer import QFileDialog
    calls = []
    def status(project, destination):
        calls.append(destination)
        return ({'last_mirror': 1794480000, 'last_full_verify': 1794000000, 'verification_current': False}
                if destination == str(tmp_path) else {})
    monkeypatch.setattr(backup_mirror, 'backup_status', status)
    for iteration in range(2):
        window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
        try:
            text = window.backup_history._labels['Last full verify'].text().replace('\u200b', '')
            assert '(previous mirror)' in text
            assert window.backup_history._labels['Last mirror'].text().replace('\u200b', '') != 'Unknown'
            if iteration:
                monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: str(tmp_path / 'other'))
                window.backup_browse_btn.click()
                _wait_backup(app, window)
                assert window.backup_history._labels['Last mirror'].text().replace('\u200b', '') == 'Unknown'
                assert window.backup_history._labels['Last full verify'].text().replace('\u200b', '') == 'Not verified'
        finally:
            window.close()
            window.deleteLater()
            app.processEvents()
    assert str(tmp_path / 'other') in calls


@pytest.mark.parametrize('operation', ['preview', 'verify'])
def test_backup_retry_restarts_the_same_operation(app, fake_prefs, monkeypatch, tmp_path, operation):
    from services import backup_mirror
    window = _build_project_window(monkeypatch, fake_prefs, tmp_path)
    attempts = []
    def service(*args, **options):
        attempts.append(operation)
        if len(attempts) == 1:
            raise backup_mirror.MirrorError('temporary fixture failure')
        return (_backup_preview(tmp_path) if operation == 'preview' else
                {'full_payload_verified': True, 'verification': {'files_verified': 6}})
    monkeypatch.setattr(backup_mirror, 'prepare_mirror' if operation == 'preview' else 'restore_verification', service)
    button = window.backup_btn if operation == 'preview' else window.backup_verify_btn
    try:
        button.click()
        _wait_backup(app, window)
        assert button.text() == 'Retry'
        button.click()
        _wait_backup(app, window)
        assert attempts == [operation, operation]
        assert button.text() == ('Confirm' if operation == 'preview' else 'Verify')
        if operation == 'preview':
            window.backup_cancel_btn.click()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


# ---------------------------------------------------------------------------
# Tools section: indexing failures go to a log file, not a giant dialog
# ---------------------------------------------------------------------------

def test_write_error_log_creates_timestamped_file_under_outputs_logs(tmp_path):
    from visualizers.project_visualizer import _write_error_log

    log_path = _write_error_log(str(tmp_path), "Indexing failed", "boom\nmore")

    assert log_path is not None
    assert log_path.parent == tmp_path / "outputs" / "logs"
    assert re.fullmatch(r"log-\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}\.txt", log_path.name)
    text = log_path.read_text(encoding="utf-8")
    assert text.startswith("Indexing failed\n")
    assert "boom\nmore" in text


def test_write_error_log_returns_none_when_directory_cannot_be_created(tmp_path):
    from visualizers.project_visualizer import _write_error_log

    blocker = tmp_path / "outputs"
    blocker.write_text("not a directory", encoding="utf-8")

    assert _write_error_log(str(tmp_path), "Indexing failed", "boom") is None


def test_index_failure_writes_log_and_opens_it_without_a_dialog(
    app, fake_prefs, monkeypatch, tmp_path,
):
    import visualizers.project_visualizer as pv

    window = _build_project_window(
        monkeypatch, fake_prefs, tmp_path,
    )
    try:
        opened = []
        dialogs = []
        monkeypatch.setattr(pv.subprocess, "Popen", lambda argv, **k: opened.append(argv))
        monkeypatch.setattr(
            pv.QMessageBox, "critical",
            lambda *a, **k: dialogs.append(a),
        )

        window._finish_index_all("Vocabulary failed:\n\nboom")

        logs = sorted((tmp_path / "outputs" / "logs").glob("log-*.txt"))
        assert len(logs) == 1
        assert "boom" in logs[0].read_text(encoding="utf-8")
        assert opened == [["xdg-open", str(logs[0])]]
        assert dialogs == []
    finally:
        window.close()


def test_index_failure_falls_back_to_dialog_when_log_cannot_be_written(
    app, fake_prefs, monkeypatch, tmp_path,
):
    import visualizers.project_visualizer as pv

    window = _build_project_window(
        monkeypatch, fake_prefs, tmp_path,
    )
    try:
        dialogs = []
        monkeypatch.setattr(pv, "_write_error_log", lambda *a: None)
        monkeypatch.setattr(
            pv.QMessageBox, "critical",
            lambda *a, **k: dialogs.append(a),
        )

        window._finish_index_all("Vocabulary failed:\n\nboom")

        assert len(dialogs) == 1
        assert dialogs[0][1] == "Indexing failed"
        assert "boom" in dialogs[0][2]
    finally:
        window.close()
