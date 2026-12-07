import pytest
from PyQt5.QtWidgets import QApplication

from generators.cloud import extract_annotation_words
from visualizers.cloud_visualizer import CloudVisualizer


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


@pytest.fixture
def fake_prefs(monkeypatch):
    store = {}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: store.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: store.__setitem__(key, value))
    return store


def _write_annotations(project_path, media_type, filename, annotations):
    from test_mosaic_vocabulary_index import _write_annotation_entries
    _write_annotation_entries(
        project_path, [{"shot": {"annotation": annotation}} for annotation in annotations],
        media={"filename": f"{filename}.mp4", "media_id": "tmdb_1" if media_type == "movie" else "game_fixture"},
        media_type=media_type,
    )


def test_all_media_cloud_counts_combined_annotations_before_filtering(tmp_path):
    _write_annotations(tmp_path, "movie", "Movie", [{"objects": ["lantern"]}])
    _write_annotations(tmp_path, "gameplay", "Game", [{"objects": ["lantern"]}])

    counts = extract_annotation_words(
        str(tmp_path), field="objects", media_type="--all", min_count=2
    )

    assert counts == {"lantern": 2}


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_cloud_is_word_frequency_not_structured_concept_matching(tmp_path, media_type):
    _write_annotations(tmp_path, media_type, "Film", [
        {"wearing": ["fur hat"]}, {"wearing": ["fur", "hat"]},
        {"wearing": ["large fur hat"]},
    ])
    assert extract_annotation_words(str(tmp_path), field="wearing", media_type=media_type, min_count=1) == {
        "fur": 3, "hat": 3,
    }


def test_cloud_scope_offers_all_media_titles(tmp_path, app, fake_prefs, monkeypatch):
    monkeypatch.setattr(
        "data.metadata.get_metadata",
        lambda _project_path, media_type: [{
            "title": media_type.title(), "year": "2026", "filename": f"{media_type}.mp4",
        }],
    )
    window = CloudVisualizer(str(tmp_path))
    window.media_combo.setCurrentIndex(0)

    assert window.media_combo.currentText() == "<All Media>"
    scopes = [window.movie_combo.itemData(index) for index in range(window.movie_combo.count())]
    assert ("movie", "movie") in scopes
    assert ("gameplay", "gameplay") in scopes
    window.close()