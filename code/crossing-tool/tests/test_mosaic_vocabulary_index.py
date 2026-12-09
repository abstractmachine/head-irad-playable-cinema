import json
import subprocess
from pathlib import Path
from datetime import datetime, timezone

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QCoreApplication, QEvent
from PyQt5.QtWidgets import QApplication

from data.media_id import build_shot_id
from data.metadata import save_json_metadata
from data.shotlist import write_shotlist
import services.search as search_mod
import services.vocabulary_index as vocabulary_index_mod
import visualizers.mosaic_visualizer as mosaic_mod
from styles import theme
from data.index import save_atomic_fields, save_vocabulary_fields
from services.derived_vocabulary import build_derived_vocabulary
from services.vocabulary_index import build_vocabulary_index
from visualizers.mosaic_visualizer import (
    MosaicVisualizer,
    SearchWorker,
    ShotTypeFacetWorker,
    ShotTypeWorker,
    VOCABULARY_RENDER_THRESHOLD,
    VocabularyIndexWorker,
    VocabularyWorker,
)


@pytest.fixture(scope="session")
def app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


@pytest.fixture
def fake_prefs(monkeypatch, app):
    existing = set(app.topLevelWidgets())
    store = {}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: store.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: store.__setitem__(key, value))
    yield store
    for window in set(app.topLevelWidgets()) - existing:
        if not sip.isdeleted(window):
            window.close()
            window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_mosaic_close_joins_superseded_child_workers(tmp_path, app, fake_prefs):
    from threading import Event
    from PyQt5.QtCore import QThread

    class PendingWorker(QThread):
        def __init__(self, parent):
            super().__init__(parent)
            self.started_work = Event()

        def run(self):
            self.started_work.set()
            while not self.isInterruptionRequested():
                self.msleep(1)

    window = MosaicVisualizer(str(tmp_path))
    workers = [PendingWorker(window), PendingWorker(window)]
    window._shot_type_worker = workers[-1]
    try:
        for worker in workers:
            worker.start()
            assert worker.started_work.wait(1)
        window.close()
        assert all(not worker.isRunning() for worker in workers)
    finally:
        for worker in workers:
            worker.requestInterruption()
        for worker in workers:
            assert worker.wait(1000)
        window.close()
        window.deleteLater()
        app.processEvents()


def test_mosaic_pending_vocabulary_start_is_cancelled_on_destruction(
    tmp_path, app, fake_prefs, monkeypatch,
):
    started = []
    monkeypatch.setattr(VocabularyWorker, "start", lambda worker: started.append(worker))
    window = MosaicVisualizer(str(tmp_path), initial_field="--all")
    window._start_vocabulary_load()
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert sip.isdeleted(window)
    app.processEvents()
    assert started == []


def _write_annotations(project_path, values):
    return _write_annotation_entries(project_path, [{"shot": {"annotation": {"animals": values}}}])


def _write_annotation_entries(project, entries, *, media=None, media_type="movie"):
    from tool.project_access import enroll, canonical_registry
    from data.resource_locations import annotation_commitment, annotation_destination
    from services.resource_publication import publish_annotation_collection

    enroll(project, approved=True)
    registry = canonical_registry(project)
    media = media or {"filename": "Film.mp4", "media_id": "tmdb_1"}
    metadata = project / f"data/metadata/{media_type}.json"
    metadata.parent.mkdir(parents=True, exist_ok=True)
    metadata.write_text(json.dumps({"media": [media]}))
    for index, entry in enumerate(entries):
        entry["shot"].setdefault("shot_id", build_shot_id(media["media_id"], index * 10, index * 10 + 9))
    commitment = annotation_commitment(project, media["filename"], media_type, registry)
    publish_annotation_collection(project, registry, media["filename"], media_type,
                                  {".annotations.json": json.dumps(entries).encode()},
                                  expected_revision=commitment["revision"] if commitment else 0,
                                  expected_hashes=commitment["artifacts"] if commitment else {}, approved=True)
    return annotation_destination(project, media, media_type)


@pytest.fixture
def registered_vocabulary(tmp_path):
    """Minimal committed read fixtures; no migration, build or generation."""
    import numpy as np
    from data.resource_locations import annotation_context_token
    from data.resource_storage import ResourceStore
    from services import corpus_stats, derived_vocabulary
    from tool.project_access import enroll, canonical_registry

    enroll(tmp_path, approved=True)
    registry = canonical_registry(tmp_path)
    store = ResourceStore(tmp_path, registry, approved=True)
    if registry:
        for media, media_id in (("movie", "tmdb_1"), ("gameplay", "game_fixture")):
            metadata = tmp_path / "data/metadata" / f"{media}.json"
            metadata.parent.mkdir(parents=True, exist_ok=True)
            metadata.write_text(json.dumps({"media": [
                {"media_id": media_id, "filename": "Film.mp4", "title": "Fixture"},
            ]}))
            root = tmp_path / "data/annotations/shots" / media / ("Film" if media == "movie" else media_id)
            root.mkdir(parents=True)
            annotation = root / "Film.annotations.json"
            annotation.write_text("[]")
            embedding = root / "Film.annotations.npy"
            np.save(embedding, np.empty((0, 2), dtype=np.float32))
            from data.resource_locations import find_media
            store.commit_annotation_layout(find_media(tmp_path, media, filename="Film.mp4"), media, "media-first-v1")
    for media in ("movie", "gameplay"):
        source_hash = vocabulary_index_mod._compute_source_hash(str(tmp_path), media, registry=registry)
        canonical = {
            "meta": {"source_hash": source_hash,
                     "canonicalization": vocabulary_index_mod.CANONICALIZATION_VERSION,
                     "total_tokens": 4, "vocabulary_fields": ["animals", "objects"]},
            "fields": {"animals": {"zebra": 2, "horse": {"count": 1, "aliases": ["horses"]}},
                       "objects": {"horse": 1, "wagon": 1}},
        }
        derived = {
            "meta": {"source_hash": source_hash,
                     "normalization": derived_vocabulary.DERIVED_NORMALIZATION_VERSION},
            "fields": {"description": {
                "wagon": {"count": 2, "source_fields": ["description"]},
                "sign": {"count": 2, "source_fields": ["text"]},
            }},
        }
        path = vocabulary_index_mod._vocab_path(str(tmp_path), media)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(canonical))
        derived_vocabulary.derived_vocabulary_path(str(tmp_path), media).write_text(json.dumps(derived))
    stats_path = corpus_stats.corpus_stats_cache_path(str(tmp_path))
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    stats_path.write_text(json.dumps({
        "schema_version": corpus_stats.CORPUS_STATS_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "annotation_context": annotation_context_token(
            str(tmp_path), registry, suffixes=corpus_stats._STATS_ANNOTATION_SUFFIXES),
        "annotations_fingerprint": corpus_stats._annotations_fingerprint(str(tmp_path), registry=registry),
        "stats": {"annotated_shots": 0, "annotated_shot_types": [], "vocabulary_terms": 4},
    }))
    vocabulary_index_mod._vocab_index_cache.clear()
    return tmp_path, registry


@pytest.mark.parametrize("media", ["movie", "gameplay"])
def test_all_fields_loads_validates_and_parses_once(registered_vocabulary, monkeypatch, media):
    from collections import Counter
    from pathlib import Path
    from unittest.mock import Mock
    from data import resource_locations, resource_storage
    from services import derived_vocabulary

    project, registry = registered_vocabulary
    canonical = Mock(wraps=vocabulary_index_mod.load_vocabulary_index)
    derived = Mock(wraps=derived_vocabulary.load_derived_vocabulary)
    enumerate_sources = Mock(wraps=resource_locations.annotation_files)
    authenticate = Mock(wraps=resource_storage.digest)
    select_fields = Mock(wraps=vocabulary_index_mod._vocabulary_items)
    select_derived = Mock(wraps=derived_vocabulary._derived_vocabulary_items)
    resolve_context = Mock(return_value=registry)
    monkeypatch.setattr(vocabulary_index_mod, "load_vocabulary_index", canonical)
    monkeypatch.setattr(derived_vocabulary, "load_derived_vocabulary", derived)
    monkeypatch.setattr(resource_locations, "annotation_files", enumerate_sources)
    monkeypatch.setattr(resource_storage, "digest", authenticate)
    monkeypatch.setattr(vocabulary_index_mod, "_vocabulary_items", select_fields)
    monkeypatch.setattr(derived_vocabulary, "_derived_vocabulary_items", select_derived)
    monkeypatch.setattr("tool.project_access.canonical_registry", resolve_context)
    reads = Counter()
    read_text = Path.read_text

    def read(path, *args, **kwargs):
        if path.parent == project / "data/vocabulary":
            reads[path.name] += 1
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    for request in range(2):
        result = search_mod.vocabulary_from_index("--all", str(project), media, sort="count_alphabetical")
        assert result["items"] == [
            {"value": "wagon", "count": 3}, {"value": "horse", "count": 2},
            {"value": "sign", "count": 2}, {"value": "zebra", "count": 2},
        ]
        assert canonical.call_count == derived.call_count == request + 1
        assert enumerate_sources.call_count == authenticate.call_count == 0
        assert resolve_context.call_count == request + 1
    assert reads == {f"vocabulary-{media}.json": 1, f"vocabulary-{media}-derived.json": 2}
    assert all(call.args[2] == "unsorted" for call in select_fields.call_args_list)
    assert all(call.args[1] == "unsorted" for call in select_derived.call_args_list)


def test_project_consumes_cached_statistics_without_source_access(registered_vocabulary, monkeypatch):
    from unittest.mock import Mock
    from data import resource_locations, resource_storage
    from services import corpus_stats

    project, registry = registered_vocabulary
    enumerate_sources = Mock(wraps=resource_locations.annotation_files)
    authenticate = Mock(wraps=resource_storage.digest)
    canonical = Mock(wraps=vocabulary_index_mod.load_vocabulary_index)
    context_token = Mock(wraps=resource_locations.annotation_context_token)
    monkeypatch.setattr(resource_locations, "annotation_files", enumerate_sources)
    monkeypatch.setattr(resource_storage, "digest", authenticate)
    monkeypatch.setattr(resource_locations, "annotation_context_token", context_token)
    monkeypatch.setattr(corpus_stats, "load_vocabulary_index", canonical)
    columns = corpus_stats.get_cached_project_columns(str(project), registry=registry)
    assert [(column.count, column.state) for column in columns] == [(0, "ready"), (4, "ready")]
    enumerate_sources.assert_not_called()
    authenticate.assert_not_called()
    canonical.assert_called_once()
    assert context_token.call_count == 2  # All-media stats identity + movie vocabulary identity.


@pytest.mark.parametrize("change", ["annotation", "embedding", "missing", "collection-revision"])
def test_out_of_band_sources_are_not_consumed_by_indexes(registered_vocabulary, change):
    import sqlite3
    from data import resource_locations
    from services import corpus_stats

    project, registry = registered_vocabulary
    assert search_mod.vocabulary_from_index("--all", str(project), registry=registry)["status"] == "ready"
    path = project / "data/annotations/shots/movie/Film/Film.annotations.json"
    if change == "annotation":
        path.write_text("[ ]")  # Out-of-band byte change without a registry revision.
    elif change == "embedding":
        path.with_suffix(".npy").write_bytes(b"tampered")
    elif change == "missing":
        path.unlink()
    elif change == "collection-revision":
        with sqlite3.connect(registry) as db:
            db.execute("UPDATE annotation_layouts SET revision=2 WHERE media_type='movie'")
    assert search_mod.vocabulary_from_index("--all", str(project), registry=registry)["status"] == "ready"
    assert search_mod.vocabulary_from_index("--all", str(project), "gameplay", registry=registry)["status"] == "ready"
    assert corpus_stats.get_corpus_stats_state(str(project), registry=registry)["state"] == "ready"
    if change != "collection-revision":
        with pytest.raises((ValueError, FileNotFoundError)):
            list(resource_locations.annotation_collections(str(project), "movie", registry=registry))


def test_loaded_term_selection_preserves_provenance_and_legacy_counts(registered_vocabulary):
    from services.derived_vocabulary import get_derived_vocabulary
    from services.vocabulary_index import get_vocabulary

    project, registry = registered_vocabulary
    result = search_mod.vocabulary_from_index("text", str(project), registry=registry)
    assert result["items"] == get_derived_vocabulary(str(project), source_field="text", registry=registry)
    assert result["items"][0]["provenance"] == {"count": 2, "source_fields": ["text"]}
    result = search_mod.vocabulary_from_index("animals", str(project), registry=registry)
    assert result["items"] == get_vocabulary("animals", str(project), registry=registry)
    assert search_mod.vocabulary_from_index("animals", str(project), show_count=False, registry=registry)["items"] == ["horse", "zebra"]
    assert search_mod.vocabulary_from_index("absent", str(project), registry=registry) == {"status": "field_missing"}


@pytest.mark.parametrize("family", ["all", "canonical", "derived"])
@pytest.mark.parametrize("sort", ["alphabetical", "count", "count_alphabetical"])
def test_aggregate_order_matches_previous_field_merge(registered_vocabulary, family, sort):
    from services.derived_vocabulary import get_derived_vocabulary
    from services.vocabulary_index import get_vocabulary

    project, registry = registered_vocabulary
    canonical_counts = {}
    for field in ("animals", "objects"):
        for item in get_vocabulary(field, str(project), sort="count", registry=registry):
            canonical_counts[item["value"]] = canonical_counts.get(item["value"], 0) + item["count"]
    canonical = [{"value": value, "count": count} for value, count in canonical_counts.items()]
    derived = get_derived_vocabulary(str(project), sort=sort, registry=registry)
    normalize = str.lower if family == "canonical" else str.casefold
    key = (lambda item: normalize(item["value"])) if sort == "alphabetical" else (
        (lambda item: -item["count"]) if sort == "count" else
        (lambda item: (-item["count"], normalize(item["value"]))))
    canonical.sort(key=key)
    if family == "all":
        counts = {}
        for item in canonical + derived:
            counts[item["value"]] = counts.get(item["value"], 0) + item["count"]
        expected = [{"value": value, "count": count} for value, count in counts.items()]
    else:
        expected = canonical if family == "canonical" else derived
    expected.sort(key=key)
    assert search_mod.vocabulary_from_index("--all", str(project), family=family,
                                           sort=sort, registry=registry)["items"] == expected


@pytest.mark.parametrize("family", ["canonical", "derived"])
def test_direct_freshness_check_does_not_enumerate_sources(registered_vocabulary, monkeypatch, family):
    from unittest.mock import Mock
    from data import resource_locations
    from services.derived_vocabulary import derived_vocabulary_is_stale

    project, registry = registered_vocabulary
    enumeration = Mock(wraps=resource_locations.annotation_files)
    monkeypatch.setattr(resource_locations, "annotation_files", enumeration)
    check = vocabulary_index_mod.vocabulary_cache_is_stale if family == "canonical" else derived_vocabulary_is_stale
    assert not check(str(project), registry=registry)
    enumeration.assert_not_called()


@pytest.mark.parametrize("family, change", [
    ("canonical", "version"), ("canonical", "source"), ("canonical", "missing"),
    ("derived", "version"), ("derived", "source"), ("derived", "missing"),
])
def test_invalid_index_state_remains_explicit(registered_vocabulary, family, change):
    from services import derived_vocabulary

    project, registry = registered_vocabulary
    path = (vocabulary_index_mod._vocab_path(str(project), "movie") if family == "canonical"
            else derived_vocabulary.derived_vocabulary_path(str(project)))
    if change == "missing":
        path.unlink()
    else:
        data = json.loads(path.read_text())
        key = "source_hash" if change == "source" else (
            "canonicalization" if family == "canonical" else "normalization")
        data["meta"][key] = "obsolete"
        path.write_text(json.dumps(data))
    expected = "missing" if change == "missing" else "stale"
    assert search_mod.vocabulary_from_index("--all", str(project), registry=registry) == {"status": expected}


def test_index_consumption_never_opens_or_stats_source_payloads(registered_vocabulary, monkeypatch):
    from data import resource_locations, resource_storage
    from services import corpus_stats, derived_vocabulary
    from unittest.mock import Mock

    project, registry = registered_vocabulary
    original_open, original_stat = Path.open, Path.stat

    def opened(path, *args, **kwargs):
        assert not path.is_relative_to(project / "data/annotations")
        return original_open(path, *args, **kwargs)

    def stated(path, *args, **kwargs):
        assert not path.is_relative_to(project / "data/annotations")
        return original_stat(path, *args, **kwargs)

    forbidden = Mock(side_effect=AssertionError("Index read traversed or authenticated sources"))
    monkeypatch.setattr(Path, "open", opened)
    monkeypatch.setattr(Path, "stat", stated)
    monkeypatch.setattr(resource_locations, "annotation_files", forbidden)
    monkeypatch.setattr(resource_storage, "digest", forbidden)
    monkeypatch.setattr(vocabulary_index_mod, "build_vocabulary_index", forbidden)
    monkeypatch.setattr(derived_vocabulary, "build_derived_vocabulary", forbidden)
    monkeypatch.setattr(corpus_stats, "get_corpus_stats", forbidden)
    for sort in ("alphabetical", "count"):
        assert search_mod.vocabulary_from_index("--all", str(project), sort=sort, registry=registry)["status"] == "ready"
        assert search_mod.vocabulary_from_index("text", str(project), sort=sort, registry=registry)["status"] == "ready"
    assert corpus_stats.get_corpus_stats_state(str(project), registry=registry)["state"] == "ready"
    assert corpus_stats.load_cached_corpus_stats(str(project), registry=registry)["vocabulary_terms"] == 4
    forbidden.assert_not_called()


@pytest.mark.parametrize("change", ["source", "add", "unannotated", "remove"])
def test_committed_source_dependencies_invalidate_scoped_indexes(registered_vocabulary, change):
    import sqlite3
    from services import corpus_stats

    project, registry = registered_vocabulary
    with sqlite3.connect(registry) as database:
        if change == "source":
            artifacts = json.loads(database.execute("SELECT artifacts FROM annotation_layouts WHERE media_type='movie'").fetchone()[0])
            artifacts[".annotations.json"] = "1" * 64
            database.execute("UPDATE annotation_layouts SET artifacts=?,revision=revision+1 WHERE media_type='movie'", (json.dumps(artifacts),))
        elif change in ("add", "unannotated"):
            path = project / "data/metadata/movie.json"
            metadata = json.loads(path.read_text())
            metadata["media"].append({"media_id": "tmdb_2", "filename": "New.mp4"})
            path.write_text(json.dumps(metadata))
            if change == "add":
                database.execute("INSERT INTO annotation_layouts VALUES(?,?,?,?,?,?)",
                                 ("movie", "tmdb_2", "New.mp4", "media-first-v1", 1,
                                  json.dumps({".annotations.json": "2" * 64})))
        else:
            (project / "data/metadata/movie.json").write_text('{"media":[]}')
    expected = "ready" if change == "unannotated" else "stale"
    assert search_mod.vocabulary_from_index("--all", str(project), registry=registry)["status"] == expected
    assert search_mod.vocabulary_from_index("--all", str(project), "gameplay", registry=registry)["status"] == "ready"
    assert corpus_stats.get_corpus_stats_state(str(project), registry=registry)["state"] == "stale"
    shots, vocabulary = corpus_stats.get_cached_project_columns(project, registry=registry)
    assert shots.state == vocabulary.state == expected


def test_embedding_inventory_is_a_statistics_dependency_only(registered_vocabulary):
    import sqlite3
    from services import corpus_stats

    project, registry = registered_vocabulary
    with sqlite3.connect(registry) as database:
        artifacts = json.loads(database.execute("SELECT artifacts FROM annotation_layouts WHERE media_type='movie'").fetchone()[0])
        artifacts[".annotations.npy"] = "3" * 64
        database.execute("UPDATE annotation_layouts SET revision=revision+1,artifacts=? WHERE media_type='movie'", (json.dumps(artifacts),))
    assert search_mod.vocabulary_from_index("--all", str(project), registry=registry)["status"] == "ready"
    assert corpus_stats.get_corpus_stats_state(str(project), registry=registry)["state"] == "stale"






def test_statistics_publication_is_clean_and_rejects_dependency_races(registered_vocabulary, monkeypatch):
    import sqlite3
    from services import corpus_stats

    project, registry = registered_vocabulary
    path = corpus_stats.corpus_stats_cache_path(project)
    stats = json.loads(path.read_text())["stats"]
    monkeypatch.setattr(corpus_stats, "get_corpus_stats", lambda *args, **kwargs: stats)
    corpus_stats.refresh_corpus_stats_cache(project, registry=registry)
    assert corpus_stats.get_corpus_stats_state(project, registry=registry) == {"state": "ready", "stats": stats}
    before = path.read_bytes()

    def racing_stats(*args, **kwargs):
        with sqlite3.connect(registry) as database:
            artifacts = json.loads(database.execute("SELECT artifacts FROM annotation_layouts WHERE media_type='movie'").fetchone()[0])
            artifacts[".annotations.json"] = "4" * 64
            database.execute("UPDATE annotation_layouts SET artifacts=?, revision=revision+1 WHERE media_type='movie'", (json.dumps(artifacts),))
        return stats

    monkeypatch.setattr(corpus_stats, "get_corpus_stats", racing_stats)
    with pytest.raises(ValueError, match="dependencies changed"):
        corpus_stats.refresh_corpus_stats_cache(project, registry=registry)
    assert path.read_bytes() == before
    assert corpus_stats.get_corpus_stats_state(project, registry=registry)["state"] == "stale"


@pytest.mark.parametrize("dependency", ["silhouettes", "vocabulary", "engravings"])
def test_project_columns_ignore_unrelated_index_rebuilds(registered_vocabulary, monkeypatch, dependency):
    from services import corpus_stats, illustration_index

    project, registry = registered_vocabulary
    stats = json.loads(corpus_stats.corpus_stats_cache_path(project).read_text())["stats"]
    if dependency == "vocabulary":
        build_vocabulary_index(project, registry=registry, force=True)
    monkeypatch.setattr(corpus_stats, "get_corpus_stats", lambda *args, **kwargs: stats)
    corpus_stats.refresh_corpus_stats_cache(project, registry=registry)
    before = corpus_stats.get_cached_project_columns(project, registry=registry)
    if dependency == "vocabulary":
        build_vocabulary_index(project, registry=registry, force=True)
    else:
        illustration_index.rebuild_index(project, dependency, "movie", registry=registry)

    def forbidden(*args, **kwargs):
        pytest.fail("Ordinary statistics consumption must not traverse or authenticate source payloads")

    monkeypatch.setattr(corpus_stats, "get_corpus_stats", forbidden)
    monkeypatch.setattr("data.resource_locations.annotation_files", forbidden)
    monkeypatch.setattr("data.resource_locations.resolve_annotation", forbidden)
    after = corpus_stats.get_cached_project_columns(project, registry=registry)
    assert [(c.state, c.count, c.datavis) for c in after] == [
        (c.state, c.count, c.datavis) for c in before
    ]
    assert all(c.state == "ready" for c in after)
    result = corpus_stats.get_corpus_stats_state(project, registry=registry)
    assert result["state"] == ("ready" if dependency == "engravings" else "stale")
    if result["state"] == "stale":
        assert any(item["dependency"].startswith(dependency) for item in result["dependency_changes"])


@pytest.mark.parametrize("suffix", [".annotations.json", ".annotations.npy"])
def test_project_shots_follow_only_committed_json(registered_vocabulary, monkeypatch, suffix):
    import sqlite3
    from services import corpus_stats

    project, registry = registered_vocabulary
    stats = json.loads(corpus_stats.corpus_stats_cache_path(project).read_text())["stats"]
    monkeypatch.setattr(corpus_stats, "get_corpus_stats", lambda *args, **kwargs: stats)
    corpus_stats.refresh_corpus_stats_cache(project, registry=registry)
    with sqlite3.connect(registry) as database:
        artifacts = json.loads(database.execute("SELECT artifacts FROM annotation_layouts WHERE media_type='movie'").fetchone()[0])
        artifacts[suffix] = "7" * 64
        database.execute("UPDATE annotation_layouts SET artifacts=?,revision=revision+1 WHERE media_type='movie'", (json.dumps(artifacts),))

    result = corpus_stats.get_corpus_stats_state(project, registry=registry)
    assert result["state"] == "stale"
    assert [item["dependency"] for item in result["dependency_changes"]] == ["annotation_context"]
    shots, vocabulary = corpus_stats.get_cached_project_columns(project, registry=registry)
    if suffix == ".annotations.json":
        assert shots.state == vocabulary.state == "stale"
        assert shots.count is vocabulary.count is None
        scoped = corpus_stats.get_corpus_stats_state(project, registry=registry, shots_only=True)
        assert shots.message == scoped["message"]
        assert "annotation_context" in shots.message
        assert vocabulary.reason == "vocabulary_index_stale"
    else:
        assert shots.state == vocabulary.state == "ready"


def test_old_statistics_diagnostics_do_not_invent_dependency_history(registered_vocabulary):
    from services import corpus_stats, illustration_index

    project, registry = registered_vocabulary
    assert corpus_stats.get_corpus_stats_state(project, registry=registry)["state"] == "ready"
    illustration_index.invalidate_index(project, "silhouettes", "movie")
    result = corpus_stats.get_corpus_stats_state(project, registry=registry)
    assert result["state"] == "stale"
    assert result["dependency_changes"] == []
    assert "historical component values are unavailable" in result["message"]
    assert all(c.state == "ready" for c in corpus_stats.get_cached_project_columns(project, registry=registry))


def test_project_vocabulary_does_not_require_statistics_snapshot(registered_vocabulary):
    from services import corpus_stats

    project, registry = registered_vocabulary
    corpus_stats.corpus_stats_cache_path(project).unlink()
    shots, vocabulary = corpus_stats.get_cached_project_columns(project, registry=registry)
    assert shots.state == "unavailable"
    assert vocabulary.state == "ready"
    assert vocabulary.count == 4


@pytest.mark.parametrize("family", ["canonical", "derived"])
def test_vocabulary_publication_rechecks_source_dependencies(registered_vocabulary, monkeypatch, family):
    from services import derived_vocabulary
    from unittest.mock import Mock

    project, registry = registered_vocabulary
    source = vocabulary_index_mod._compute_source_hash(project, "movie", registry=registry)
    module = vocabulary_index_mod if family == "canonical" else derived_vocabulary
    path = (vocabulary_index_mod._vocab_path(project, "movie") if family == "canonical"
            else derived_vocabulary.derived_vocabulary_path(project))
    before = path.read_bytes()
    monkeypatch.setattr(module, "_compute_source_hash", Mock(side_effect=[source, "changed"]))
    build = module.build_vocabulary_index if family == "canonical" else module.build_derived_vocabulary
    with pytest.raises(ValueError, match="dependencies changed"):
        build(project, force=True, registry=registry)
    assert path.read_bytes() == before




def test_registered_index_changes_and_project_isolation(registered_vocabulary, tmp_path):
    from services.derived_vocabulary import derived_vocabulary_path

    project, registry = registered_vocabulary
    path = vocabulary_index_mod._vocab_path(str(project), "movie")
    assert search_mod.vocabulary_from_index("animals", str(project), registry=registry)["status"] == "ready"
    data = json.loads(path.read_text())
    data["fields"]["animals"] = {"wolf": 5}
    path.write_text(json.dumps(data))
    assert search_mod.vocabulary_from_index("animals", str(project), registry=registry)["items"] == [{"value": "wolf", "count": 5}]
    other = tmp_path / "other"
    other.mkdir()
    other_index = vocabulary_index_mod._vocab_path(str(other), "movie")
    other_index.parent.mkdir(parents=True)
    other_index.write_text(path.read_text())
    assert search_mod.vocabulary_from_index("animals", str(other), registry=registry) == {"status": "stale"}
    derived_vocabulary_path(str(project)).write_text("{invalid")
    assert search_mod.vocabulary_from_index("--all", str(project), registry=registry) == {"status": "stale"}


def test_tooltip_uses_the_canonical_tooltip_pair():
    """Tooltips are chrome: browser-canvas grey with muted text.

    This previously asserted the primary white TEXT token, which shipped
    white-on-yellow and was illegible.
    """
    tooltip_rule = theme._STYLESHEET.split("QToolTip {", 1)[1].split("}", 1)[0]

    assert f"background-color: {theme.TOOLTIP_BG};" in tooltip_rule
    assert f"color: {theme.TOOLTIP_TEXT};" in tooltip_rule
    assert f"color: {theme.TEXT};" not in tooltip_rule
    assert theme.TOOLTIP_BG == theme.CANVAS_BG


def test_index_only_vocabulary_reports_missing_without_raw_scan(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "data.resource_locations.annotation_files",
        lambda *args, **kwargs: pytest.fail("raw annotation fallback was used"),
    )

    result = search_mod.vocabulary_from_index("animals", str(tmp_path), "movie")

    assert result == {"status": "missing"}


def test_index_only_vocabulary_reports_stale_without_raw_scan(tmp_path, monkeypatch):
    save_vocabulary_fields(str(tmp_path), ["animals"])
    annotation_path = _write_annotations(tmp_path, ["horse"])
    build_vocabulary_index(str(tmp_path), "movie")
    _write_annotations(tmp_path, ["horse", "wolf"])
    monkeypatch.setattr(
        "data.metadata.get_metadata",
        lambda *args, **kwargs: pytest.fail("raw annotation fallback was used"),
    )

    result = search_mod.vocabulary_from_index("animals", str(tmp_path), "movie")

    assert result == {"status": "stale"}


def test_index_only_all_field_merges_indexed_vocabulary(tmp_path, monkeypatch):
    save_vocabulary_fields(str(tmp_path), ['animals', 'objects'])
    _write_annotation_entries(tmp_path, [{'shot': {'annotation': {'animals': ['horse'], 'objects': ['horse', 'saddle']}}}])
    build_vocabulary_index(str(tmp_path), 'movie')
    monkeypatch.setattr('data.resource_locations.annotation_files', lambda *args, **kwargs: pytest.fail('raw annotation fallback was used'))
    result = search_mod.vocabulary_from_index('--all', str(tmp_path), 'movie', sort='count', family='canonical')
    assert result == {'status': 'ready', 'items': [{'value': 'horse', 'count': 2}, {'value': 'saddle', 'count': 1}]}


def test_index_only_vocabulary_includes_configured_atomic_fields(tmp_path):
    save_vocabulary_fields(str(tmp_path), ['animals'])
    save_atomic_fields(str(tmp_path), ['action'])
    _write_annotation_entries(tmp_path, [{'shot': {'annotation': {'action': ['勇禁']}}}])
    build_vocabulary_index(str(tmp_path), 'movie')
    result = search_mod.vocabulary_from_index('action', str(tmp_path), 'movie')
    assert result == {'status': 'ready', 'items': [{'value': '勇禁', 'count': 1}]}


def test_index_only_all_field_merges_canonical_and_derived_vocabulary(tmp_path):
    save_vocabulary_fields(str(tmp_path), ['animals'])
    _write_annotation_entries(tmp_path, [{'shot': {'annotation': {'animals': ['horse'], 'description': 'Two wagons pass.'}}}, {'shot': {'annotation': {'description': 'A wagon waits.', 'text': 'Zealand poster.'}}}, {'shot': {'annotation': {'text': 'Zealand sign.'}}}])
    build_vocabulary_index(str(tmp_path), 'movie')
    build_derived_vocabulary(str(tmp_path), 'movie')
    result = search_mod.vocabulary_from_index('--all', str(tmp_path), 'movie', sort='count')
    assert result == {'status': 'ready', 'items': [{'value': 'wagon', 'count': 2}, {'value': 'zealand', 'count': 2}, {'value': 'horse', 'count': 1}]}


def test_index_only_count_alphabetical_sorts_equal_counts_by_value(tmp_path):
    save_vocabulary_fields(str(tmp_path), ['animals'])
    _write_annotation_entries(tmp_path, [{'shot': {'annotation': {'animals': ['zebra'], 'description': 'A wagon waits.'}}}, {'shot': {'annotation': {'animals': ['zebra'], 'description': 'The wagon passes.'}}}])
    build_vocabulary_index(str(tmp_path), 'movie')
    build_derived_vocabulary(str(tmp_path), 'movie')
    result = search_mod.vocabulary_from_index('--all', str(tmp_path), 'movie', sort='count_alphabetical')
    assert result['items'] == [{'value': 'wagon', 'count': 2}, {'value': 'zebra', 'count': 2}]


def test_vocabulary_worker_rejects_scoped_live_reconstruction(tmp_path, monkeypatch):
    monkeypatch.setattr(
        search_mod,
        "vocabulary_from_index",
        lambda **kwargs: {"status": "ready", "items": [{"value": "horse", "count": 2}]},
    )
    results = []
    worker = VocabularyWorker("animals", "Film.mp4", str(tmp_path), "movie")
    worker.result_ready.connect(results.append)

    worker.run()

    assert results == [{"status": "scope_unsupported"}]


def test_vocabulary_worker_prepares_large_result_navigation(tmp_path, monkeypatch):
    items = [
        {"value": f"apple {index}", "count": index}
        for index in range(VOCABULARY_RENDER_THRESHOLD)
    ] + [{"value": "zebra", "count": 1}]
    monkeypatch.setattr(
        search_mod,
        "vocabulary_from_index",
        lambda **kwargs: {"status": "ready", "items": items},
    )
    results = []
    worker = VocabularyWorker("objects", None, str(tmp_path), "movie")
    worker.result_ready.connect(results.append)

    worker.run()

    result = results[0]
    assert result["is_large"] is True
    assert result["initials"] == ["a", "z"]
    assert result["selected_prefix"] == "--all"
    assert len(result["items"]) == VOCABULARY_RENDER_THRESHOLD + 1


def test_vocabulary_worker_prepares_requested_prefix(tmp_path, monkeypatch):
    items = [
        {"value": "apple", "count": 2},
        {"value": "zebra", "count": 1},
    ]
    monkeypatch.setattr(
        search_mod,
        "vocabulary_from_index",
        lambda **kwargs: {"status": "ready", "items": items},
    )
    results = []
    worker = VocabularyWorker("objects", None, str(tmp_path), "movie", prefix="z")
    worker.result_ready.connect(results.append)

    worker.run()

    assert results[0]["items"] == [{"value": "zebra", "count": 1}]
    assert results[0]["selected_prefix"] == "z"


@pytest.mark.parametrize(
    "sort", ["count", "alphabetical", "count_alphabetical"],
)
def test_vocabulary_worker_passes_requested_sort(tmp_path, monkeypatch, sort):
    calls = []
    monkeypatch.setattr(
        search_mod,
        "vocabulary_from_index",
        lambda **kwargs: calls.append(kwargs) or {"status": "ready", "items": []},
    )
    results = []
    worker = VocabularyWorker("objects", None, str(tmp_path), sort=sort)
    worker.result_ready.connect(results.append)

    worker.run()

    assert calls[0]["sort"] == sort


def test_vocabulary_worker_uses_selected_field_for_family_routing(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        search_mod,
        "vocabulary_from_index",
        lambda **kwargs: calls.append(kwargs) or {"status": "ready", "items": []},
    )
    worker = VocabularyWorker("description", None, str(tmp_path))

    worker.run()

    assert calls == [{
        "field": "description", "show_count": True, "project_path": str(tmp_path),
        "media_type": "movie", "sort": "count",
    }]


def test_rebuild_worker_invokes_existing_cli_command(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "Saved: vocabulary_movie.json\n", "")

    monkeypatch.setattr(mosaic_mod.subprocess, "run", fake_run)
    outputs = []
    worker = VocabularyIndexWorker("movie")
    worker.finished_signal.connect(outputs.append)

    worker.run()

    command, kwargs = calls[0]
    assert command == [
        mosaic_mod.sys.executable,
        str(mosaic_mod._CLI_PATH),
        "index",
        "vocabulary",
        "--media",
        "movie",
        "--family",
        "canonical",
        "--force",
    ]
    assert kwargs == {"capture_output": True, "text": True, "check": False}
    assert outputs == ["Saved: vocabulary_movie.json"]


def test_rebuild_worker_can_target_derived_vocabulary(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mosaic_mod.subprocess,
        "run",
        lambda command, **kwargs: calls.append(command) or subprocess.CompletedProcess(
            command, 0, "", ""
        ),
    )
    worker = VocabularyIndexWorker("gameplay", "derived")

    worker.run()

    assert calls[0][-5:] == ["--media", "gameplay", "--family", "derived", "--force"]


def test_mosaic_uses_annotation_field_for_derived_vocabulary(tmp_path, app, fake_prefs, monkeypatch):
    window = MosaicVisualizer(str(tmp_path))
    requested = []
    monkeypatch.setattr(
        window,
        "_start_vocabulary_load",
        lambda prefix=None, **_kwargs: requested.append(prefix),
    )

    window.field_combo.setCurrentIndex(window.field_combo.findData("description"))

    assert not hasattr(window, "vocab_family_combo")
    assert window.field_combo.currentData() == "description"
    assert requested == [None]
    window.close()


def test_mosaic_select_field_uses_the_normal_field_combo_path(
    tmp_path, app, fake_prefs, monkeypatch,
):
    window = MosaicVisualizer(str(tmp_path))
    requested = []
    monkeypatch.setattr(
        window,
        "_start_vocabulary_load",
        lambda prefix=None, **_kwargs: requested.append(prefix),
    )
    try:
        assert window.select_field("wearing") is True
        assert window.field_combo.currentData() == "wearing"
        assert window._initial_vocab_load_started is True
        assert requested == [None]

        assert window.select_field("not-a-configured-field") is False
        assert requested == [None]

        assert window.select_field("project-only", preserve_missing=True) is True
        assert window.field_combo.currentData() == "project-only"
        assert requested == [None, None]
    finally:
        window.close()


def test_mosaic_inspector_shows_stale_and_rebuild_busy_states(
    tmp_path, monkeypatch, app, fake_prefs
):
    monkeypatch.setattr(VocabularyIndexWorker, "start", lambda self: None)
    window = MosaicVisualizer(str(tmp_path))

    window._on_vocab_result({"status": "stale"})
    assert window.vocab_table._rows[0].text() == (
        "Vocabulary index is stale. Rebuild it to continue."
    )
    assert window.vocab_rebuild_btn.isEnabled()

    window._on_vocab_rebuild()
    assert not window.vocab_rebuild_btn.isEnabled()
    assert window.vocab_rebuild_btn.text() == "Rebuilding..."
    assert window.vocab_table._rows[0].text() == "Rebuilding vocabulary index..."

    window._on_vocab_rebuild_error("command failed")
    assert window.vocab_rebuild_btn.isEnabled()
    assert window.vocab_rebuild_btn.text() == "Rebuild Vocabulary"
    assert window.vocab_table._rows[0].text() == "Rebuild failed: command failed"

    window._on_vocab_result({"status": "ready", "items": []})
    assert not window.vocab_rebuild_btn.isEnabled()
    window.close()


def test_large_vocabulary_uses_navigation_and_incremental_population(
    tmp_path, app, fake_prefs, monkeypatch
):
    from time import perf_counter

    monkeypatch.setattr(MosaicVisualizer, "_request_shot_type_load", lambda self: None)
    monkeypatch.setattr(VocabularyWorker, "start", lambda self: None)
    window = MosaicVisualizer(str(tmp_path), initial_field="--all")
    window.show()
    app.processEvents()
    items = [
        {"value": f"item {index}", "count": index}
        for index in range(8400)
    ]
    row_class = mosaic_mod._VocabRow
    constructed = []

    def create_row(*args):
        assert not window.vocab_table._layout.isEnabled()
        constructed.append(args[0])
        return row_class(*args)

    monkeypatch.setattr(mosaic_mod, "_VocabRow", create_row)
    window._vocab_loading_bar.start()
    window._vocab_loading_timer.start()

    start = perf_counter()
    window._on_vocab_result({
        "status": "ready",
        "items": items,
        "total": len(items),
        "initials": ["i"],
        "selected_prefix": "--all",
        "is_large": True,
    })

    assert window.vocab_nav_combo.isVisibleTo(window)
    assert window.vocab_nav_combo.itemData(0) == "--all"
    assert window.vocab_nav_combo.itemData(1) == "i"
    assert window.vocab_table._rows == []
    assert window.vocab_table.isHidden()
    assert not window.vocab_table.updatesEnabled()
    assert not window.vocab_table._layout.isEnabled()
    assert window._vocab_loading_bar._active is True

    window.vocab_table._population_timer.stop()
    window.vocab_table._append_batch()
    assert len(window.vocab_table._rows) == 40
    assert not window.vocab_table._layout.isEnabled()
    assert window._vocab_loading_bar._active
    while window.vocab_table._population_timer.isActive():
        app.processEvents()
    app.processEvents()

    assert len(window.vocab_table._rows) == len(items)
    assert len(constructed) == len(items)
    assert perf_counter() - start < 10
    assert not window.vocab_table.isHidden()
    assert window.vocab_table.updatesEnabled()
    assert window.vocab_table._layout.isEnabled()
    assert window._vocab_loading_bar._active is False
    window.close()


@pytest.mark.parametrize("replacement", ["clear", "message", "items"])
def test_vocabulary_cancellation_restores_layout_and_discards_partial_rows(
    app, replacement,
):
    table = mosaic_mod.VocabularyTable()
    try:
        table.set_items([{"value": "old", "count": 1}] * 100, incremental=True)
        table._population_timer.stop()
        table._append_batch()
        assert len(table._rows) == 40
        if replacement == "clear":
            table.clear()
        elif replacement == "message":
            table.set_message("Missing index")
        else:
            table.set_items([{"value": "new", "count": 2}])
        assert not table._population_timer.isActive()
        assert table._layout.isEnabled()
        assert table.updatesEnabled()
        assert not table.isHidden()
        assert len(table._rows) == (0 if replacement == "clear" else 1)
        app.processEvents()
        assert len(table._rows) == (0 if replacement == "clear" else 1)
    finally:
        table.close()
        table.deleteLater()


@pytest.mark.parametrize("shot_type", [None, "diegetic"])
def test_mosaic_reopen_uses_defaults_but_raise_keeps_completed_state(
    tmp_path, app, fake_prefs, monkeypatch, shot_type,
):
    from visualizers._window_helpers import raise_existing_window

    workers = []
    monkeypatch.setattr(VocabularyWorker, "start", lambda worker: workers.append(worker))
    monkeypatch.setattr(MosaicVisualizer, "_request_shot_type_load", lambda window: None)
    window = MosaicVisualizer(str(tmp_path), shot_type=shot_type, initial_field="wearing")
    window._shot_types_loaded = True
    window._initial_shot_type_load_started = True
    if shot_type:
        window.shot_type_combo.addItem(shot_type, shot_type)
        window.shot_type_combo.blockSignals(True)
        window.shot_type_combo.setCurrentIndex(1)
        window.shot_type_combo.blockSignals(False)
        monkeypatch.setattr(window, "_request_shot_type_facets", lambda *_args: None)
    window.show()
    app.processEvents()
    window.query_input.setText("retained selection")
    old_request = window._vocab_request_id
    assert window._vocab_loading_timer.isActive()
    window.close()
    assert not window._vocab_loading_timer.isActive()
    assert not window.vocab_table._population_timer.isActive()
    window.show()
    app.processEvents()
    assert window._selected_shot_type() is None
    assert window.media_type == "movie"
    assert window.movie_combo.currentData() is None
    assert window.field_combo.currentData() is None
    assert window.query_input.text() == "retained selection"
    assert window._vocab_request_id > old_request
    assert not window._vocab_loading_bar._active
    window.select_field("wearing")
    window._on_vocab_result({"status": "ready", "items": [{"value": "hat", "count": 1}]}, old_request)
    assert not window.vocab_table._rows
    window._on_vocab_result({"status": "ready", "items": [{"value": "coat", "count": 2}]}, window._vocab_request_id)
    assert len(window.vocab_table._rows) == 1
    assert not window._vocab_loading_timer.isActive()
    completed_request = window._vocab_request_id
    assert raise_existing_window("mosaic")
    app.processEvents()
    assert window._vocab_request_id == completed_request
    window.close()
    window.show()
    app.processEvents()
    assert window.vocab_table._rows == []
    assert window.field_combo.currentData() is None
    assert window._vocab_request_id > completed_request
    window.close()


def test_small_vocabulary_keeps_all_and_letter_navigation(tmp_path, app, fake_prefs):
    window = MosaicVisualizer(str(tmp_path))

    window._on_vocab_result({
        "status": "ready",
        "items": [
            {"value": "apple", "count": 2},
            {"value": "zebra", "count": 1},
        ],
        "total": 2,
        "initials": ["a", "z"],
        "selected_prefix": "--all",
        "is_large": False,
    })

    assert window.vocab_nav_combo.isVisibleTo(window)
    assert [
        window.vocab_nav_combo.itemData(index)
        for index in range(window.vocab_nav_combo.count())
    ] == ["--all", "a", "z"]
    assert window.vocab_nav_combo.currentData() == "--all"
    assert len(window.vocab_table._rows) == 2
    window.close()


def test_all_annotation_field_starts_vocabulary_worker(tmp_path, monkeypatch, app, fake_prefs):
    window = MosaicVisualizer(str(tmp_path))
    requested = []
    monkeypatch.setattr(
        window,
        "_start_vocabulary_load",
        lambda prefix=None, **_kwargs: requested.append(prefix),
    )
    window.field_combo.setCurrentIndex(window.field_combo.findData("--all"))

    assert requested == [None]
    window.close()


def test_annotation_field_change_resets_vocabulary_navigation_to_all(
    tmp_path, monkeypatch, app, fake_prefs
):
    window = MosaicVisualizer(str(tmp_path))
    window.vocab_nav_combo.blockSignals(True)
    window.vocab_nav_combo.addItem("a", "a")
    window.vocab_nav_combo.setCurrentIndex(0)
    window.vocab_nav_combo.blockSignals(False)
    window.vocab_table.set_items([{"value": "apple", "count": 1}])
    requested = []
    monkeypatch.setattr(
        window,
        "_start_vocabulary_load",
        lambda prefix=None, **_kwargs: requested.append(prefix),
    )

    window.field_combo.setCurrentIndex(window.field_combo.findData("objects"))

    assert window.vocab_nav_combo.count() == 0
    assert window.vocab_table._rows == []
    assert requested == [None]

    window._on_vocab_result({
        "status": "ready",
        "items": [{"value": "saddle", "count": 1}],
        "total": 1,
        "initials": ["s"],
        "selected_prefix": "--all",
        "is_large": False,
    })
    assert window.vocab_nav_combo.currentText() == "<A-Z>"
    assert window.vocab_nav_combo.currentData() == "--all"
    window.close()


def test_media_type_change_clears_dependent_filters_before_facet_worker_starts(
    tmp_path, monkeypatch, app, fake_prefs,
):
    window = MosaicVisualizer(str(tmp_path))
    started = []
    monkeypatch.setattr(window, "_populate_movies", lambda: None)
    monkeypatch.setattr(window, "_request_shot_type_facets", lambda *_args: None)
    monkeypatch.setattr(
        ShotTypeWorker,
        "start",
        lambda worker: started.append(worker),
    )
    try:
        window._initial_shot_type_load_started = True
        window.shot_type_combo.blockSignals(True)
        window.shot_type_combo.addItem("diegetic", userData="diegetic")
        window.shot_type_combo.setCurrentIndex(
            window.shot_type_combo.findData("diegetic")
        )
        window.shot_type_combo.blockSignals(False)
        window.field_combo.blockSignals(True)
        window.field_combo.setCurrentIndex(window.field_combo.findData("objects"))
        window.field_combo.blockSignals(False)
        window.vocab_nav_combo.blockSignals(True)
        window.vocab_nav_combo.addItem("t", "t")
        window.vocab_nav_combo.setCurrentIndex(0)
        window.vocab_nav_combo.blockSignals(False)
        window.vocab_table.set_items([{"value": "tree", "count": 1}])

        window._on_media_type_changed("gameplay")

        assert len(started) == 1
        assert [window.shot_type_combo.itemData(index) for index in range(window.shot_type_combo.count())] == ["--all"]
        assert [window.field_combo.itemData(index) for index in range(window.field_combo.count())] == [None, "--all"]
        assert not window.shot_type_combo.isEnabled()
        assert not window.field_combo.isEnabled()
        assert window.vocab_nav_combo.count() == 0
        assert not window.vocab_nav_combo.isVisible()
        assert window.vocab_table._rows == []
        assert window._vocab_loading_bar._active is True
    finally:
        window.close()


def test_first_show_loads_all_field_vocabulary_once(
    tmp_path, monkeypatch, app, fake_prefs
):
    started_fields = []
    monkeypatch.setattr(
        VocabularyWorker,
        "start",
        lambda self: started_fields.append(self.field),
    )
    window = MosaicVisualizer(str(tmp_path), initial_field="--all")

    window.show()
    app.processEvents()
    window.hide()
    window.show()
    app.processEvents()

    assert window.field_combo.currentText() == "<All Fields>"
    assert window.field_combo.currentData() == "--all"
    assert started_fields == ["--all"]
    window.close()


def test_none_field_skips_vocabulary_and_rejects_pending_results(
    tmp_path, monkeypatch, app, fake_prefs,
):
    started = []
    facet_requests = []
    monkeypatch.setattr(VocabularyWorker, "start", lambda self: started.append(self))
    monkeypatch.setattr(
        ShotTypeFacetWorker, "start",
        lambda self: facet_requests.append(self.purpose),
    )
    monkeypatch.setattr(MosaicVisualizer, "_request_shot_type_load", lambda self: None)
    window = MosaicVisualizer(str(tmp_path))
    window.show()
    app.processEvents()
    assert window.field_combo.currentText() == "----"
    assert window.field_combo.currentData() is None
    assert started == []
    assert not window._vocab_loading_bar._active
    assert not window._vocab_loading_timer.isActive()
    assert window.vocab_table._rows == []

    window.select_field("--all")
    request = window._vocab_request_id
    window.field_combo.setCurrentIndex(0)
    window._on_vocab_result({"status": "ready", "items": [{"value": "old", "count": 1}]}, request)
    window._on_vocab_error("old error", request)
    window.vocab_sort_combo.setCurrentIndex(1)
    window._initial_shot_type_load_started = True
    window.shot_type_combo.addItem("diegetic", "diegetic")
    window.shot_type_combo.setCurrentIndex(1)
    window._set_field_options(["wearing"])
    app.processEvents()
    assert window.field_combo.currentData() is None
    assert window.vocab_table._rows == []
    assert not window._vocab_loading_bar._active
    assert not window._vocab_loading_timer.isActive()
    assert started == []
    assert facet_requests == ["fields"]
    window.close()


@pytest.mark.parametrize(("saved", "initial", "expected"), [
    (None, None, None),
    ("--all", None, None),
    ("wearing", None, None),
    ("--all", "objects", "objects"),
])
def test_obsolete_vocabulary_preference_is_ignored_and_explicit_field_wins(
    tmp_path, monkeypatch, app, fake_prefs, saved, initial, expected,
):
    fake_prefs["mosaic_vocabulary_field"] = saved
    started = []
    monkeypatch.setattr(VocabularyWorker, "start", lambda self: started.append(self.field))
    monkeypatch.setattr(MosaicVisualizer, "_request_shot_type_load", lambda self: None)
    window = MosaicVisualizer(str(tmp_path), initial_field=initial)
    window.show()
    app.processEvents()
    assert window.field_combo.currentData() == expected
    assert started == ([] if expected is None else [expected])
    window.field_combo.setCurrentIndex(window.field_combo.findData("objects"))
    assert fake_prefs["mosaic_vocabulary_field"] == saved
    window.close()


def test_first_show_loads_requested_initial_field_without_all_field_work(
    tmp_path, monkeypatch, app, fake_prefs,
):
    started_fields = []
    monkeypatch.setattr(
        VocabularyWorker,
        "start",
        lambda self: started_fields.append(self.field),
    )
    monkeypatch.setattr(MosaicVisualizer, "_request_shot_type_load", lambda _self: None)
    window = MosaicVisualizer(str(tmp_path), initial_field="wearing")

    try:
        assert window.field_combo.currentData() == "wearing"
        window.show()
        app.processEvents()

        assert started_fields == ["wearing"]
        assert window._pending_field is None

        window._on_shot_type_values_loaded([], 0)

        assert window.field_combo.currentData() == "wearing"
        assert started_fields == ["wearing"]
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_first_show_defers_vocabulary_for_requested_shot_type(
    tmp_path, monkeypatch, app, fake_prefs,
):
    started_fields = []
    started_type_loads = []
    monkeypatch.setattr(
        VocabularyWorker,
        "start",
        lambda self: started_fields.append(self.field),
    )
    monkeypatch.setattr(
        MosaicVisualizer,
        "_request_shot_type_load",
        lambda _self: started_type_loads.append(True),
    )
    window = MosaicVisualizer(
        str(tmp_path), shot_type="diegetic", initial_field="wearing",
    )

    try:
        assert window.field_combo.currentData() == "wearing"
        assert window.shot_type_combo.currentData() == "diegetic"
        window.show()
        app.processEvents()

        assert started_type_loads == [True]
        assert started_fields == []
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_all_shot_type_response_refreshes_field_after_media_change(
    tmp_path, monkeypatch, app, fake_prefs,
):
    requested = []
    window = MosaicVisualizer(str(tmp_path), initial_field="--all")
    monkeypatch.setattr(
        window,
        "_start_vocabulary_load",
        lambda prefix=None, **_kwargs: requested.append(prefix),
    )
    try:
        window._initial_shot_type_load_started = True
        window._refresh_fields_after_shot_type_load = True
        window._shot_type_request_id = 1

        window._on_shot_type_values_loaded([], 1)

        assert window.field_combo.currentData() == "--all"
        assert requested == [None]
        assert window._refresh_fields_after_shot_type_load is False
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_vocabulary_reload_clears_and_shows_loading_before_worker_starts(
    tmp_path, monkeypatch, app, fake_prefs
):
    window = MosaicVisualizer(str(tmp_path), initial_field="--all")
    window.vocab_table.set_items([{"value": "horse", "count": 1}])
    started = []
    monkeypatch.setattr(VocabularyWorker, "start", lambda self: started.append(self))

    window._start_vocabulary_load()

    assert window.vocab_table._rows == []
    assert window._vocab_loading_bar._active is True
    assert started == []

    app.processEvents()

    assert len(started) == 1
    window.close()


def test_navigation_change_starts_worker_request(tmp_path, monkeypatch, app, fake_prefs):
    window = MosaicVisualizer(str(tmp_path))
    requested = []
    monkeypatch.setattr(
        window,
        "_start_vocabulary_load",
        lambda prefix=None, **_kwargs: requested.append(prefix),
    )
    window.vocab_nav_combo.blockSignals(True)
    window.vocab_nav_combo.addItem("--all", "--all")
    window.vocab_nav_combo.addItem("a", "a")
    window.vocab_nav_combo.blockSignals(False)

    window.vocab_nav_combo.setCurrentIndex(1)

    assert requested == ["a"]
    window.close()


def test_mosaic_search_clear_button_tracks_browser_results(tmp_path, app, fake_prefs):
    window = MosaicVisualizer(str(tmp_path))
    button_grid = window.clear_btn.parentWidget().layout().itemAt(1).layout()

    assert window.clear_btn.text() == "Clear"
    assert not window.clear_btn.isEnabled()
    assert button_grid.itemAtPosition(0, 0).widget() is window.search_btn
    assert button_grid.itemAtPosition(0, 1).widget() is window.best_btn
    assert button_grid.itemAtPosition(1, 0).widget() is window.shotlist_btn
    assert button_grid.itemAtPosition(1, 1).widget() is window.clear_btn
    assert button_grid.itemAtPosition(2, 0).widget() is window.pdf_btn
    assert button_grid.itemAtPosition(2, 1).widget() is window.video_btn
    window._current_results = [{"shot_id": "1"}]
    window._update_result_controls()

    assert window.clear_btn.isEnabled()
    window._on_clear()

    assert window._current_results == []
    assert not window.clear_btn.isEnabled()
    assert window.search_status_label.text() == "Enter a query and press Search"
    window.close()


def test_mosaic_scope_offers_all_media_and_keeps_title_media_type(tmp_path, app, fake_prefs, monkeypatch):
    def fake_metadata(_project_path, media_type):
        return [{
            "title": media_type.title(), "year": "2026", "filename": f"{media_type}.mp4",
        }]

    monkeypatch.setattr("data.metadata.get_metadata", fake_metadata)
    window = MosaicVisualizer(str(tmp_path))
    window.media_type_combo.setCurrentIndex(0)

    assert [window.media_type_combo.itemData(index) for index in range(3)] == [
        "--all", None, None,
    ]
    assert window.media_type_combo.itemText(0) == "<All Media>"
    scopes = [window.movie_combo.itemData(index) for index in range(window.movie_combo.count())]
    assert ("movie", "movie.mp4") in scopes
    assert ("gameplay", "gameplay.mp4") in scopes
    window.movie_combo.setCurrentIndex(scopes.index(("gameplay", "gameplay.mp4")))
    assert window._current_scope() == ("gameplay", "gameplay.mp4")
    window.close()


def test_mosaic_restores_and_persists_vocabulary_sort(tmp_path, app, fake_prefs, monkeypatch):
    fake_prefs["mosaic_vocabulary_sort"] = "count_alphabetical"
    window = MosaicVisualizer(str(tmp_path))
    requested = []
    monkeypatch.setattr(window, "_start_vocabulary_load", requested.append)

    assert window.vocab_sort_combo.currentData() == "count_alphabetical"
    window.vocab_sort_combo.setCurrentIndex(window.vocab_sort_combo.findData("alphabetical"))

    assert fake_prefs["mosaic_vocabulary_sort"] == "alphabetical"
    assert requested == ["--all"]
    window.close()


@pytest.mark.parametrize("exact_concept", [False, True])
def test_all_media_search_worker_queries_movie_and_gameplay(tmp_path, monkeypatch, exact_concept):
    calls = []
    monkeypatch.setattr(
        search_mod,
        "search_shots",
        lambda **kwargs: calls.append((kwargs["media_type"], kwargs["shot_type"], kwargs["exact_concept"])) or {"results": [{
            "movie_id": kwargs["media_type"], "shot_id": "1",
        }]},
    )
    results = []
    worker = SearchWorker(
        "query", None, None, None, False, str(tmp_path),
        media_type="--all", shot_type="diegetic",
        exact_concept=exact_concept,
    )
    worker.tile_ready.connect(lambda result, _pixmap: results.append(result))

    worker.run()

    assert calls == [("movie", "diegetic", exact_concept), ("gameplay", "diegetic", exact_concept)]
    assert [result["media_type"] for result in results] == ["movie", "gameplay"]


def test_search_shots_filters_by_exact_shot_type_and_untyped_values(tmp_path):
    filename = "Typed Film.mp4"
    media_id = "file_typed_film"
    shot_ids = [build_shot_id(media_id, index * 100, index * 100 + 99) for index in range(4)]
    save_json_metadata(tmp_path, "movie", [{
        "filename": filename,
        "title": "Typed Film",
        "media_id": media_id,
    }])
    _write_annotation_entries(tmp_path, [{'shot': {'shot_id': shot_ids[0], 'annotation': {'type': 'diegetic', 'wearing': ['hat']}}}, {'shot': {'shot_id': shot_ids[1], 'annotation': {'type': 'graphics', 'wearing': ['hat']}}}, {'shot': {'shot_id': shot_ids[2], 'annotation': {'type': '', 'wearing': ['hat']}}}, {'shot': {'shot_id': shot_ids[3], 'annotation': {'wearing': ['hat']}}}], media={"filename": filename, "media_id": media_id})

    diegetic = search_mod.search_shots(
        query="hat", scopes=None, field="wearing", limit=None,
        limit_per_item=None, use_all=True, project_path=str(tmp_path),
        media_type="movie", shot_type="diegetic",
    )
    untyped = search_mod.search_shots(
        query="hat", scopes=None, field="wearing", limit=None,
        limit_per_item=None, use_all=True, project_path=str(tmp_path),
        media_type="movie", shot_type=search_mod.UNTYPED_SHOT_TYPE,
    )

    assert [item["shot_id"] for item in diegetic["results"]] == [shot_ids[0]]
    assert diegetic["results"][0]["shot_type"] == "diegetic"
    assert [item["shot_id"] for item in untyped["results"]] == shot_ids[2:]
    assert {item["shot_type"] for item in untyped["results"]} == {
        search_mod.UNTYPED_SHOT_TYPE,
    }


def test_shot_type_worker_reads_type_values_from_illustration_index(tmp_path, monkeypatch):
    values = []
    monkeypatch.setattr(
        "services.illustration_index.query_shot_type_counts",
        lambda project_path, source, media_type: {
            "status": "ready",
            "shot_types": [
                {"shot_type": "diegetic", "count": 4},
                {"shot_type": "<untyped>", "count": 2},
            ],
        },
    )
    worker = ShotTypeWorker(str(tmp_path), "--all")
    worker.result_ready.connect(values.append)

    worker.run()

    assert values == [[
        {"value": "diegetic", "count": 4, "synthetic": False},
        {"value": "<untyped>", "count": 2, "synthetic": True},
    ]]


def test_shot_type_facet_worker_uses_indexed_fields_and_vocabulary(tmp_path, monkeypatch):
    calls = []
    results = []
    monkeypatch.setattr(
        "services.illustration_index.query_facets",
        lambda project_path, source, media_type, **kwargs: calls.append(
            (project_path, source, media_type, kwargs)
        ) or {
            "status": "ready",
            "fields": ["objects", "wearing"],
            "labels": [
                {"label": "hat", "count": 3},
                {"label": "coat", "count": 2},
            ],
        },
    )

    fields_worker = ShotTypeFacetWorker(
        str(tmp_path), "--all", "diegetic", purpose="fields",
    )
    fields_worker.result_ready.connect(results.append)
    fields_worker.run()

    vocabulary_worker = ShotTypeFacetWorker(
        str(tmp_path), "--all", "diegetic",
        purpose="vocabulary", field="wearing", prefix="h", sort="count",
    )
    vocabulary_worker.result_ready.connect(results.append)
    vocabulary_worker.run()

    from services.illustration_index import ALL_MEDIA

    assert calls == [
        (str(tmp_path), "silhouettes", ALL_MEDIA, {"shot_type": "diegetic", "field": None}),
        (str(tmp_path), "silhouettes", ALL_MEDIA, {"shot_type": "diegetic", "field": "wearing"}),
    ]
    assert results == [
        {"purpose": "fields", "status": "ready", "fields": ["objects", "wearing"]},
        {
            "purpose": "vocabulary",
            "status": "ready",
            "items": [{"value": "hat", "count": 3}],
            "total": 2,
            "initials": ["c", "h"],
            "selected_prefix": "h",
            "is_large": False,
        },
    ]


def test_mosaic_concrete_shot_type_narrows_field_choices_from_index(
    tmp_path, app, fake_prefs, monkeypatch,
):
    window = MosaicVisualizer(str(tmp_path), initial_field="--all")
    requested = []
    monkeypatch.setattr(
        window,
        "_request_shot_type_facets",
        lambda purpose, prefix="--all": requested.append((purpose, prefix)),
    )
    try:
        window._initial_shot_type_load_started = True
        window.shot_type_combo.addItem("diegetic", userData="diegetic")
        window.shot_type_combo.setCurrentIndex(window.shot_type_combo.findData("diegetic"))
        assert requested == [("fields", "--all")]

        window._set_field_options(["wearing"])
        assert [window.field_combo.itemData(index) for index in range(window.field_combo.count())] == [
            None, "--all", "wearing",
        ]
        assert requested[-1] == ("vocabulary", "--all")
    finally:
        window.close()


def test_mosaic_all_shot_types_keeps_existing_annotation_field_choices(
    tmp_path, app, fake_prefs, monkeypatch,
):
    window = MosaicVisualizer(str(tmp_path), initial_field="--all")
    requested = []
    monkeypatch.setattr(
        window,
        "_start_vocabulary_load",
        lambda prefix=None, **_kwargs: requested.append(prefix),
    )
    try:
        window._initial_shot_type_load_started = True
        window._on_shot_type_changed()
        assert [window.field_combo.itemData(index) for index in range(window.field_combo.count())] == [
            None, "--all", "setting", "objects", "wearing", "action", "humans", "animals", "text", "description",
        ]
        assert requested == [None]
    finally:
        window.close()


def test_mosaic_keeps_initial_shot_type_through_async_type_population(
    tmp_path, app, fake_prefs,
):
    window = MosaicVisualizer(str(tmp_path), media_type="--all", shot_type="diegetic")
    try:
        assert window.shot_type_combo.currentData() == "diegetic"
        window._on_shot_type_values_loaded([
            {"value": "diegetic", "count": 2, "synthetic": False},
            {"value": "graphics", "count": 1, "synthetic": False},
            {"value": "<untyped>", "count": 1, "synthetic": True},
        ], 0)
        assert window.shot_type_combo.itemText(0) == "<All Shot Types>"
        assert window.shot_type_combo.currentData() == "diegetic"
    finally:
        window.close()


def test_mosaic_keeps_project_requested_type_when_it_has_no_indexed_silhouettes(
    tmp_path, app, fake_prefs,
):
    window = MosaicVisualizer(str(tmp_path), media_type="--all", shot_type="credits")
    try:
        assert window.shot_type_combo.currentData() == "credits"
        window._on_shot_type_values_loaded([
            {"value": "diegetic", "count": 2, "synthetic": False},
        ], 0)
        assert window.shot_type_combo.currentData() == "credits"
        assert window.shot_type_combo.findData("credits") >= 0
    finally:
        window.close()


def test_search_shots_multiword_query_requires_all_terms(tmp_path):
    filename = "Film One.mp4"
    media_id = "file_film_one"
    save_json_metadata(tmp_path, "movie", [{
        "filename": filename,
        "title": "Film One",
        "media_id": media_id,
    }])
    write_shotlist(tmp_path, filename, "movie", [
        {
            "Scene": "1",
            "start_time": "00:00:00.000",
            "end_time": "00:00:10.000",
            "start_frame": 0,
            "end_frame": 240,
            "shot_id": build_shot_id(media_id, 0, 240),
        },
        {
            "Scene": "1",
            "start_time": "00:00:10.000",
            "end_time": "00:00:20.000",
            "start_frame": 241,
            "end_frame": 480,
            "shot_id": build_shot_id(media_id, 241, 480),
        },
    ])
    _write_annotation_entries(tmp_path, [{'shot': {'shot_id': build_shot_id(media_id, 0, 240), 'annotation': {'wearing': ['cowboy hat', 'shirt', 'pants', 'boots']}}}, {'shot': {'shot_id': build_shot_id(media_id, 241, 480), 'annotation': {'wearing': ['brown pants']}}}], media={"filename": filename, "media_id": media_id})

    result = search_mod.search_shots(
        query="brown pants",
        scopes=None,
        field="wearing",
        limit=None,
        limit_per_item=None,
        use_all=True,
        project_path=str(tmp_path),
        media_type="movie",
    )

    assert [item["shot_id"] for item in result["results"]] == [
        build_shot_id(media_id, 241, 480),
    ]
    assert result["results"][0]["matched_text"] == "brown pants"


def test_search_shots_multiword_query_requires_exact_phrase(tmp_path):
    filename = "Film Two.mp4"
    media_id = "file_film_two"
    save_json_metadata(tmp_path, "movie", [{
        "filename": filename,
        "title": "Film Two",
        "media_id": media_id,
    }])
    write_shotlist(tmp_path, filename, "movie", [
        {
            "Scene": "1",
            "start_time": "00:00:00.000",
            "end_time": "00:00:10.000",
            "start_frame": 0,
            "end_frame": 240,
            "shot_id": build_shot_id(media_id, 0, 240),
        },
        {
            "Scene": "1",
            "start_time": "00:00:10.000",
            "end_time": "00:00:20.000",
            "start_frame": 241,
            "end_frame": 480,
            "shot_id": build_shot_id(media_id, 241, 480),
        },
    ])
    _write_annotation_entries(tmp_path, [{'shot': {'shot_id': build_shot_id(media_id, 0, 240), 'annotation': {'wearing': ['black neckerchief']}}}, {'shot': {'shot_id': build_shot_id(media_id, 241, 480), 'annotation': {'wearing': ['green neckerchief', 'black gloves']}}}], media={"filename": filename, "media_id": media_id})

    result = search_mod.search_shots(
        query="black neckerchief",
        scopes=None,
        field="wearing",
        limit=None,
        limit_per_item=None,
        use_all=True,
        project_path=str(tmp_path),
        media_type="movie",
    )

    assert [item["shot_id"] for item in result["results"]] == [
        build_shot_id(media_id, 0, 240),
    ]
    assert result["results"][0]["matched_text"] == "black neckerchief"


def test_search_shots_multiword_query_does_not_join_distinct_labels(tmp_path):
    filename = "Film Three.mp4"
    media_id = "file_film_three"
    shot_id = build_shot_id(media_id, 0, 240)
    save_json_metadata(tmp_path, "movie", [{
        "filename": filename,
        "title": "Film Three",
        "media_id": media_id,
    }])
    write_shotlist(tmp_path, filename, "movie", [{
        "Scene": "1",
        "start_time": "00:00:00.000",
        "end_time": "00:00:10.000",
        "start_frame": 0,
        "end_frame": 240,
        "shot_id": shot_id,
    }])
    _write_annotation_entries(tmp_path, [{'shot': {'shot_id': shot_id, 'annotation': {'objects': ['yellow', 'coat']}}}], media={"filename": filename, "media_id": media_id})

    result = search_mod.search_shots(
        query="yellow coat",
        scopes=None,
        field="objects",
        limit=None,
        limit_per_item=None,
        use_all=True,
        project_path=str(tmp_path),
        media_type="movie",
    )

    assert result["results"] == []


@pytest.mark.parametrize("media_type,media_id", [("movie", "tmdb_1"), ("gameplay", "game_fixture")])
def test_structured_concepts_use_whole_labels_in_actual_search_and_silhouette_selection(tmp_path, media_type, media_id):
    from services.silhouette_catalog import _find_shot_candidates

    labels = [[" Fur  Hat "], ["fur", "hat"], ["fur"], ["hat"], ["large fur hat"]]
    entries = [{"shot": {"annotation": {"wearing": value, "humans": ["women"]}}} for value in labels]
    _write_annotation_entries(tmp_path, entries, media={"filename": "Film.mp4", "media_id": media_id}, media_type=media_type)
    options = dict(scopes=None, field="wearing", limit=None, limit_per_item=None,
                   use_all=True, project_path=str(tmp_path), media_type=media_type)
    exact = search_mod.search_shots("fur hat", **options, exact_concept=True)
    assert [item["shot_id"] for item in exact["results"]] == [build_shot_id(media_id, 0, 9)]
    lexical = search_mod.search_shots("fur hat", **options)
    assert [item["shot_id"] for item in lexical["results"]] == [build_shot_id(media_id, 40, 49)]
    candidates = _find_shot_candidates(str(tmp_path), "fur hat", "wearing", media_type, "all", None)
    assert candidates == exact["results"]
    options["field"] = "humans"
    assert len(search_mod.search_shots("woman", **options, exact_concept=True)["results"]) == 5
    corpus = search_mod.SearchCorpus(str(tmp_path))
    corpus.prepare_queries(media_type, {("humans", "woman")})
    assert len(search_mod.search_shots("woman", **options, exact_concept=True, corpus=corpus)["results"]) == 5
    options["field"] = "wearing"
    assert [item["shot_id"] for item in search_mod.search_shots("hat", **options, exact_concept=True)["results"]] == [
        build_shot_id(media_id, 10, 19), build_shot_id(media_id, 30, 39),
    ]


def test_mosaic_vocabulary_selection_distinguishes_structured_and_typed_queries(tmp_path, app, fake_prefs, monkeypatch):
    import visualizers.mosaic_visualizer as mosaic

    calls = []
    class Worker:
        tile_ready = type("Signal", (), {"connect": lambda *args: None})()
        finished_signal = tile_ready
        error = tile_ready
        def __init__(self, **kwargs):
            calls.append(kwargs)
        def start(self):
            pass
        def isRunning(self):
            return False
    monkeypatch.setattr(mosaic, "SearchWorker", Worker)
    window = MosaicVisualizer(str(tmp_path))
    window.query_input.setText("manual query")
    window._on_search()
    assert calls[-1]["field"] is None
    assert calls[-1]["exact_concept"] is False
    window.field_combo.setCurrentIndex(window.field_combo.findData("wearing"))
    window._on_vocab_item_clicked("fur hat")
    window._on_search()
    assert calls[-1]["exact_concept"] is True
    window.query_input.setText("hat")
    window._on_search()
    assert calls[-1]["exact_concept"] is False
    window.field_combo.setCurrentIndex(window.field_combo.findData("description"))
    window._on_vocab_item_clicked("fur hat")
    window._on_search()
    assert calls[-1]["exact_concept"] is False
    window.field_combo.setCurrentIndex(window.field_combo.findData("--all"))
    window._on_vocab_item_clicked("fur hat")
    window._on_search()
    assert calls[-1]["exact_concept"] is True
    window._worker = None
    window.close()


def test_all_field_concept_selection_keeps_free_text_lexical():
    annotation = {"wearing": ["large fur hat"], "description": "A large fur hat."}
    assert search_mod._find_matched_fields("fur hat", annotation, None, exact_concept=True) == ["description"]
    assert search_mod._score_annotation("fur hat", annotation, None, exact_concept=True) > 0
