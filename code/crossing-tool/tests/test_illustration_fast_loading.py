from pathlib import Path
from unittest.mock import patch

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QAbstractItemView, QApplication

from visualizers.components.illustration_browser import (
    IllustrationBrowser,
    _CatalogLoader,
    _KeywordLoader,
)
from visualizers.components.collapsible_section import CollapsibleSection
from visualizers.components.illustration_source import IllustrationSource, SilhouetteSource
from visualizers.illustration_visualizer import (
    IllustrationPane,
    _IllustrationIndexWorker,
)
from test_resource_storage import writable


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class _MemorySource(IllustrationSource):
    def _load(self, media_type: str) -> list[dict]:
        self._load_status = {"status": "ready"}
        return []

    def thumbnail_path(self, record: dict):
        return None


def test_source_navigation_does_not_follow_unregistered_archive_references(tmp_path):
    source = SilhouetteSource(str(tmp_path))
    with pytest.raises(ValueError, match="registered resource identity"):
        source.resolve_destination({"origin": {"path": "archive/silhouettes/old.json"}}, 20)


def _make_pane(tmp_path):
    preferences = {}

    with (
        patch("tool.prefs.get", side_effect=lambda key, default=None: preferences.get(key, default)),
        patch("tool.prefs.set", side_effect=lambda key, value: preferences.__setitem__(key, value)),
    ):
        pane = IllustrationPane(str(tmp_path), media_type=None)

    return pane


def _visible_text(widget) -> str:
    return widget.text().replace("\u200b", "")


def test_inspector_keeps_source_provenance_without_historical_classification(app, writable):
    from services.resource_publication import publish_resource
    from services.resource_resolution import indexed_publications

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    pane = _make_pane(project)
    pane._on_selection_changed(indexed_publications(project, "silhouettes", "movie", registry=registry)[0])
    assert all(section._title != "Provenance" for section in pane._side_scroll.findChildren(CollapsibleSection))
    assert not hasattr(pane._sil_source, "set_provenance_state")
    assert _visible_text(pane._sil_meta_rows["shot"]) == content["shot_id"]
    assert _visible_text(pane._sil_meta_rows["frame"]) == str(content["frame"])
    assert _visible_text(pane._sil_meta_rows["model"]) == content["sam_model"]
    assert pane._sil_annotation_table.rowCount() > 0
    pane.deleteLater()


def test_best_button_and_enter_commit_without_corrupting_canonical_source(app, writable, monkeypatch):
    from services.resource_publication import publish_resource
    from services.resource_resolution import indexed_publications, resolve_silhouette
    from PyQt5.QtGui import QKeyEvent
    from PyQt5.QtCore import QEvent

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    record = indexed_publications(project, "silhouettes", "movie")[0]
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: default)
    monkeypatch.setattr("tool.prefs.set", lambda *args: None)
    pane = IllustrationPane(str(project), media_type=None)
    monkeypatch.setattr(pane._browser_sil, "currentItem", lambda: record)
    pane._current_rec = record
    pane._update_best_btn()
    pane._best_btn.click()
    assert resolve_silhouette(project, instance)["record"]["human_best"]
    assert pane._sil_rebuild_index_btn.isEnabled()
    pane.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
    assert "human_best" not in resolve_silhouette(project, instance)["record"]
    assert pane._best_btn.text() == "Best"
    assert pane._eng_best_btn.text() == "Selected"
    pane.deleteLater()


def test_stale_best_count_does_not_disable_canonical_batch_generation(app, writable, monkeypatch):
    project, *_ = writable
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: default)
    monkeypatch.setattr("tool.prefs.set", lambda *args: None)
    pane = IllustrationPane(str(project), media_type=None)
    pane._browser_sil._media_type = "movie"
    monkeypatch.setattr(pane._sil_source, "records", lambda **kwargs: pytest.fail("Read a missing index"))
    pane._update_eng_buttons()
    assert pane._eng_batch_btn.isEnabled()
    assert pane._eng_batch_btn.text() == "Generate Marked"
    assert "count unavailable" in pane._eng_batch_btn.toolTip()
    pane.deleteLater()


def test_illustration_dispatches_local_qwen_with_explicit_publication(app, tmp_path, monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: default)
    monkeypatch.setattr("tool.prefs.set", lambda *args: None)
    pane = IllustrationPane(str(tmp_path), media_type=None)
    source = tmp_path / "silhouette.json"
    pane._current_rec = {"path": source}
    worker = Mock()
    single = Mock(return_value=worker)
    batch = Mock(return_value=worker)
    monkeypatch.setattr("visualizers.illustration_visualizer._EngravingWorker", single)
    monkeypatch.setattr("visualizers.illustration_visualizer._BatchEngravingWorker", batch)
    monkeypatch.setattr(pane, "_count_pending_engravings", lambda: None)
    pane._start_engraving_generation()
    command = single.call_args.args[0]
    assert command[2:] == ["engraving", "local-generate", "--source", str(source),
                           "--approved-resource-edit", "--link", "--verbose"]
    pane._start_batch_generation()
    command = batch.call_args.args[0]
    assert command[2:] == ["engraving", "local-batch", "--media", "movie", "--verbose",
                           "--approved-resource-edit", "--link"]
    assert worker.start.call_count == 2
    pane._eng_gen_worker = pane._eng_batch_worker = None
    pane._eng_gen_running = pane._eng_batch_running = False
    pane.deleteLater()


def test_local_generation_stream_updates_existing_buttons(app, tmp_path):
    pane = _make_pane(tmp_path)
    pane._eng_anim_timer.start()
    pane._on_local_progress("Repair: Steps 7/40")
    assert pane._eng_gen_btn.text() == "Repair 7/40"
    assert not pane._eng_anim_timer.isActive()
    pane._on_local_progress("Engrave: Steps 3/40", batch=True)
    assert pane._eng_batch_btn.text() == "Cancel: Engrave 3/40"
    assert pane._eng_viz_btn.text() == "Derived"
    pane.deleteLater()


@pytest.mark.parametrize("exit_code", [0, 1])
def test_existing_generation_worker_streams_progress_and_failure_output(app, exit_code):
    import sys
    from visualizers.illustration_visualizer import _EngravingWorker

    worker = _EngravingWorker([
        sys.executable, "-u", "-c",
        f"import sys; print('Repair: Steps 1/2', flush=True); "
        f"print('fixture diagnostic', file=sys.stderr, flush=True); sys.exit({exit_code})",
    ])
    messages, completed = [], []
    worker.progress.connect(messages.append)
    worker.finished.connect(lambda ok, error: completed.append((ok, error)))
    worker.run()
    assert "Repair: Steps 1/2" in messages
    assert "fixture diagnostic" in messages
    assert completed[0][0] == (exit_code == 0)
    if exit_code:
        assert "fixture diagnostic" in completed[0][1]




def _silhouette_record(tmp_path) -> dict:
    json_path = tmp_path / "data" / "silhouettes" / "catalog" / "movie" / "film" / "arm_band" / "object_0001.json"
    json_path.parent.mkdir(parents=True)
    json_path.write_text("{}\n", encoding="utf-8")
    return {
        "path": json_path,
        "media_type": "movie",
        "filename": "film.mp4",
        "filename_stem": "film",
        "media_id": "tmdb_1",
        "shot_id": "tmdb_1@f000010-f000020",
        "field": "wearing",
        "label": "arm band",
    }


def test_grid_cells_are_created_in_bounded_batches(app, tmp_path):
    browser = IllustrationBrowser(_MemorySource(str(tmp_path)), media_type=None)
    browser._filtered_items = [
        {"label": f"item-{index}", "filename_stem": "film"}
        for index in range(45)
    ]
    browser._current_page_records = lambda: list(browser._filtered_items)

    browser._rebuild_grid()
    browser._grid_population_timer.stop()
    assert browser._cells == []
    assert browser._grid_widget.isHidden()

    browser._append_cell_batch()
    browser._grid_population_timer.stop()
    assert len(browser._cells) == 20
    assert browser._grid_widget.isHidden()

    browser._append_cell_batch()
    browser._grid_population_timer.stop()
    assert len(browser._cells) == 40

    browser._append_cell_batch()
    assert len(browser._cells) == 45
    assert not browser._grid_widget.isHidden()
    browser._stop_loader()
    browser.deleteLater()


@pytest.mark.parametrize("source", ["silhouettes", "engravings"])
def test_index_worker_rebuilds_only_requested_source(app, tmp_path, source):
    from unittest.mock import call

    emitted = []
    worker = _IllustrationIndexWorker(str(tmp_path), ["movie", "gameplay"], source)
    worker.finished.connect(lambda ok, error: emitted.append((ok, error)))

    with patch("services.illustration_index.rebuild_index", return_value={"status": "ready"}) as rebuild:
        worker.run()

    assert rebuild.call_args_list == [
        call(str(tmp_path), source, "movie"),
        call(str(tmp_path), source, "gameplay"),
    ]
    assert emitted == [(True, "")]


def test_live_pane_has_rebuild_action_on_both_tabs(app, tmp_path):
    preferences = {}

    def pref_get(key, default=None):
        return preferences.get(key, default)

    with (
        patch("tool.prefs.get", side_effect=pref_get),
        patch("tool.prefs.set", side_effect=lambda key, value: preferences.__setitem__(key, value)),
    ):
        pane = IllustrationPane(str(tmp_path), media_type=None)

    assert pane._sil_rebuild_index_btn.text() == "Rebuild Index"
    assert pane._eng_rebuild_index_btn.text() == "Rebuild Index"
    assert not hasattr(pane, "_sil_deassign_btn")
    assert not pane._sil_rebuild_index_btn.isEnabled()
    assert not pane._eng_rebuild_index_btn.isEnabled()

    pane._browser_sil._index_status = {"status": "stale"}
    pane._browser_eng._index_status = {"status": "ready"}
    pane._update_rebuild_index_buttons()

    assert pane._sil_rebuild_index_btn.isEnabled()
    assert not pane._eng_rebuild_index_btn.isEnabled()

    pane._browser_sil._index_status = {"status": "loading"}
    pane._browser_eng._index_status = {"status": "missing"}
    pane._update_rebuild_index_buttons()

    assert not pane._sil_rebuild_index_btn.isEnabled()
    assert pane._eng_rebuild_index_btn.isEnabled()
    pane.deleteLater()












def test_silhouette_annotation_is_read_only_and_uses_source_shot(app, tmp_path):
    pane = _make_pane(tmp_path)
    record = _silhouette_record(tmp_path)
    fields_path = tmp_path / "preferences" / "data" / "fields.yaml"
    fields_path.parent.mkdir(parents=True)
    fields_path.write_text("fields:\n  - objects\n  - wearing\n", encoding="utf-8")
    annotation_path = tmp_path / "data" / "annotations" / "shots" / "movie" / "film.annotations.json"
    annotation_path.parent.mkdir(parents=True)
    annotation_path.write_text(
        "[{\"shot\": {\"shot_id\": \"tmdb_1@f000010-f000020\", "
        "\"annotation\": {\"wearing\": [\"arm bands\"], \"objects\": [\"hat\"]}}}]",
        encoding="utf-8",
    )
    before = annotation_path.read_bytes()

    pane._on_selection_changed(record)
    app.processEvents()

    table = pane._sil_annotation_table
    assert isinstance(pane._sil_annotation_section, CollapsibleSection)
    assert pane._sil_annotation_section._header.text() == "Annotation"
    assert table.rowCount() == 2
    assert table.cellWidget(0, 0).text() == "objects"
    assert table.item(0, 1).text() == "hat"
    assert table.cellWidget(1, 0).text() == "wearing"
    assert table.item(1, 1).text() == "arm bands"
    assert not (table.editTriggers() & QAbstractItemView.DoubleClicked)
    assert not (table.item(1, 1).flags() & Qt.ItemIsEditable)
    assert annotation_path.read_bytes() == before

    pane._clear_meta()

    assert table.rowCount() == 0
    assert pane._sil_annotation_section._header.text() == "Annotation"
    pane.deleteLater()


def test_silhouette_annotation_handles_missing_source_without_writing(app, tmp_path):
    pane = _make_pane(tmp_path)
    pane._on_selection_changed(_silhouette_record(tmp_path))
    app.processEvents()

    table = pane._sil_annotation_table
    assert table.rowCount() == 1
    assert table.item(0, 0).text() == "(no source annotation)"
    assert pane._sil_annotation_section._header.text() == "Annotation: Unavailable"
    pane.deleteLater()








def test_hidden_engraving_source_loads_on_first_tab_activation(app, tmp_path):
    preferences = {}

    with (
        patch("tool.prefs.get", side_effect=lambda key, default=None: preferences.get(key, default)),
        patch("tool.prefs.set", side_effect=lambda key, value: preferences.__setitem__(key, value)),
        patch.object(IllustrationBrowser, "reload") as reload_catalog,
    ):
        pane = IllustrationPane(str(tmp_path), media_type="movie")
        app.processEvents()

        assert pane._browser_eng._load_requested is False
        assert reload_catalog.call_count == 1
        pane._side_scroll.tabbed_panel().setCurrentIndex(1)

        assert reload_catalog.call_count == 2
        pane._browser_eng._load_requested = True
        pane._side_scroll.tabbed_panel().setCurrentIndex(0)
        pane._side_scroll.tabbed_panel().setCurrentIndex(1)
        assert reload_catalog.call_count == 2

    pane.deleteLater()


def test_catalog_loader_uses_facets_from_index(app, tmp_path):
    source = _MemorySource(str(tmp_path))
    source._load = lambda media_type: [{
        "filename_stem": "film", "field": "animals", "label": "horse"
    }]
    loader = _CatalogLoader(source, "movie")

    with patch.object(loader, "_build_filter_cache", side_effect=AssertionError):
        loader.run()

    assert loader.result_cache == {
        "films": ["film"],
        "fields": {"animals"},
        "letters": ["H"],
        "counts": {"horse": 1},
    }


def test_catalog_loader_skips_unscoped_lower_facets(app, tmp_path):
    class _FacetSource(_MemorySource):
        def __init__(self, project_path):
            super().__init__(project_path)
            self.calls = []

        def facets(self, **filters):
            self.calls.append(filters)
            return {"titles": ["film"]}

    source = _FacetSource(str(tmp_path))
    loader = _CatalogLoader(source, "movie")
    loader.run()

    assert source.calls == [{
        "include_fields": False,
        "include_letters": False,
        "include_labels": False,
    }]
    assert loader.result_cache == {
        "films": ["film"],
        "fields": set(),
        "letters": [],
        "counts": {},
    }


def test_keyword_worker_returns_counts_and_scoped_records(app):
    records = [
        {"filename_stem": "film", "field": "animals", "label": "horse"},
        {"filename_stem": "film", "field": "animals", "label": "hare"},
        {"filename_stem": "film", "field": "objects", "label": "hat"},
        {"filename_stem": "other", "field": "animals", "label": "horse"},
    ]
    worker = _KeywordLoader(records, "film", "animals", "H")

    worker.run()

    assert worker.result_records == records[:2]
    assert worker.result_counts == {"horse": 1, "hare": 1}
    assert worker.result_labels == ["hare", "horse"]


def test_keyword_combo_load_is_animated_and_batched(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type=None, auto_load=False
    )
    browser._all_items = [
        {"filename_stem": "film", "field": "animals", "label": f"h{index:03d}"}
        for index in range(205)
    ]
    browser._source._records = list(browser._all_items)
    browser._item_combo.addItem("film", userData="film")
    browser._item_combo.setCurrentIndex(1)
    browser._field_combo.addItem("animals", userData="animals")
    browser._field_combo.setCurrentIndex(1)
    browser._letter_combo.addItem("H", userData="H")
    browser._letter_combo.setCurrentIndex(1)

    with patch.object(_KeywordLoader, "start"):
        browser._rebuild_keyword_combo()

    assert browser._loading_bar._active is True
    assert browser._loading_timer.isActive()
    assert browser._keyword_combo.isEnabled() is False

    worker = browser._keyword_loader
    worker.run()
    browser._on_keywords_loaded()
    browser._keyword_population_timer.stop()

    browser._append_keyword_batch()
    browser._keyword_population_timer.stop()
    assert browser._keyword_combo.count() == 101
    assert browser._keyword_combo.isEnabled() is False

    browser._append_keyword_batch()
    browser._keyword_population_timer.stop()
    assert browser._keyword_combo.count() == 201

    browser._append_keyword_batch()
    assert browser._keyword_combo.count() == 206
    assert browser._keyword_combo.isEnabled() is True
    assert browser._keyword_scope_items is None
    assert browser._loading_bar._active is True

    browser._grid_population_timer.stop()
    browser._stop_loader()
    browser.deleteLater()


def test_stale_keyword_worker_result_is_ignored(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type=None, auto_load=False
    )
    current = _KeywordLoader([], None, "--all", "--all", parent=browser)
    stale = _KeywordLoader([], None, "--all", "A", parent=browser)
    browser._keyword_loader = current

    with patch.object(browser, "sender", return_value=stale):
        browser._on_keywords_loaded()

    assert browser._keyword_loader is current
    assert browser._keyword_population_timer.isActive() is False
    browser._keyword_loader = None
    browser.deleteLater()


def test_item_filter_change_clears_lower_filters_and_grid_before_rebuilding(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type=None, auto_load=False,
    )
    browser._item_combo.addItem("film", userData="film")
    browser._item_combo.setCurrentIndex(1)
    browser._field_combo.addItem("animals", userData="animals")
    browser._field_combo.setCurrentIndex(1)
    browser._letter_combo.addItem("H", userData="H")
    browser._letter_combo.setCurrentIndex(1)
    browser._keyword_combo.addItem("horse  (1)", userData="horse")
    browser._keyword_combo.setCurrentIndex(1)
    browser._filtered_items = [{"label": "horse", "filename_stem": "film"}]
    browser._current_page_records = lambda: list(browser._filtered_items)
    browser._rebuild_grid()
    browser._grid_population_timer.stop()
    browser._append_cell_batch()
    assert len(browser._cells) == 1

    with patch.object(browser, "_rebuild_field_combo") as rebuild:
        browser._on_item_changed(browser._item_combo.currentIndex())

    assert rebuild.called
    assert [browser._field_combo.itemData(index) for index in range(browser._field_combo.count())] == ["--all"]
    assert [browser._letter_combo.itemData(index) for index in range(browser._letter_combo.count())] == ["--all"]
    assert [browser._keyword_combo.itemData(index) for index in range(browser._keyword_combo.count())] == ["--all"]
    assert not browser._field_combo.isEnabled()
    assert not browser._letter_combo.isEnabled()
    assert not browser._keyword_combo.isEnabled()
    assert browser._cells == []
    assert browser._total_items == 0
    browser.deleteLater()


def test_keyword_navigation_retries_until_async_population_finishes(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type=None, auto_load=False
    )
    browser._keyword_loader = _KeywordLoader([], None, "--all", "H", parent=browser)
    browser._keyword_combo.setEnabled(False)
    retries = []

    with patch(
        "visualizers.components.illustration_browser.defer_callback",
        side_effect=lambda owner, callback, delay=0: retries.append((delay, callback))
        if owner is browser else pytest.fail("retry must belong to its browser"),
    ):
        browser.navigate_to_filters(keyword="horse")

    assert retries[0][0] == 50

    browser._keyword_loader = None
    browser._keyword_combo.setEnabled(True)
    browser._keyword_combo.addItem("horse  (2)", userData="horse")
    retries[0][1]()
    assert browser._keyword_combo.currentData() == "horse"
    browser.deleteLater()


def test_field_navigation_retries_until_initial_catalog_population_finishes(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type="movie", auto_load=False,
    )
    browser._field_combo.addItem("<All Fields>", userData="--all")
    browser._field_combo.setEnabled(False)
    retries = []

    with patch(
        "visualizers.components.illustration_browser.defer_callback",
        side_effect=lambda owner, callback, delay=0: retries.append((delay, callback))
        if owner is browser else pytest.fail("retry must belong to its browser"),
    ):
        browser.navigate_to_filters(field="wearing")

    assert [delay for delay, _callback in retries] == [50]

    browser._field_combo.addItem("wearing", userData="wearing")
    browser._field_combo.setEnabled(True)
    retries[0][1]()

    assert browser._field_combo.currentData() == "wearing"
    browser.deleteLater()


def test_field_navigation_retries_while_later_index_reload_is_loading(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type="movie", auto_load=False,
    )
    browser._field_combo.addItem("<All Fields>", userData="--all")
    browser._field_combo.setEnabled(True)
    browser._index_status = {"status": "loading"}
    browser._has_completed_catalog_load = True
    retries = []

    with patch(
        "visualizers.components.illustration_browser.defer_callback",
        side_effect=lambda owner, callback, delay=0: retries.append((delay, callback))
        if owner is browser else pytest.fail("retry must belong to its browser"),
    ):
        browser.navigate_to_filters(field="wearing")

    assert [delay for delay, _callback in retries] == [50]

    browser._index_status = {"status": "ready"}
    browser._field_combo.addItem("wearing", userData="wearing")
    retries[0][1]()

    assert browser._field_combo.currentData() == "wearing"
    browser.deleteLater()


def test_initial_navigation_applies_requested_filters_before_default_field_query(
    app, tmp_path, monkeypatch,
):
    class _FacetSource(_MemorySource):
        def __init__(self, project_path):
            super().__init__(project_path)
            self.calls = []

        def facets(self, **filters):
            self.calls.append(filters)
            if "field" not in filters:
                return {"fields": ["wearing", "objects"]}
            if filters["field"] == "wearing":
                return {"letters": ["W"]}
            pytest.fail(f"initial navigation queried the default field: {filters}")

    source = _FacetSource(str(tmp_path))
    browser = IllustrationBrowser(source, media_type="movie", auto_load=False)
    browser._index_status = {"status": "loading"}
    browser.navigate_to_filters(
        item="film", field="wearing", letter="W", keyword="watch",
    )
    browser._index_status = {"status": "ready"}
    browser._filter_cache = {"films": ["film"]}
    browser._all_items = [{"filename_stem": "film", "field": "wearing", "label": "watch"}]

    captured = []
    monkeypatch.setattr(
        browser,
        "_rebuild_keyword_combo",
        lambda: captured.append((
            browser._item_combo.currentData(),
            browser._field_combo.currentData(),
            browser._letter_combo.currentData(),
            browser._pending_initial_filters,
        )),
    )
    browser._rebuild_item_combo()
    for _ in range(3):
        app.processEvents()

    assert browser._item_combo.currentData() == "film"
    assert browser._field_combo.currentData() == "wearing"
    assert browser._letter_combo.currentData() == "W"
    assert source.calls == [
        {
            "title": "film",
            "include_titles": False,
            "include_letters": False,
            "include_labels": False,
        },
        {
            "title": "film",
            "field": "wearing",
            "include_titles": False,
            "include_fields": False,
            "include_labels": False,
        },
    ]
    assert captured == [("film", "wearing", "W", {
        "item": "film", "field": "wearing", "letter": "W", "keyword": "watch",
    })]
    browser.deleteLater()


def test_initial_navigation_displays_requested_filters_while_catalog_loads(
    app, tmp_path,
):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type="movie", auto_load=False,
    )
    browser._index_status = {"status": "loading"}

    browser.navigate_to_filters(
        item="film", field="wearing", letter="W", keyword="watch",
    )

    assert browser._item_combo.currentData() == "film"
    assert browser._field_combo.currentData() == "wearing"
    assert browser._letter_combo.currentData() == "W"
    assert browser._keyword_combo.currentData() == "watch"
    assert not browser._item_combo.isEnabled()
    assert not browser._field_combo.isEnabled()
    assert not browser._letter_combo.isEnabled()
    assert not browser._keyword_combo.isEnabled()
    browser.deleteLater()


def test_initial_reload_preserves_displayed_requested_filters(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type="movie", auto_load=False,
    )
    browser._index_status = {"status": "loading"}
    browser.navigate_to_filters(
        item="film", field="wearing", letter="W", keyword="watch",
    )

    with patch.object(_CatalogLoader, "start"):
        browser.reload()

    assert browser._item_combo.currentData() == "film"
    assert browser._field_combo.currentData() == "wearing"
    assert browser._letter_combo.currentData() == "W"
    assert browser._keyword_combo.currentData() == "watch"
    assert not browser._item_combo.isEnabled()
    assert not browser._field_combo.isEnabled()
    assert not browser._letter_combo.isEnabled()
    assert not browser._keyword_combo.isEnabled()
    browser.deleteLater()


def test_pagination_distinguishes_loading_from_index_errors(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type="movie", auto_load=False
    )

    browser._index_status = {"status": "loading"}
    browser._update_pagination()
    assert browser._page_lbl.text() == "Loading"

    browser._index_status = {"status": "missing"}
    browser._update_pagination()
    assert browser._page_lbl.text() == "Index missing"

    browser._index_status = {"status": "stale"}
    browser._update_pagination()
    assert browser._page_lbl.text() == "Index stale"

    browser._index_status = {"status": "ready"}
    browser._update_pagination()
    assert browser._page_lbl.text() == "No items"

    browser._index_status = {"status": "stale", "usable": True}
    browser._total_items = 25
    browser._update_pagination()
    assert browser._page_lbl.text().startswith("Stale · 1 /")
    browser.deleteLater()


def test_reload_sets_loading_before_catalog_worker_finishes(app, tmp_path):
    browser = IllustrationBrowser(
        _MemorySource(str(tmp_path)), media_type="movie", auto_load=False
    )

    with patch.object(_CatalogLoader, "start"):
        browser.reload()

    assert browser._index_status == {"status": "loading"}
    assert browser._page_lbl.text() == "Loading"
    browser._stop_catalog_loader()
    browser.deleteLater()


def test_rebuild_reload_only_refreshes_requested_source_even_after_tab_switch(app, tmp_path):
    preferences = {}
    with (
        patch("tool.prefs.get", side_effect=lambda key, default=None: preferences.get(key, default)),
        patch("tool.prefs.set", side_effect=lambda key, value: preferences.__setitem__(key, value)),
    ):
        pane = IllustrationPane(str(tmp_path), media_type="movie")

    pane._browser_eng._load_requested = True
    pane._index_rebuild_browser = pane._browser_sil
    pane._browser = pane._browser_eng
    with (
        patch.object(pane._browser_sil, "reload") as reload_silhouettes,
        patch.object(pane._browser_eng, "reload") as reload_engravings,
    ):
        pane._on_index_rebuild_finished(True, "")

    reload_silhouettes.assert_called_once_with()
    reload_engravings.assert_not_called()
    assert pane._browser_eng._load_requested is True
    pane.deleteLater()


def test_engraving_rebuild_dispatches_active_family(app, tmp_path):
    from unittest.mock import Mock

    pane = _make_pane(tmp_path)
    pane._browser = pane._browser_eng
    pane._browser_eng._media_type = "movie"
    worker = Mock()
    with patch("visualizers.illustration_visualizer._IllustrationIndexWorker", return_value=worker) as factory:
        pane._start_index_rebuild()
    assert factory.call_args.args == (str(tmp_path), ["movie"], "engravings")
    assert not pane._browser_sil._loading_bar._active
    pane._index_worker = None
    pane.deleteLater()


def test_bad_publication_is_reported_instead_of_empty_success_page(app, tmp_path):
    browser = IllustrationBrowser(_MemorySource(str(tmp_path)), media_type=None)
    with patch.object(browser._source, "page", return_value={
        "status": "error", "error": "Committed resource checksum differs: engraving-frame.json",
        "total": 1, "records": [],
    }):
        browser._query_current_page()
    browser._update_pagination()
    assert browser._page_lbl.text() == "Index error"
    assert "engraving-frame.json" in browser._page_lbl.toolTip()
    browser.deleteLater()


@pytest.mark.parametrize("blocked", [False, True])
def test_delete_worker_updates_registered_relationship_and_retains_source_and_runs(app, writable, blocked):
    import json
    from services.resource_publication import publish_resource
    from services.resource_resolution import indexed_publications, resolve_silhouette
    from services.illustration_index import query_page
    from visualizers.illustration_visualizer import _DeleteWorker
    from test_resource_storage import _engraving_draft

    project, registry, instance, _, image = writable
    draft = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", draft, image, mode="frame", approved=True)
    record = indexed_publications(project, "engravings", "movie")[0]
    runs = list(record["path"].parent.glob("runs/*/run-*/run.json"))
    assert runs
    if blocked:
        book = project / "outputs/books/direct"
        book.mkdir(parents=True)
        (book / "layers.json").write_text(json.dumps([{"id": "direct", "source": str(record["output_png"])}]))
    emitted = []
    worker = _DeleteWorker(record, project_path=str(project))
    worker.finished.connect(lambda ok, error: emitted.append((ok, error)))
    worker.run()
    assert emitted[0][0] is not blocked
    if blocked:
        assert "Book" in emitted[0][1]
    else:
        assert emitted[0][1] == ""
    assert query_page(project, "engravings", "movie")["total"] == int(blocked)
    assert record["path"].exists() is blocked
    assert resolve_silhouette(project, instance)["image"].is_file()
    assert all(run.is_file() for run in runs)