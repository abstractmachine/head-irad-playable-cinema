import json
import sqlite3
from threading import Event

import pytest
from PIL import Image
from PyQt5.QtTest import QTest

from data.metadata import save_json_metadata
from data.palette import create_thumbnail_palette, get_thumbnail_palette_path
from services import illustration_index, stale_indexes
from services.corpus_stats import corpus_stats_cache_path, refresh_corpus_stats_cache
from services.derived_vocabulary import build_derived_vocabulary, derived_vocabulary_path
from services.vocabulary_index import _vocab_path, build_vocabulary_index
from tool.project_access import canonical_registry, enroll


@pytest.fixture
def indexed_project(tmp_path):
    enroll(tmp_path, approved=True)
    project = str(tmp_path)
    for media in ("movie", "gameplay"):
        (tmp_path / "data" / "annotations" / "shots" / media).mkdir(parents=True, exist_ok=True)
        build_vocabulary_index(project, media)
        build_derived_vocabulary(project, media)
        for kind in ("silhouettes", "engravings"):
            illustration_index.rebuild_index(project, kind, media)
    refresh_corpus_stats_cache(project)
    return project


def _edit_json(path, edit):
    payload = json.loads(path.read_text())
    edit(payload)
    path.write_text(json.dumps(payload))


def _run(project):
    labels = []
    states = stale_indexes.refresh_stale_indexes(
        project, progress=lambda label, _step, _total: labels.append(label),
    )
    return labels, {entry.key: entry for entry in states}


def _stale_vocab(project, media="movie", *, derived=False):
    path = derived_vocabulary_path(project, media) if derived else _vocab_path(project, media)
    _edit_json(path, lambda payload: payload["meta"].update(source_hash="old"))


@pytest.mark.parametrize(("resource", "expected"), [
    ("current", []),
    ("derived", ["Movie derived vocabulary"]),
    ("gameplay vocabulary", ["Gameplay canonical vocabulary"]),
    ("statistics", ["Shot and corpus statistics"]),
    ("silhouettes", ["Movie silhouettes", "Shot and corpus statistics"]),
    ("engravings", ["Movie engravings"]),
])
def test_refresh_only_stale_scopes(indexed_project, resource, expected):
    project = indexed_project
    if resource == "derived":
        _stale_vocab(project, derived=True)
    elif resource == "gameplay vocabulary":
        _stale_vocab(project, "gameplay")
    elif resource == "statistics":
        _edit_json(corpus_stats_cache_path(project), lambda payload: payload.update(shot_annotation_context="old"))
    elif resource in {"silhouettes", "engravings"}:
        illustration_index.invalidate_index(project, resource, "movie")

    labels, states = _run(project)
    assert labels == expected
    assert {state.status for state in states.values()} == {"ready"}
    assert _run(project)[0] == []


def test_replans_for_downstream_statistics_and_new_staleness(indexed_project, monkeypatch):
    project = indexed_project
    _stale_vocab(project, derived=True)
    illustration_index.invalidate_index(project, "silhouettes", "movie")
    original = illustration_index.rebuild_index

    def rebuild(project_path, kind, media, **kwargs):
        result = original(project_path, kind, media, **kwargs)
        if kind == "silhouettes":
            illustration_index.invalidate_index(project_path, "engravings", "gameplay")
        return result

    monkeypatch.setattr(illustration_index, "rebuild_index", rebuild)
    assert _run(project)[0] == [
        "Movie derived vocabulary", "Movie silhouettes", "Gameplay engravings", "Shot and corpus statistics",
    ]


def test_thumbnails_update_individually_without_creating_missing_caches(tmp_path):
    project = str(tmp_path)
    enroll(tmp_path, approved=True)
    folder = tmp_path / "media" / "thumbnails" / "movie"
    folder.mkdir(parents=True)
    rows = [{"filename": f"film{i}.mp4", "media_id": f"tmdb_{i}"} for i in range(1, 4)]
    save_json_metadata(project, "movie", rows, approved=True)
    for i, row in enumerate(rows, 1):
        Image.new("RGB", (16, 16), "red").save(folder / f"film{i}.jpg")
        if i < 3:
            create_thumbnail_palette(project, row["filename"], metadata=row)
    untouched = get_thumbnail_palette_path(project, "tmdb_2", "movie").stat()
    Image.new("RGB", (16, 16), "blue").save(folder / "film1.jpg")
    labels, states = _run(project)
    assert labels == ["Movie thumbnails (1)"]
    assert states["thumbnail", "movie", "film1.mp4"].status == "ready"
    assert states["thumbnail", "movie", "film3.mp4"].status == "missing"
    current = get_thumbnail_palette_path(project, "tmdb_2", "movie").stat()
    assert (current.st_ino, current.st_mtime_ns) == (untouched.st_ino, untouched.st_mtime_ns)


def test_missing_and_broken_indexes_are_not_stale(indexed_project):
    project = indexed_project
    illustration_index.index_path(project, "silhouettes", "movie").unlink()
    illustration_index.index_path(project, "engravings", "gameplay").write_text("not SQLite")
    _vocab_path(project, "gameplay").write_text("{ invalid JSON")
    _edit_json(corpus_stats_cache_path(project), lambda payload: payload.update(shot_annotation_context="old"))

    labels, states = _run(project)
    assert not labels
    assert states["silhouettes", "movie", ""].status == "missing"
    assert states["engravings", "gameplay", ""].status == "error"
    assert states["canonical", "gameplay", ""].status == "error"
    assert states["shots", "", ""].blocked
    assert "Movie silhouettes (missing)" in states["shots", "", ""].detail


@pytest.mark.parametrize("reason", ["inaccessible", "recovery required"])
def test_registry_failure_blocks_indexing(indexed_project, reason):
    project = indexed_project
    registry = canonical_registry(project)
    _stale_vocab(project, derived=True)
    if reason == "inaccessible":
        registry.rename(registry.with_suffix(".offline"))
    else:
        with sqlite3.connect(registry) as db:
            db.execute("INSERT INTO publication_operations VALUES ('pending', NULL, 'annotation-collection', '', 'installing', '{}')")

    states = stale_indexes.discover_index_states(project)
    assert [(entry.label, entry.status, entry.actionable) for entry in states] == [
        ("Project registry", reason, False),
    ]
    with pytest.raises((FileNotFoundError, ValueError)):
        _run(project)
    assert json.loads(derived_vocabulary_path(project).read_text())["meta"]["source_hash"] == "old"


def test_retry_keeps_completed_work_after_a_partial_failure(indexed_project, monkeypatch):
    project = indexed_project
    _stale_vocab(project, derived=True)
    illustration_index.invalidate_index(project, "engravings", "movie")
    with monkeypatch.context() as patch:
        def fail(*_args, **_kwargs):
            raise OSError("fixture disk failure")

        patch.setattr(illustration_index, "rebuild_index", fail)
        with pytest.raises(RuntimeError, match="Movie engravings: fixture disk failure"):
            _run(project)
    assert _run(project)[0] == ["Movie engravings"]
    assert _run(project)[0] == []


def test_nonconverging_rebuild_stops(indexed_project, monkeypatch):
    illustration_index.invalidate_index(indexed_project, "engravings", "movie")
    monkeypatch.setattr(illustration_index, "rebuild_index", lambda *_args, **_kwargs: {"status": "ready"})
    with pytest.raises(RuntimeError, match="did not converge: Movie engravings"):
        _run(indexed_project)


def test_index_stale_button_progress_and_tableau_refresh(indexed_project, qt_application, monkeypatch):
    from styles import theme
    from visualizers.project_visualizer import ProjectVisualizer

    project = indexed_project
    prefs = {"path": project}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: prefs.get(key, default))
    monkeypatch.setattr("tool.prefs.set", prefs.__setitem__)
    window = ProjectVisualizer()

    def wait_for_workers():
        for _ in range(300):
            if window._stale_index_worker is None and window._project_load_state == "loaded":
                return
            QTest.qWait(10)
        pytest.fail("Project workers did not finish")

    release = Event()
    entered = Event()
    rebuild = illustration_index.rebuild_index

    def pause_rebuild(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return rebuild(*args, **kwargs)

    try:
        window.show()
        wait_for_workers()
        button = window.index_stale_btn
        assert not button.isEnabled()
        assert button.toolTip() == "All indexes are current."
        illustration_index.invalidate_index(project, "engravings", "movie")
        window._start_project_columns_load(force=True)
        wait_for_workers()
        assert window._project_column_widgets["engravings"].column.state == "stale"
        assert button.isEnabled() and "Movie engravings" in button.toolTip()
        assert theme.WARNING_COLOR in button.styleSheet()

        monkeypatch.setattr(illustration_index, "rebuild_index", pause_rebuild)
        button.click()
        for _ in range(300):
            if entered.is_set() and "Movie engravings" in window._index_stale_progress.text():
                break
            QTest.qWait(10)
        assert window._index_stale_progress.text() == "1/1: Movie engravings"
        assert not window.index_all_btn.isEnabled() and not button.isEnabled()
        release.set()
        wait_for_workers()
        assert window._project_column_widgets["engravings"].column.state == "ready"
        assert not button.isEnabled() and button.toolTip() == "All indexes are current."
    finally:
        release.set()
        window.close()
