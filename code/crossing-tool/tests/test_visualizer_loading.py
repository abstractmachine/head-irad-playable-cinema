import json
from threading import Event
from time import monotonic, perf_counter

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QCoreApplication, QEvent, Qt, QThread
from PyQt5.QtGui import QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QScrollArea, QWidget

from visualizers import flipbook_visualizer as flipbook
from visualizers import mosaic_visualizer as mosaic
from visualizers import palette_visualizer as palette
from visualizers.components.aspect_grid import AspectGridWidget


@pytest.fixture
def app(monkeypatch):
    app = QApplication.instance() or QApplication([])
    values = {}
    existing = set(app.topLevelWidgets())
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: values.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: values.__setitem__(key, value))
    yield app, values
    for window in set(app.topLevelWidgets()) - existing:
        if not sip.isdeleted(window):
            window.close()
            window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def settle(predicate):
    deadline = monotonic() + 5
    while not predicate():
        assert monotonic() < deadline, "Expected asynchronous work did not finish"
        QTest.qWait(1)


@pytest.mark.parametrize("focus", ["window", "canvas", "viewport"])
@pytest.mark.parametrize("key,delta", [
    (Qt.Key_Plus, mosaic.ZOOM_STEP),
    (Qt.Key_Equal, mosaic.ZOOM_STEP),
    (Qt.Key_Minus, -mosaic.ZOOM_STEP),
])
def test_mosaic_keyboard_zoom_reuses_manager(tmp_path, app, monkeypatch, focus, key, delta):
    application, prefs = app
    monkeypatch.setattr(mosaic.MosaicVisualizer, "_request_shot_type_load", lambda self: None)
    window = mosaic.MosaicVisualizer(str(tmp_path))
    window.show()
    target = {"window": window, "canvas": window.canvas, "viewport": window.canvas.viewport()}[focus]
    target.setFocus()
    manager = window.canvas._zoom_manager
    before = manager.zoom()
    QTest.keyClick(target, key, Qt.ControlModifier)
    assert manager.zoom() == before + delta
    assert prefs[mosaic._ZOOM_PREF_KEY] == before + delta
    window.close()


@pytest.mark.parametrize("focus", ["window", "browser", "viewport"])
@pytest.mark.parametrize("key,delta", [
    (Qt.Key_Plus, flipbook._ZOOM_STEP),
    (Qt.Key_Equal, flipbook._ZOOM_STEP),
    (Qt.Key_Minus, -flipbook._ZOOM_STEP),
])
def test_flipbook_keyboard_zoom_reuses_manager(tmp_path, app, monkeypatch, focus, key, delta):
    _, prefs = app
    monkeypatch.setattr(flipbook.FlipbookVisualizerWindow, "_load_all_movies", lambda self: None)
    window = flipbook.FlipbookVisualizerWindow(str(tmp_path))
    window.show()
    browser = window._browser_page
    target = {"window": window, "browser": browser, "viewport": browser._scroll.viewport()}[focus]
    target.setFocus()
    before = browser.zoom_manager().zoom()
    QTest.keyClick(target, key, Qt.ControlModifier)
    assert browser.zoom_manager().zoom() == pytest.approx(before + delta)
    assert prefs[flipbook._zoom_key("movie")] == pytest.approx(before + delta)
    window.close()


def test_mosaic_explicit_destination_precedes_single_initial_request(tmp_path, app, monkeypatch):
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: [
        {"filename": "chosen.mp4", "title": "Chosen"},
    ])
    started = []
    monkeypatch.setattr(mosaic.VocabularyWorker, "start", lambda self: started.append(
        (self.media_type, self.scope, self.field),
    ))
    monkeypatch.setattr(mosaic.MosaicVisualizer, "_request_shot_type_load", lambda self: None)
    window = mosaic.MosaicVisualizer(
        str(tmp_path), media_type="gameplay", initial_title="chosen.mp4",
        initial_field="objects",
    )
    assert started == []
    assert window.movie_combo.currentData() == "chosen.mp4"
    window.show()
    QApplication.processEvents()
    assert started == [("gameplay", "chosen.mp4", "objects")]
    window.navigate_to(media_type="movie", field="wearing")
    QApplication.processEvents()
    assert started[-1] == ("movie", None, "wearing")
    assert len(started) == 2
    window.close()
    window.navigate_to(media_type="gameplay", field="text", filename="chosen.mp4")
    assert len(started) == 2
    window.show()
    QApplication.processEvents()
    assert started[-1] == ("gameplay", "chosen.mp4", "text")
    assert len(started) == 3


def test_mosaic_initial_type_and_field_issue_only_the_final_vocabulary_request(
    tmp_path, app, monkeypatch,
):
    types, facets, vocabulary = [], [], []
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: [
        {"filename": "chosen.mp4", "title": "Chosen"},
    ])
    monkeypatch.setattr(mosaic.ShotTypeWorker, "start", lambda self: types.append(self))
    monkeypatch.setattr(mosaic.ShotTypeFacetWorker, "start", lambda self: facets.append(self))
    monkeypatch.setattr(mosaic.VocabularyWorker, "start", lambda self: vocabulary.append(self))
    window = mosaic.MosaicVisualizer(
        str(tmp_path), media_type="gameplay", initial_title="chosen.mp4",
        initial_field="objects", shot_type="diegetic",
    )
    assert not types and not facets and not vocabulary
    window.show()
    assert window.movie_combo.currentData() == "chosen.mp4"
    assert len(types) == 1
    assert not facets and not vocabulary
    types[0].result_ready.emit([{"value": "diegetic"}])
    assert [worker.purpose for worker in facets] == ["fields"]
    facets[0].result_ready.emit({
        "purpose": "fields", "status": "ready", "fields": ["objects", "wearing"],
    })
    assert [(worker.purpose, worker.field) for worker in facets] == [
        ("fields", None), ("vocabulary", "objects"),
    ]
    assert all(worker.media_type == "gameplay" and worker.shot_type == "diegetic"
               for worker in facets)
    assert not vocabulary


def test_grid_factory_preserves_geometry_and_bounds_construction(app):
    area = QScrollArea()
    area.resize(800, 500)
    area.setWidgetResizable(True)
    grid = AspectGridWidget()
    area.setWidget(grid)
    area.verticalScrollBar().valueChanged.connect(grid.refresh_visible)
    grid.set_zoom(3)
    created = []

    def create(index):
        created.append(index)
        return QWidget()

    start = perf_counter()
    grid.set_item_factory(1200, create)
    assert not created
    area.show()
    settle(lambda: bool(grid.cells()) and not grid._population_timer.isActive())
    initial = set(created)
    assert len(initial) < 1200
    for index, cell in grid._indexed_cells.items():
        assert cell.geometry() == grid.item_rect(index)
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    settle(lambda: not grid._population_timer.isActive())
    assert 1199 in grid._indexed_cells
    assert len(grid.cells()) < 1200
    assert len(set(created) - initial) < 1200
    print(f"\nGrid fixture: 1200 records, {len(initial)} initial cells; "
          f"{len(grid.cells())} at end; GUI={perf_counter() - start:.4f}s")
    area.close()


def test_grid_batches_do_not_publish_or_relayout_growing_hierarchies(app, monkeypatch):
    area = QScrollArea()
    area.resize(800, 500)
    area.setWidgetResizable(True)
    grid = AspectGridWidget()
    area.setWidget(grid)
    area.show()
    QApplication.processEvents()
    reflows = []
    original = grid._reflow

    def reflow():
        reflows.append(1)
        original()

    monkeypatch.setattr(grid, "_reflow", reflow)
    grid.set_item_factory(120, lambda index: QWidget())
    grid._population_timer.stop()
    baseline = len(reflows)
    grid._append_cells()
    grid._population_timer.stop()
    assert len(grid.cells()) == 40
    assert all(cell.isHidden() for cell in grid.cells())
    grid._append_cells()
    grid._population_timer.stop()
    assert len(grid.cells()) == 80
    assert all(cell.isHidden() for cell in grid.cells())
    grid._append_cells()
    assert all(not cell.isHidden() for cell in grid.cells())
    assert len(reflows) == baseline
    area.close()


def test_interrupted_grid_reopen_resumes_only_missing_cells(app):
    area = QScrollArea()
    area.resize(800, 500)
    area.setWidgetResizable(True)
    grid = AspectGridWidget()
    area.setWidget(grid)
    area.show()
    QApplication.processEvents()
    constructed = []

    def create(index):
        constructed.append(index)
        return QWidget()

    grid.set_item_factory(120, create)
    grid._population_timer.stop()
    grid._append_cells()
    assert len(constructed) == 40
    area.close()
    assert not grid._population_timer.isActive()
    area.show()
    settle(lambda: not grid._population_timer.isActive())
    assert sorted(constructed) == list(range(120))
    assert all(not cell.isHidden() for cell in grid.cells())
    area.close()


def test_grid_factory_geometry_matches_existing_bulk_grid(app):
    areas = [QScrollArea(), QScrollArea()]
    grids = [AspectGridWidget(), AspectGridWidget()]
    for area, grid in zip(areas, grids):
        area.resize(800, 500)
        area.setWidgetResizable(True)
        area.setWidget(grid)
        area.show()
        grid.set_zoom(2)
    QApplication.processEvents()
    grids[0].set_cells([QWidget() for _ in range(120)])
    grids[1].set_item_factory(120, lambda index: QWidget())
    settle(lambda: not grids[1]._population_timer.isActive())
    QApplication.processEvents()
    assert grids[0].columns() == grids[1].columns()
    assert grids[0].minimumHeight() == grids[1].minimumHeight()
    for index, cell in enumerate(grids[0].cells()):
        assert cell.geometry() == grids[1].item_rect(index)
    for area in areas:
        area.close()


@pytest.fixture
def palette_data(tmp_path, monkeypatch):
    reads = []
    monkeypatch.setattr("data.metadata.get_metadata", lambda project, media_type="movie", **kw: [
        {"filename": "first.mp4", "title": "First"},
        {"filename": "second.mp4", "title": "Second"},
    ])

    def frames(project, filename, media_type):
        reads.append((media_type, filename, QThread.currentThread()))
        return [{"shot_id": f"{filename}@{index}", "image": str(tmp_path / "missing.png"),
                 "available": False} for index in range(120)]

    monkeypatch.setattr("services.palette_review.list_frames", frames)
    monkeypatch.setattr("services.palette_review.load_models",
                        lambda *args, **kwargs: pytest.fail("Implicit model initialization"))
    monkeypatch.setattr(palette._GenerationWorker, "start",
                        lambda *args: pytest.fail("Implicit generation"))
    monkeypatch.setattr(palette._MaskWorker, "start",
                        lambda *args: pytest.fail("Implicit segmentation"))
    return reads


def test_palette_restores_selected_scope_and_defers_inactive_grid(
    tmp_path, app, monkeypatch, palette_data,
):
    application, prefs = app
    prefs.update(palette_media_type="gameplay", palette_title_gameplay="second.mp4",
                 palette_frame_gameplay_second="unused", palette_mode="single")
    prefs["palette_frame_gameplay_second.mp4"] = "second.mp4@75"
    constructed = []
    decorated = []
    original = palette._FrameCell
    update_display = palette._update_frame_display

    def cell(*args):
        constructed.append(args[0])
        return original(*args)

    monkeypatch.setattr(palette, "_FrameCell", cell)

    def decorate(item, entry):
        decorated.append(item["shot_id"])
        update_display(item, entry)

    monkeypatch.setattr(palette, "_update_frame_display", decorate)
    window = palette.PaletteVisualizerWindow(str(tmp_path))
    assert palette_data == []
    window.show()
    settle(lambda: window._loaded)
    assert window.isVisible()
    assert window._media_type == "gameplay"
    assert window._filename == "second.mp4"
    assert window._current == 75
    assert [(media, name) for media, name, _ in palette_data] == [("gameplay", "second.mp4")]
    assert palette_data[0][2] is not application.thread()
    assert constructed == []
    assert decorated == ["second.mp4@75"]
    assert window._browser.canvas()._image is None
    window.set_mode("all")
    settle(lambda: not window._browser._grid._population_timer.isActive())
    assert constructed
    count = len(palette_data)
    from visualizers._window_helpers import raise_existing_window
    assert raise_existing_window("palette")
    QApplication.processEvents()
    assert len(palette_data) == count
    window.close()
    window.show()
    QApplication.processEvents()
    assert len(palette_data) == count
    assert window._current == 75
    window.close()
    restored = palette.PaletteVisualizerWindow(str(tmp_path))
    restored.show()
    settle(lambda: restored._loaded)
    assert restored._media_type == "gameplay"
    assert restored._filename == "second.mp4"
    assert restored.current_frame()["shot_id"] == "second.mp4@75"


@pytest.mark.parametrize("kind", ["palette", "flipbook"])
def test_window_shows_before_discovery_and_restarts_interrupted_load(
    tmp_path, app, monkeypatch, kind,
):
    entered, release = Event(), Event()
    calls = []

    def metadata(*args, **kwargs):
        calls.append(QThread.currentThread())
        entered.set()
        assert release.wait(5)
        return []

    monkeypatch.setattr("data.metadata.get_metadata", metadata)
    cls = palette.PaletteVisualizerWindow if kind == "palette" else flipbook.FlipbookVisualizerWindow
    window = cls(str(tmp_path))
    assert calls == []
    window.show()
    settle(entered.is_set)
    assert window.isVisible()
    assert window._loading
    assert calls[0] is not app[0].thread()
    release.set()
    window.close()
    QApplication.processEvents()
    assert not window._discovered
    window.show()
    settle(lambda: window._discovered)
    assert len(calls) == 2


def test_palette_error_is_reported_without_empty_success(tmp_path, app, monkeypatch):
    def metadata(*args, **kwargs):
        raise OSError("fixture read failure")

    monkeypatch.setattr("data.metadata.get_metadata", metadata)
    window = palette.PaletteVisualizerWindow(str(tmp_path))
    window.show()
    settle(lambda: not window._loading)
    assert not window._discovered
    assert window._info.labels()["state"].text().replace("\u200b", "") == "Error: fixture read failure"


def test_flipbook_only_joins_selected_title_and_reuses_loaded_book(tmp_path, app, monkeypatch):
    _, prefs = app
    prefs["flipbook_title_movie"] = "second.mp4"
    annotation = tmp_path / "annotations.json"
    annotation.write_text("[]")
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: [
        {"filename": "first.mp4", "title": "First"},
        {"filename": "second.mp4", "title": "Second"},
    ])
    monkeypatch.setattr("data.annotate.get_annotation_json_path", lambda *args: annotation)
    reads = []

    def load(project, filename, media_type, **kwargs):
        reads.append((filename, QThread.currentThread()))
        return {"filename": filename, "title": filename, "pages": [
            {"kind": "shot", "motif": f"page {index}"}
            for index in range(1200)
        ]}

    monkeypatch.setattr("generators.flipbook.load_flipbook_data", load)
    window = flipbook.FlipbookVisualizerWindow(str(tmp_path))
    assert reads == []
    window.show()
    settle(lambda: not window._loading and bool(reads))
    assert [name for name, _ in reads] == ["second.mp4"]
    assert reads[0][1] is not app[0].thread()
    assert window._current_idx == 1
    window._show_movie(0)
    settle(lambda: not window._loading)
    assert [name for name, _ in reads] == ["second.mp4", "first.mp4"]
    window._show_movie(1)
    assert not window._loading
    assert len(reads) == 2
    window.close()
    window.show()
    QApplication.processEvents()
    assert len(reads) == 2
    assert window._current_idx == 1
    exports = []
    monkeypatch.setattr("generators.flipbook.export_flipbook_pdf",
                        lambda pages, path, **kwargs: exports.append(pages))
    monkeypatch.setattr("subprocess.Popen", lambda *args, **kwargs: None)
    window._on_export_pdf()
    assert exports == [window._books[1][1]["pages"]]
    assert len(exports[0]) == 1200
    window._browser_page.zoom_manager().set_zoom(3)
    QApplication.processEvents()
    bar = window._browser_page._scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    position = bar.value()
    assert position > 0
    window.close()
    restored = flipbook.FlipbookVisualizerWindow(str(tmp_path))
    restored.show()
    settle(lambda: not restored._loading and bool(restored._books))
    QApplication.processEvents()
    assert restored._current_idx == 1
    restored_bar = restored._browser_page._scroll.verticalScrollBar()
    assert restored_bar.value() == restored_bar.maximum()
    assert restored_bar.value() > 0


def test_palette_decodes_only_visible_images_and_defers_native_canvas(
    tmp_path, app, monkeypatch, palette_data,
):
    _, prefs = app
    prefs["palette_browser_zoom_movie"] = 2
    started = []
    from visualizers.components.thumbnail_loader import ThumbnailLoader

    def start(loader):
        started.append((loader._size, list(loader._records)))

    monkeypatch.setattr(ThumbnailLoader, "start", start)
    window = palette.PaletteVisualizerWindow(str(tmp_path))
    window.show()
    settle(lambda: window._loaded and not window._browser._grid._population_timer.isActive())
    for item in window._frames:
        item["available"] = True
    window._browser._load_visible_images()
    visible = window._browser._grid.cells()
    assert started[-1][0] > 0
    assert len(started[-1][1]) == len(visible)
    assert len(visible) < len(window._frames)
    assert window._browser.canvas()._image is None
    size = started[-1][0]
    image = QImage(size, size, QImage.Format_RGB32)
    for cell in visible:
        window._browser._apply_thumbnail(cell, image, size)
    requests = len(started)
    window._browser._load_visible_images()
    assert len(started) == requests
    window._browser.zoom_manager().set_zoom(3)
    settle(lambda: not window._browser._grid._population_timer.isActive())
    assert started[-1][0] > size
    assert window._frames[0] in started[-1][1]
    window.set_mode("single")
    assert started[-1][0] == 0
    assert len(started[-1][1]) == 1
    assert started[-1][1][0] is window.current_frame()


@pytest.mark.parametrize("kind", ["palette", "flipbook"])
def test_stale_selected_title_delivery_cannot_replace_the_new_title(tmp_path, app, monkeypatch, kind):
    entered, release = Event(), Event()
    annotation = tmp_path / "annotations.json"
    annotation.write_text("[]")
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: [
        {"filename": "old.mp4", "title": "Old"}, {"filename": "new.mp4", "title": "New"},
    ])
    monkeypatch.setattr("data.annotate.get_annotation_json_path", lambda *args: annotation)

    def load(project, filename, media_type, **kwargs):
        if filename == "old.mp4":
            entered.set()
            assert release.wait(5)
        if kind == "palette":
            return [{"shot_id": filename, "image": "", "available": False}]
        return {"filename": filename, "title": filename, "pages": []}

    target = ("services.palette_review.list_frames" if kind == "palette"
              else "generators.flipbook.load_flipbook_data")
    monkeypatch.setattr(target, load)
    window = (palette.PaletteVisualizerWindow(str(tmp_path)) if kind == "palette"
              else flipbook.FlipbookVisualizerWindow(str(tmp_path)))
    window.show()
    settle(entered.is_set)
    combo = window._film_combo if kind == "palette" else window._combo
    try:
        combo.setCurrentIndex(1)
        settle(lambda: not window._loading)
    finally:
        release.set()
    settle(lambda: all(not worker.isRunning() for worker in window.findChildren(QThread)))
    QApplication.processEvents()
    if kind == "palette":
        assert window._filename == "new.mp4"
        assert window.current_frame()["shot_id"] == "new.mp4"
    else:
        assert window._books[window._current_idx][1]["filename"] == "new.mp4"


@pytest.mark.parametrize("kind", ["palette", "flipbook"])
def test_fixture_retrieval_and_gui_population_are_measured_separately(tmp_path, app, monkeypatch, kind):
    annotation = tmp_path / "annotations.json"
    annotation.write_text(json.dumps([
        {"shot": {"shot_id": f"fixture@{index}", "motif": {"value": "word"}}}
        for index in range(1200)
    ]))
    frames_path = tmp_path / "frames.json"
    frames_path.write_text(json.dumps([
        {"shot_id": f"fixture@{index}", "image": "", "available": False}
        for index in range(1200)
    ]))
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: [
        {"filename": "fixture.mp4", "title": "Fixture", "media_id": "tmdb_1"},
    ])
    monkeypatch.setattr("data.annotate.get_annotation_json_path", lambda *args: annotation)
    monkeypatch.setattr("data.palette.get_palette_path", lambda *args: tmp_path / "absent-palette.json")
    monkeypatch.setattr("data.film_motif.load_film_motif", lambda *args: {})
    monkeypatch.setattr("data.shotlist.read_shotlist", lambda *args: [])
    monkeypatch.setattr("services.palette_review.list_frames",
                        lambda *args: json.loads(frames_path.read_text()))
    worker = (palette._PaletteLoadWorker(str(tmp_path), "movie", "fixture.mp4")
              if kind == "palette" else
              flipbook._FlipbookLoadWorker(str(tmp_path), "movie", "fixture.mp4"))
    results, errors = [], []
    worker.loaded.connect(results.append)
    worker.failed.connect(errors.append)
    start = perf_counter()
    worker.run()
    retrieval = perf_counter() - start
    assert not errors
    result = results[0]
    page = (palette._PaletteBrowserPage("movie") if kind == "palette"
            else flipbook._FlipbookBrowserPage("movie"))
    page.resize(800, 500)
    page.zoom_manager().set_zoom(3)
    page.show()
    QApplication.processEvents()
    start = perf_counter()
    if kind == "palette":
        page.set_frames(result["frames"], aspect=result["aspect"], record=result["record"])
        grid = page._grid
    else:
        page.load_pages(result["pages"])
        grid = page._grid_widget
    settle(lambda: not grid._population_timer.isActive())
    QApplication.processEvents()
    population = perf_counter() - start
    assert 0 < len(grid.cells()) < 1200
    print(f"\n{kind}: retrieval={retrieval:.4f}s GUI={population:.4f}s "
          f"cells={len(grid.cells())} descriptors={1200 if kind == 'palette' else len(result['pages'])}")
    page.close()


def test_thumbnail_loader_preserves_native_selected_image(tmp_path, app):
    from visualizers.components.thumbnail_loader import ThumbnailLoader
    path = tmp_path / "frame.png"
    image = QImage(231, 123, QImage.Format_RGB32)
    image.fill(Qt.red)
    image.save(str(path))
    for size, expected in [(0, (231, 123)), (50, (50, 27))]:
        received = []
        loader = ThumbnailLoader([{"path": path}], size, path_for=lambda record: record["path"])
        loader.thumbReady.connect(lambda index, img: received.append(img))
        loader.run()
        assert (received[0].width(), received[0].height()) == expected
