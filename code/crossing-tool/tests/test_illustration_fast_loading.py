from pathlib import Path
from unittest.mock import Mock, patch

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


def _finish_selection_filters(browser, app):
    if browser._keyword_loader is not None:
        assert browser._keyword_loader.wait(1000)
    app.processEvents()
    app.processEvents()


@pytest.fixture
def selection_pane(app, tmp_path, monkeypatch):
    from visualizers.components.thumbnail_cell import ThumbnailCell

    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: default)
    monkeypatch.setattr("tool.prefs.set", lambda *args: None)
    monkeypatch.setattr(IllustrationBrowser, "reload", Mock())
    pane = IllustrationPane(str(tmp_path), media_type="movie")
    monkeypatch.setattr(pane, "_count_pending_engravings", Mock(return_value=0))
    monkeypatch.setattr(pane, "_lookup_engravings", Mock())
    monkeypatch.setattr("services.engraving_paths.engraving_status", Mock(side_effect=AssertionError("Selection read a sidecar")))
    for kind, browser in (("silhouettes", pane._browser_sil), ("engravings", pane._browser_eng)):
        records = [{
            "path": tmp_path / f"{kind}-{index}.json", "label": f"bird {index}",
            "filename": "film.mp4", "filename_stem": "film", "media_type": "movie",
            "shot_id": f"tmdb_1@f{index:06d}-f{index + 1:06d}",
            "object_id": str(index), "field": "animals", "mode": "frame",
            "output_png": tmp_path / f"{index}.png",
        } for index in range(8)]
        browser._filtered_items = records
        browser._total_items = len(records)
        browser._selected_index = -1
        browser._grid_cols = 2
        for index in range(len(records)):
            cell = ThumbnailCell(index=index, size=browser._thumb_size)
            cell.installEventFilter(browser)
            cell.clicked.connect(browser._on_cell_clicked)
            cell.doubleClicked.connect(browser._on_cell_double_clicked)
            browser._grid_layout.addWidget(cell, index // 2, index % 2)
            browser._cells.append(cell)
    pane._sil_annotation_section.set_expanded(False)
    yield pane
    pane.shutdown_navigation()
    pane._browser_stack.deleteLater()
    pane._side_scroll.deleteLater()
    pane.deleteLater()


@pytest.mark.parametrize("index, expected", [
    (0, ["Selection", "Engraving", "Filter", "Sort", "Tools", "Info", "Annotation"]),
    (1, ["Selection", "Filter", "Mode", "Tools", "Info"]),
])
def test_inspector_tools_precede_variable_height_details(selection_pane, index, expected):
    panel = selection_pane._side_scroll.tabbed_panel().widget(index)
    layout = panel._content_layout
    sections = [layout.itemAt(i).widget() for i in range(layout.count())]
    assert [section._title for section in sections if isinstance(section, CollapsibleSection)] == expected


@pytest.fixture
def zoom_window(selection_pane, app, tmp_path, monkeypatch, kind):
    from PyQt5.QtCore import QCoreApplication, QEvent
    from PyQt5.QtGui import QImage
    from PyQt5.QtTest import QTest
    from tool.project_access import enroll
    from visualizers import illustration_visualizer as illustration

    preferences = {}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: preferences.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: preferences.__setitem__(key, value))
    monkeypatch.setattr(illustration, "IllustrationPane", lambda *args, **kwargs: selection_pane)
    monkeypatch.setattr(illustration, "_IllIpcServer", Mock())
    enroll(tmp_path, approved=True)
    window = illustration.IllustrationWindow(str(tmp_path), media_type="movie")
    window.show()
    window.activateWindow()
    selection_pane.select_source_tab(kind)
    QTest.qWait(150)
    image = QImage(840, 420, QImage.Format_RGBA8888)
    image.fill(Qt.red)
    for browser in (selection_pane._browser_sil, selection_pane._browser_eng):
        browser._resize_timer.stop()
        browser._page_index = 1
        browser._grid_page_size = browser._page_size
        browser._total_items = browser._page_size + len(browser._filtered_items)
        browser._selected_index = browser._page_size + 2
        for index, cell in enumerate(browser._cells):
            browser._filtered_items[index]["human_best"] = True
            cell.set_highlighted(True)
            cell.set_selected(index == 2)
            cell.set_zoom(browser._zoom_manager.zoom())
            cell.set_image(image)
        browser._source.set_selection_filter(True)
        if browser is selection_pane._browser_sil:
            browser._source.set_engraving_filter(False)
    selection_pane._on_selection_changed(selection_pane._browser.currentItem())
    yield window, preferences
    window.close()
    selection_pane._browser_stack.setParent(None)
    selection_pane._side_scroll.setParent(None)
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.parametrize("kind", ["silhouettes", "engravings"])
@pytest.mark.parametrize("focus", ["window", "browser", "thumbnail"])
def test_illustration_keyboard_zoom_preserves_loaded_page(
    zoom_window, app, monkeypatch, kind, focus,
):
    from PyQt5.QtTest import QSignalSpy, QTest

    window, preferences = zoom_window
    pane = window._catalog
    pane.select_source_tab(kind)
    browser = pane._browser
    other = pane._browser_eng if kind == "silhouettes" else pane._browser_sil
    manager = browser._zoom_manager
    cells = list(browser._cells)
    records = list(browser._filtered_items)
    record = browser.currentItem()
    capacity = browser._page_size
    selected = browser._selected_index
    target = {"window": window, "browser": browser, "thumbnail": cells[2]}[focus]
    target.setFocus()
    app.processEvents()
    assert app.focusWidget() is target
    forbidden = Mock()
    monkeypatch.setattr(browser._source, "page", forbidden)
    monkeypatch.setattr(browser._source, "thumbnail_path", forbidden)
    monkeypatch.setattr(browser, "_start_loader", forbidden)
    monkeypatch.setattr(browser, "_rebuild_grid", forbidden)
    monkeypatch.setattr(pane, "_count_pending_engravings", forbidden)
    monkeypatch.setattr(pane, "_update_eng_buttons", forbidden)
    changed = QSignalSpy(manager.zoomChanged)
    selected_signals = QSignalSpy(browser.selectionChanged)
    original = manager.zoom()
    expected = original
    other_zoom = other._zoom_manager.zoom()
    initial_pixels = cells[2].pixmap().toImage()
    for key, modifiers, delta in (
        (Qt.Key_Plus, Qt.ControlModifier, 0.4),
        (Qt.Key_Equal, Qt.ControlModifier, 0.4),
        (Qt.Key_Minus, Qt.ControlModifier, -0.4),
        (Qt.Key_Plus, Qt.ControlModifier | Qt.ShiftModifier, 0.4),
    ):
        QTest.keyClick(app.focusWidget(), key, modifiers)
        app.processEvents()
        expected += delta
        assert manager.zoom() == pytest.approx(expected)
        assert cells[2].width() == round(browser._thumb_size * expected)
        assert cells[2].pixmap().width() == cells[2].width()
        assert cells[2].pixmap().height() == cells[2].width() // 2
        assert preferences[f"illustration_browser_zoom_{kind}"] == pytest.approx(expected)
        assert other._zoom_manager.zoom() == other_zoom
        assert browser._cells == cells
        assert browser._filtered_items == records
        assert browser.currentItem() is record
        assert browser._page_index == 1
        assert browser._page_size == capacity
        assert browser._selected_index == selected
        assert browser._source._selection_filter is True
        assert browser._source._engraving_filter is (False if kind == "silhouettes" else None)
        assert all(cell._highlighted for cell in cells)
        assert cells[2]._selected
        assert pane._current_rec is record
    assert len(changed) == 4
    QTest.keyClick(app.focusWidget(), Qt.Key_0, Qt.ControlModifier)
    QTest.qWait(150)
    assert manager.zoom() == pytest.approx(original)
    assert cells[2].pixmap().toImage() == initial_pixels
    assert len(changed) == 5
    assert not selected_signals
    forbidden.assert_not_called()


@pytest.mark.parametrize("kind", ["silhouettes", "engravings"])
def test_illustration_zoom_buttons_wheel_limits_and_curation(
    zoom_window, app, monkeypatch, kind,
):
    from PyQt5.QtCore import QPoint, QPointF
    from PyQt5.QtGui import QWheelEvent
    from PyQt5.QtTest import QSignalSpy, QTest
    from PyQt5.QtWidgets import QPushButton

    window, _ = zoom_window
    pane = window._catalog
    pane.select_source_tab(kind)
    browser = pane._browser
    manager = browser._zoom_manager
    plus, minus = (
        next(button for button in window.findChildren(QPushButton)
             if button.text() == text and button.isVisible())
        for text in ("Zoom +", "Zoom -")
    )
    changed = QSignalSpy(manager.zoomChanged)
    original = manager.zoom()
    QTest.mouseClick(plus, Qt.LeftButton)
    assert manager.zoom() == pytest.approx(original + 0.4)
    QTest.mouseClick(minus, Qt.LeftButton)
    assert manager.zoom() == pytest.approx(original)
    for target in (browser._scroll.viewport(), browser._grid_widget, browser._cells[2]):
        wheel = QWheelEvent(
            QPointF(target.rect().center()),
            QPointF(target.mapToGlobal(target.rect().center())),
            QPoint(), QPoint(0, 120), Qt.NoButton,
            Qt.ControlModifier, Qt.NoScrollPhase, False,
        )
        QApplication.sendEvent(target, wheel)
        assert wheel.isAccepted()
    assert manager.zoom() == pytest.approx(original + 1.2)
    assert len(changed) == 5
    browser.setFocus()
    for limit, key, button in (
        (manager._min, Qt.Key_Minus, minus),
        (manager._max, Qt.Key_Plus, plus),
    ):
        manager.set_zoom(limit)
        before = len(changed)
        QTest.keyClick(app.focusWidget(), key, Qt.ControlModifier)
        assert manager.zoom() == limit
        assert len(changed) == before
        assert not button.isEnabled()
    app.processEvents()
    cell = browser._cells[2]
    visible = cell.mapTo(browser._scroll.viewport(), cell.rect().center())
    assert browser._scroll.viewport().rect().contains(visible)
    scroll = browser._scroll.verticalScrollBar()
    before_scroll = scroll.value()
    viewport = browser._scroll.viewport()
    wheel = QWheelEvent(
        QPointF(viewport.rect().center()), QPointF(viewport.mapToGlobal(viewport.rect().center())),
        QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
    )
    QApplication.sendEvent(viewport, wheel)
    assert manager.zoom() == manager._max
    assert scroll.value() > before_scroll
    QTest.keyClick(app.focusWidget(), Qt.Key_Right)
    assert browser.currentItem() is browser._filtered_items[3]
    cell = browser._cells[3]
    assert viewport.rect().contains(cell.mapTo(viewport, cell.rect().center()))
    current = browser.currentItem()
    following = browser._filtered_items[4]
    monkeypatch.setattr("services.silhouette_curation.unmark_best",
                        lambda rec, **kwargs: rec.update(human_best=False))
    monkeypatch.setattr("services.illustration_index.load_index", Mock(return_value={"status": "ready"}))
    monkeypatch.setattr(browser._source, "page", Mock(return_value={
        "records": [rec for rec in browser._filtered_items if rec is not current],
        "total": browser._total_items - 1, "status": "ready",
    }))
    monkeypatch.setattr(browser, "_rebuild_keyword_combo", Mock())
    retained = browser._cells[4]
    QTest.keyClick(app.focusWidget(), Qt.Key_Return)
    assert not current["human_best"]
    assert browser.currentItem() is following
    assert browser._cells[3] is retained
    assert retained.width() == round(browser._thumb_size * manager.zoom())


@pytest.mark.parametrize("kind", ["silhouettes", "engravings"])
def test_illustration_zoom_preserves_page_query_bounds(zoom_window, app, monkeypatch, kind):
    from PyQt5.QtTest import QTest

    window, _ = zoom_window
    browser = window._catalog._browser
    capacity = browser._page_size
    records = list(browser._filtered_items)
    page = Mock(return_value={
        "records": records, "total": browser._total_items, "status": "ready",
    })
    monkeypatch.setattr(browser._source, "page", page)
    monkeypatch.setattr(browser._source, "thumbnail_path", Mock(return_value=None))
    monkeypatch.setattr(browser, "_start_loader", Mock())
    browser._index_status = {"status": "ready"}
    browser.setFocus()
    QTest.keyClick(app.focusWidget(), Qt.Key_Plus, Qt.ControlModifier)
    page.assert_not_called()
    QTest.keyClick(app.focusWidget(), Qt.Key_Left, Qt.ShiftModifier)
    app.processEvents()
    assert page.call_count == 1
    assert page.call_args.kwargs["offset"] == 0
    assert page.call_args.kwargs["limit"] == capacity
    assert browser._page_index == 0
    assert browser.currentItem() is records[0]
    assert browser._cells[0].width() == round(browser._thumb_size * browser._zoom_manager.zoom())


def test_illustration_zoom_preferences_restore_and_loader_resolution(app, tmp_path, monkeypatch):
    from PyQt5.QtGui import QImage
    from visualizers.components.thumbnail_cell import ThumbnailCell

    preferences = {"fixture_zoom": 2.2}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: preferences.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: preferences.__setitem__(key, value))
    image = QImage(960, 480, QImage.Format_RGBA8888)
    image.fill(Qt.red)
    path = tmp_path / "thumb.png"
    assert image.save(str(path))
    source = _MemorySource(str(tmp_path))
    monkeypatch.setattr(source, "thumbnail_path", Mock(return_value=path))
    browser = IllustrationBrowser(source, auto_load=False, thumb_size=120, zoom_pref_key="fixture_zoom")
    try:
        assert browser._zoom_manager.zoom() == 2.2
        browser._filtered_items = [{"path": tmp_path / "fixture.json"}]
        cell = ThumbnailCell(index=0, size=120)
        browser._cells.append(cell)
        browser.request_reflow()
        browser._start_loader()
        assert browser._loader.wait(1000)
        app.processEvents()
        assert cell._qimg.width() == 840
        assert cell.width() == 264
        assert cell.pixmap().width() == 264
        source.thumbnail_path.reset_mock()
        browser._zoom_manager.set_zoom(7)
        assert cell.pixmap().width() == 840
        source.thumbnail_path.assert_not_called()
        browser._zoom_manager.set_zoom(1)
        assert cell.pixmap().width() == 120
        assert preferences["fixture_zoom"] == 1
        tiny = QImage(16, 8, QImage.Format_RGBA8888)
        tiny.fill(Qt.red)
        cell.set_image(tiny)
        browser._zoom_manager.set_zoom(2)
        assert cell.pixmap().size().width() == 240
        assert cell.pixmap().size().height() == 120
    finally:
        browser._stop_loader(wait_ms=1000)
        browser.deleteLater()
    preferences["fixture_zoom"] = 99
    restored = IllustrationBrowser(source, auto_load=False, zoom_pref_key="fixture_zoom")
    try:
        assert restored._zoom_manager.zoom() == restored._zoom_manager._max
    finally:
        restored.deleteLater()


@pytest.mark.parametrize("kind", ["silhouettes", "engravings"])
def test_item_navigation_reuses_page_without_batch_or_resource_work(selection_pane, monkeypatch, kind):
    from PyQt5.QtCore import QEvent
    from PyQt5.QtGui import QKeyEvent
    from PyQt5.QtTest import QTest

    pane = selection_pane
    pane.select_source_tab(kind)
    browser = pane._browser
    cells = tuple(browser._cells)
    changes = []
    browser.selectionChanged.connect(changes.append)
    annotation = Mock(side_effect=AssertionError("Hidden annotation loaded"))
    monkeypatch.setattr(pane, "_source_annotation_for_record", annotation)
    for method in ("_rebuild_grid", "_query_current_page"):
        monkeypatch.setattr(browser, method, Mock(side_effect=AssertionError("Selection rebuilt a page")))
    monkeypatch.setattr(browser._source, "thumbnail_path", Mock(side_effect=AssertionError("Selection reconstructed a thumbnail")))
    monkeypatch.setattr(browser._source, "records", Mock(side_effect=AssertionError("Selection materialized the Best set")))
    QTest.mouseClick(cells[0], Qt.LeftButton)
    for _ in range(3):
        for key in (Qt.Key_Right, Qt.Key_Left):
            for _ in range(7):
                pane.keyPressEvent(QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, "", True))
    assert len(changes) == 43
    assert browser.currentItem() is browser._filtered_items[0]
    assert pane._current_rec is browser.currentItem()
    assert _visible_text(pane._meta_rows["label"]) == "bird 0"
    assert tuple(browser._cells) == cells
    assert pane._active_best_btn.isEnabled()
    pane._count_pending_engravings.assert_not_called()
    annotation.assert_not_called()
    if kind == "engravings":
        pane._lookup_engravings.assert_not_called()


def test_double_click_activates_without_repeating_selection(selection_pane):
    browser = selection_pane._browser_sil
    browser.itemActivated.disconnect()
    changes, activations = [], []
    browser.selectionChanged.connect(changes.append)
    browser.itemActivated.connect(activations.append)
    browser._on_cell_clicked(1)
    browser._on_cell_double_clicked(1)
    assert len(changes) == len(activations) == 1
    browser._on_cell_double_clicked(2)
    assert len(changes) == len(activations) == 2


@pytest.mark.parametrize("kind, labels", [
    ("silhouettes", ["<All Silhouettes>", "Marked", "Unmarked"]),
    ("engravings", ["<All Engravings>", "Selected", "Unselected"]),
])
def test_selection_dropdown_preserves_combined_zero_match_filters(selection_pane, monkeypatch, app, kind, labels):
    from PyQt5.QtWidgets import QComboBox

    pane = selection_pane
    pane.select_source_tab(kind)
    browser = pane._browser
    combo = next(c for c in pane.findChildren(QComboBox) if c.itemText(0) == labels[0])
    assert [combo.itemText(i) for i in range(combo.count())] == labels
    assert combo.currentData() is None
    browser._has_completed_catalog_load = True
    for control, value in ((browser._item_combo, "film"), (browser._field_combo, "animals"),
                           (browser._letter_combo, "B"), (browser._keyword_combo, "bird")):
        control.blockSignals(True)
        control.addItem(value, value)
        control.setCurrentIndex(control.count() - 1)
        control.blockSignals(False)
    monkeypatch.setattr(browser._source, "facets", Mock(return_value={"labels": []}))
    page = Mock(return_value={"status": "ready", "usable": True, "total": 0, "records": []})
    monkeypatch.setattr(browser._source, "page", page)
    browser._page_index = 5
    for index, value in ((1, True), (2, False), (0, None)):
        combo.setCurrentIndex(index)
        _finish_selection_filters(browser, app)
        assert browser._source._selection_filter is value
        assert browser._page_index == 0
        assert browser.currentItem() is None
        assert page.call_args.kwargs == {
            "title": "film", "field": "animals", "letter": "B", "label": "bird",
            "offset": 0, "limit": browser._page_size,
        }
        assert browser._keyword_combo.currentData() == "bird"
        assert browser._keyword_combo.currentText() == "bird  (0)"


def test_engraving_state_dropdown_combines_with_marking_and_vocabulary(selection_pane, monkeypatch, app):
    from PyQt5.QtWidgets import QComboBox

    pane = selection_pane
    browser = pane._browser_sil
    browser._has_completed_catalog_load = True
    state = next(c for c in pane.findChildren(QComboBox) if c.itemText(0) == "<All States>")
    assert [state.itemText(i) for i in range(state.count())] == ["<All States>", "Engraved", "Not Engraved"]
    assert state.currentData() is None
    for combo, value in ((browser._item_combo, "film"), (browser._field_combo, "objects"),
                         (browser._letter_combo, "F"), (browser._keyword_combo, "field")):
        combo.blockSignals(True)
        combo.addItem(value, value)
        combo.setCurrentIndex(combo.count() - 1)
        combo.blockSignals(False)
    monkeypatch.setattr(browser._source, "facets", Mock(return_value={"labels": []}))
    page = Mock(return_value={"status": "ready", "usable": True, "total": 0, "records": []})
    monkeypatch.setattr("services.illustration_index.query_page", page)
    browser.set_selection_filter(True)
    _finish_selection_filters(browser, app)
    for index, value in ((2, False), (1, True), (0, None)):
        state.setCurrentIndex(index)
        _finish_selection_filters(browser, app)
        filters = page.call_args.kwargs
        assert filters["human_best"] is True
        assert filters["engraved"] is value
        assert filters["engraving_mode"] == "frame"
        assert {key: filters[key] for key in ("title", "field", "letter", "label")} == {
            "title": "film", "field": "objects", "letter": "F", "label": "field",
        }
        assert pane._best_btn.text() == "Mark"


@pytest.mark.parametrize("event", ["single", "batch", "delete"])
def test_link_changes_refresh_active_engraving_filter(selection_pane, monkeypatch, event):
    pane = selection_pane
    pane._sil_source.set_engraving_filter(False)
    refresh = Mock()
    monkeypatch.setattr(pane._browser_sil, "refresh_selection", refresh)
    callbacks = {"single": pane._on_eng_gen_finished, "batch": pane._on_eng_batch_finished,
                 "delete": pane._on_delete_finished}
    callbacks[event](True, "")
    refresh.assert_called_once_with(force=True)


def test_pending_count_uses_running_batch_scope_not_browse_filters(selection_pane, monkeypatch):
    pane = selection_pane
    pane._browser_sil._media_type = "gameplay"
    pane._eng_batch_running = True
    pane._eng_batch_media = "movie"
    pending = Mock(return_value={"total": 7})
    monkeypatch.setattr("services.engraving_batch.query_pending_silhouettes", pending)
    assert IllustrationPane._count_pending_engravings(pane) == 7
    pending.assert_called_once_with(pane._project_path, "movie", mode="frame", count_only=True)
    assert "in the movie scope" in pane._eng_batch_btn.toolTip()
    pane._eng_batch_running = False


def test_all_media_generation_dispatches_both_scopes(selection_pane, monkeypatch):
    from services.illustration_index import ALL_MEDIA

    pane = selection_pane
    pane._browser_sil._media_type = ALL_MEDIA
    monkeypatch.setattr(pane, "_count_pending_engravings", Mock(return_value=2))
    worker = Mock()
    factory = Mock(return_value=worker)
    monkeypatch.setattr("visualizers.illustration_visualizer._BatchEngravingWorker", factory)
    pane._start_batch_generation()
    command = factory.call_args.args[0]
    assert command[command.index("--media") + 1] == "both"
    assert pane._eng_batch_media == ALL_MEDIA
    pane._eng_count_timer.stop()
    pane._eng_batch_worker = None
    pane._eng_batch_running = False


def test_hidden_silhouette_refresh_does_not_replace_active_engraving_inspector(selection_pane):
    pane = selection_pane
    pane.select_source_tab("engravings")
    pane._browser_eng._on_cell_clicked(2)
    record = pane._current_rec
    pane._browser_sil.navigationStarted.emit()
    pane._browser_sil.selectionChanged.emit(pane._browser_sil._filtered_items[0])
    assert pane._current_rec is record
    assert _visible_text(pane._meta_rows["label"]) == record["label"]


@pytest.mark.parametrize("kind", ["silhouettes", "engravings"])
@pytest.mark.parametrize("predicate", [True, False])
@pytest.mark.parametrize("count, selected", [(6, 1), (6, 3), (5, 4), (6, 5), (1, 0)])
def test_filtered_curation_reuses_cells_and_preserves_navigation(
    selection_pane, writable, monkeypatch, app, kind, predicate, count, selected,
):
    from PyQt5.QtCore import QEvent
    from PyQt5.QtGui import QImage, QKeyEvent
    from PyQt5.QtWidgets import QComboBox
    from data.resource_storage import ResourceStore
    from services.illustration_index import load_index, query_page, rebuild_index
    from services.resource_publication import publish_resource
    from visualizers.components.illustration_source import EngravingSource
    from test_resource_storage import _engraving_draft

    project, registry, instance, content, image = writable
    for index in range(count):
        if index:
            instance = ResourceStore(project, registry, approved=True).register_extractions([
                {**content, "registration_key": f"{index + 2:064x}"},
            ])[0][1]
        metadata = {**content, "instance_id": instance, "human_best": predicate}
        if kind == "engravings":
            metadata = _engraving_draft((project, registry, instance, metadata, image))
        publish_resource(project, registry, instance, kind, metadata, image,
                         mode="frame" if kind == "engravings" else "", approved=True)
    rebuild_index(project, kind, "movie")
    original = query_page(project, kind, "movie")["records"]
    pane = selection_pane
    pane._project_path = str(project)
    pane.select_source_tab(kind)
    browser = pane._browser
    source = (SilhouetteSource if kind == "silhouettes" else EngravingSource)(str(project))
    browser._source = source
    source.reload("movie")
    browser._index_status = load_index(project, kind, "movie")
    browser._has_completed_catalog_load = True
    browser._media_type = "movie"
    monkeypatch.setattr(IllustrationBrowser, "_page_size", property(lambda self: 4))
    thumbnails = Mock()
    monkeypatch.setattr(browser, "_start_loader", thumbnails)
    if kind == "silhouettes":
        state = next(c for c in pane.findChildren(QComboBox) if c.itemText(0) == "<All States>")
        state.setCurrentIndex(2)
        _finish_selection_filters(browser, app)
    combo = next(c for c in pane.findChildren(QComboBox)
                 if c.itemText(0) == ("<All Silhouettes>" if kind == "silhouettes" else "<All Engravings>"))
    combo.setCurrentIndex(1 if predicate else 2)
    _finish_selection_filters(browser, app)
    assert len(browser._cells) == min(count, 4), (
        browser._index_status, browser._filtered_items,
        [c.currentData() for c in (browser._item_combo, browser._field_combo,
                                  browser._letter_combo, browser._keyword_combo)],
    )
    if selected >= 4:
        browser._on_next_page()
        app.processEvents()
    browser._on_cell_clicked(selected % 4)
    removed = browser.currentItem()
    assert removed["instance_id"] == original[selected]["instance_id"]
    old_cells = {str(rec["path"]): cell for rec, cell in zip(browser._filtered_items, browser._cells)}
    for cell in old_cells.values():
        pixels = QImage(2, 2, QImage.Format_ARGB32)
        pixels.fill(Qt.black)
        cell.set_image(pixels)
    thumbnails.reset_mock()
    page = Mock(wraps=source.page)
    monkeypatch.setattr(source, "page", page)
    rebuild_grid = browser._rebuild_grid
    for owner, method in ((browser, "_rebuild_grid"), (source, "reload"), (source, "records")):
        monkeypatch.setattr(owner, method, Mock(side_effect=AssertionError(f"Curation called {method}")))
    monkeypatch.setattr("services.illustration_index.rebuild_index",
                        Mock(side_effect=AssertionError("Curation rebuilt an index")))
    if selected == 1:
        pane._active_best_btn.click()
    else:
        pane.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
    _finish_selection_filters(browser, app)
    remaining = original[:selected] + original[selected + 1:]
    assert browser._total_items == count - 1
    assert browser._page_index == (min(selected, count - 2) // 4 if remaining else 0)
    assert browser._prev_btn.isEnabled() is (browser._page_index > 0)
    assert browser._next_btn.isEnabled() is (browser._page_index < max(0, (count - 2) // 4))
    assert load_index(project, kind, "movie")["status"] == "ready"
    assert query_page(project, kind, "movie", human_best=not predicate)["total"] == 1
    assert all(call.kwargs["limit"] == 4 for call in page.call_args_list)
    assert page.call_count == (2 if selected == 4 else 1)
    for rec, cell in zip(browser._filtered_items, browser._cells):
        if str(rec["path"]) in old_cells:
            assert cell is old_cells[str(rec["path"])]
    if remaining:
        target = remaining[min(selected, len(remaining) - 1)]
        assert browser.currentItem()["instance_id"] == target["instance_id"]
        assert pane._current_rec is browser.currentItem()
        assert pane._active_best_btn.isChecked() is predicate
        if selected < 4 and count > 4:
            thumbnails.assert_called_once_with([3])
        elif selected == 5:
            thumbnails.assert_not_called()
        before = page.call_count
        browser.navigate_grid(-1, 0)
        from PyQt5.QtTest import QTest
        QTest.mouseClick(browser._cells[-1], Qt.LeftButton)
        assert browser.currentItem() is browser._filtered_items[-1]
        assert page.call_count == before
    else:
        assert browser.currentItem() is None
        assert pane._current_rec is None
        assert not pane._active_best_btn.isEnabled()
        assert browser._cells == []
    assert browser._keyword_combo.isEnabled()
    if remaining:
        assert browser._keyword_combo.itemText(browser._keyword_combo.findData("field")) == f"field  ({count - 1})"
    assert browser._keyword_loader is None
    assert not browser._loading_bar._active
    if not remaining:
        from PyQt5.QtTest import QSignalSpy
        from visualizers.components.illustration_source import record_identity

        monkeypatch.setattr(browser, "_rebuild_grid", rebuild_grid)
        finished = QSignalSpy(browser.navigationFinished)
        browser.navigate_to_record(record_identity(removed, kind))
        assert finished or finished.wait(1000)
        assert list(finished[-1]) == [""]
        assert browser.currentItem()["instance_id"] == removed["instance_id"]
        assert browser._source._selection_filter is None
        assert combo.currentIndex() == 0
        assert browser._source._engraving_filter is None


def test_failed_filtered_curation_keeps_item_and_reports_error(selection_pane, monkeypatch):
    pane = selection_pane
    browser = pane._browser_sil
    browser._source.set_selection_filter(True)
    browser._filtered_items[0]["human_best"] = True
    browser._on_cell_clicked(0)
    record = browser.currentItem()
    cells = tuple(browser._cells)
    monkeypatch.setattr("services.silhouette_curation.unmark_best", Mock(side_effect=OSError("fixture failure")))
    warning = Mock()
    monkeypatch.setattr("visualizers.illustration_visualizer.QMessageBox.warning", warning)
    monkeypatch.setattr(browser, "_query_current_page", Mock(side_effect=AssertionError("Failed edit changed page")))
    pane._toggle_best()
    assert browser.currentItem() is record
    assert record["human_best"]
    assert tuple(browser._cells) == cells
    assert warning.call_args.args[2] == "fixture failure"


def test_refresh_only_keywords_survive_item_navigation_without_rebuilding(selection_pane, monkeypatch):
    pane = selection_pane
    browser = pane._browser_sil
    monkeypatch.setattr(browser._source, "facets", Mock(return_value={
        "labels": [{"label": f"bird {index:03d}", "count": 1} for index in range(205)],
    }))
    with patch.object(_KeywordLoader, "start"):
        browser._rebuild_keyword_combo(refresh_only=True)
    worker = browser._keyword_loader
    worker.run()
    browser._on_keywords_loaded()
    browser._keyword_population_timer.stop()
    browser._append_keyword_batch()
    browser._keyword_population_timer.stop()
    assert browser._keyword_combo.count() == 101
    browser._on_cell_clicked(1)
    monkeypatch.setattr(browser, "_rebuild_grid", Mock(side_effect=AssertionError("Counts rebuilt cells")))
    browser._append_keyword_batch()
    browser._keyword_population_timer.stop()
    browser._append_keyword_batch()
    assert browser._keyword_combo.count() == 206
    assert browser._keyword_combo.isEnabled()
    assert pane._current_rec is browser._filtered_items[1]


def test_collapsed_annotation_loads_only_latest_selection_when_expanded(selection_pane, monkeypatch):
    pane = selection_pane
    load = Mock(side_effect=lambda rec: ({"objects": [rec["label"]]}, ""))
    monkeypatch.setattr(pane, "_source_annotation_for_record", load)
    pane._browser_sil._on_cell_clicked(1)
    pane._browser_sil._on_cell_clicked(2)
    load.assert_not_called()
    pane._sil_annotation_section.set_expanded(True)
    assert load.call_count == 1
    assert pane._sil_annotation_table.item(0, 1).text() == "bird 2"
    pane._browser_sil._on_cell_clicked(3)
    assert load.call_count == 2
    assert pane._sil_annotation_table.item(0, 1).text() == "bird 3"
    pane._count_pending_engravings.assert_not_called()


def test_relationship_result_drives_tools_and_discards_superseded_selection(selection_pane, monkeypatch):
    pane = selection_pane
    monkeypatch.setattr(pane, "_lookup_engravings", IllustrationPane._lookup_engravings.__get__(pane))
    monkeypatch.setattr(_CatalogLoader, "start", Mock())
    pane._browser_sil._on_cell_clicked(1)
    first = pane._relationship_loader
    assert not pane._eng_gen_btn.isEnabled()
    pane._browser_sil._on_cell_clicked(2)
    second = pane._relationship_loader
    assert first._cancelled
    first.result_destination = {"choices": [{"mode": "frame"}]}
    first.loaded.emit()
    assert pane._relationship_loader is second
    assert not pane._eng_viz_btn.isEnabled()
    second.result_destination = {"choices": [{"mode": "frame", "status": "generated"}]}
    second.loaded.emit()
    assert pane._eng_gen_btn.text() == "Linked"
    assert not pane._eng_gen_btn.isEnabled()
    assert pane._eng_viz_btn.isEnabled()
    assert _CatalogLoader.start.call_count == 2
    pane._count_pending_engravings.assert_not_called()
    pane._browser_sil._on_cell_clicked(3)
    third = pane._relationship_loader
    third.result_destination = {"choices": [{"mode": "isolated", "status": "generated"}]}
    third.loaded.emit()
    assert pane._eng_gen_btn.text() == "Engrave"
    assert pane._eng_gen_btn.isEnabled()
    assert pane._eng_viz_btn.isEnabled()


def test_page_navigation_keeps_bounded_page_query(selection_pane, monkeypatch, app):
    pane = selection_pane
    browser = pane._browser_sil
    monkeypatch.setattr(IllustrationBrowser, "_page_size", property(lambda self: 4))
    records = browser._filtered_items[4:]
    page = Mock(return_value={"status": "ready", "total": 8, "records": records})
    monkeypatch.setattr(browser._source, "page", page)
    monkeypatch.setattr(browser._source, "thumbnail_path", lambda rec: None)
    monkeypatch.setattr(browser, "_start_loader", Mock())
    browser._index_status = {"status": "ready"}
    browser._on_next_page()
    app.processEvents()
    assert browser._page_index == 1
    page.assert_called_once()
    assert page.call_args.kwargs["offset"] == page.call_args.kwargs["limit"] == 4
    assert len(browser._cells) == 4
    browser._on_cell_clicked(1)
    assert pane._current_rec is records[1]
    pane._count_pending_engravings.assert_not_called()


def test_visible_registered_annotation_resolves_once(selection_pane, writable, monkeypatch):
    from data import resource_locations
    from services.resource_publication import publish_resource
    from services.resource_resolution import indexed_publications

    pane = selection_pane
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    record = indexed_publications(project, "silhouettes", "movie", registry=registry)[0]
    resolve = Mock(wraps=resource_locations.resolve_annotation)
    monkeypatch.setattr(resource_locations, "resolve_annotation", resolve)
    monkeypatch.setattr("data.annotate.get_annotation_json_path", Mock(side_effect=AssertionError("Resolved twice")))
    pane._sil_annotation_section.set_expanded(True)
    pane._browser_sil._filtered_items = [record]
    pane._browser_sil._on_cell_clicked(0)
    assert resolve.call_count == 1
    assert pane._sil_annotation_table.item(0, 1).text() == "field"
    assert _visible_text(pane._sil_meta_rows["shot"]) == content["shot_id"]
    pane._count_pending_engravings.assert_not_called()


def test_selected_enter_after_navigation_preserves_canonical_engraving(selection_pane, writable):
    from PyQt5.QtCore import QEvent
    from PyQt5.QtGui import QKeyEvent
    from services.resource_publication import publish_resource
    from services.resource_resolution import indexed_publications, resolve_engraving
    from test_resource_storage import _engraving_draft

    project, registry, instance, _, image = writable
    draft = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", draft, image, mode="frame", approved=True)
    pane = selection_pane
    pane.select_source_tab("engravings")
    record = indexed_publications(project, "engravings", "movie", registry=registry)[0]
    pane._browser_eng._filtered_items = [record]
    pane._browser_eng._on_cell_clicked(0)
    before = record["output_png"].read_bytes()
    for selected in (True, False):
        pane.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        current = resolve_engraving(project, instance, registry=registry)
        assert bool(current["record"].get("human_best")) is selected
        assert pane._eng_best_btn.isChecked() is selected
        assert current["image"].read_bytes() == before
    pane._count_pending_engravings.assert_not_called()


def test_navigation_retains_shotlist_and_segmentation_targets(selection_pane, monkeypatch):
    pane = selection_pane
    pane._browser_sil._on_cell_clicked(3)
    record = pane._current_rec
    shotlist = Mock()
    explorer = Mock()
    monkeypatch.setattr("visualizers.shot_visualizer.open_at_shot", shotlist)
    monkeypatch.setattr("visualizers.segmentation_visualizer.SAMExplorer", Mock(return_value=explorer))
    assert pane._shotlist_btn.isEnabled() and pane._sam_btn.isEnabled()
    pane._open_in_shotlist()
    pane._open_sam_explorer()
    assert shotlist.call_args.args == (pane._project_path, record["filename"], "movie")
    assert shotlist.call_args.kwargs["shot_id"] == record["shot_id"]
    explorer.navigate_to.assert_called_once_with(record["filename"], record["shot_id"], concept=record["label"])


@pytest.mark.parametrize("event", ["catalog", "single", "batch", "delete"])
def test_batch_totals_refresh_at_dependency_events(selection_pane, event):
    pane = selection_pane
    if event == "catalog":
        pane._browser_sil.catalogReloaded.emit()
    else:
        callback = {
            "single": pane._on_eng_gen_finished,
            "batch": pane._on_eng_batch_finished,
            "delete": pane._on_delete_finished,
        }[event]
        callback(True, "")
    pane._count_pending_engravings.assert_called_once()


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
    assert pane._best_btn.text() == "Mark"
    assert pane._eng_best_btn.text() == "Select"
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
    assert command[2:] == ["engraving", "generate", "--source", str(source),
                           "--evidence", "contextual", "--link", "--verbose"]
    pane._start_batch_generation()
    command = batch.call_args.args[0]
    assert command[2:] == ["engraving", "batch", "--media", "movie",
                           "--evidence", "contextual", "--verbose", "--link"]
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
        "human_best": None,
        "engraved": None,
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