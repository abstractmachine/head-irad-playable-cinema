"""Real-thread, socket and deferred-call ownership regressions."""

import socket
import threading
import time

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QCoreApplication, QEvent, QObject, QThread
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget

from visualizers.components.deferred import defer_callback
from visualizers.components.ipc_server import IpcServer
from visualizers.components.thumbnail_manager import ThumbnailManager
from visualizers.window_visualizer import WindowVisualizer
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path, app):
    existing = set(app.topLevelWidgets())
    store = {"path": str(tmp_path)}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: store.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: store.__setitem__(key, value))
    yield
    for window in set(app.topLevelWidgets()) - existing:
        if not sip.isdeleted(window):
            window.close()
            window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


class LifecycleWindow(WindowVisualizer):
    def create_browser(self):
        return QWidget()

    def create_inspector(self):
        return QWidget()


class WaitingWorker(QThread):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.entered = threading.Event()
        self.cancelled = threading.Event()
        self.terminate_requested = False
        self.observed_interruption = False

    def cancel(self):
        self.cancelled.set()

    def terminate(self):
        self.terminate_requested = True
        self.cancel()

    def run(self):
        self.entered.set()
        while not self.isInterruptionRequested() and not self.cancelled.wait(0.01):
            pass
        self.observed_interruption = self.isInterruptionRequested()


@pytest.mark.parametrize("parented", [False, True, "nested"])
def test_window_close_joins_owned_workers(parented, app):
    window = LifecycleWindow()
    owner = window._browser if parented == "nested" else window
    worker = WaitingWorker(window if parented is True else None)
    owner._worker = worker
    worker.start()
    try:
        assert worker.entered.wait(1)
        window.close()
        assert not worker.isRunning()
        assert worker.observed_interruption
        assert not worker.terminate_requested
    finally:
        worker.cancel()
        assert worker.wait(1000)
        worker.deleteLater()


def test_window_close_quits_owned_thread_event_loop(app):
    window = LifecycleWindow()
    worker = QThread(window)
    worker.start()
    try:
        window.close()
        assert worker.wait(1000)
        assert not worker.isRunning()
    finally:
        worker.quit()
        assert worker.wait(1000)


def test_deferred_callback_is_cancelled_with_owner(app):
    owner = QWidget()
    calls = []
    timer = defer_callback(owner, lambda: calls.append("called"))
    assert timer.parent() is owner
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert calls == []
    assert sip.isdeleted(timer)


def test_deferred_callback_releases_timer_after_delivery(app):
    owner = QWidget()
    calls = []
    timer = defer_callback(owner, lambda: calls.append("called"))
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert calls == ["called"]
    assert sip.isdeleted(timer)


def test_metadata_deferred_controls_stop_at_destruction(app, tmp_path, monkeypatch):
    from visualizers.catalog_visualizer import CatalogVisualizer

    monkeypatch.setattr("data.metadata.get_metadata", lambda *_args, **_kwargs: [])
    calls = []
    monkeypatch.setattr(CatalogVisualizer, "_active_media_type", lambda _window: "movie")
    monkeypatch.setattr(CatalogVisualizer, "_update_thumbnail_preview", lambda *_args: calls.append("thumbnail"))
    monkeypatch.setattr(CatalogVisualizer, "_update_zoom_buttons", lambda *_args: calls.append("zoom"))
    window = CatalogVisualizer(str(tmp_path))
    window.show()
    window.resize(1000, 650)
    window._toggle_inspector()
    window._change_zoom("movie", 0.4)
    window.close()
    calls.clear()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert sip.isdeleted(window)
    assert calls == []


def _wait_until(condition, timeout=1500):
    deadline = time.monotonic() + timeout / 1000
    while not condition() and time.monotonic() < deadline:
        QTest.qWait(5)
    assert condition()


@pytest.fixture
def catalog_window(app, tmp_path, monkeypatch):
    from visualizers.catalog_visualizer import CatalogVisualizer

    image = QImage(16, 24, QImage.Format_RGB32)
    image.fill(Qt.red)
    path = tmp_path / "poster.png"
    assert image.save(str(path))
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: [
        {"filename": "fixture.mp4", "title": "Fixture"},
    ])
    monkeypatch.setattr("visualizers.catalog_visualizer._resolve_thumbnail",
                        lambda *args: path)
    window = CatalogVisualizer(str(tmp_path))
    window.show()
    window.activateWindow()
    _wait_until(lambda: all(
        page._thumbnail_complete and len(page._item_by_index) == 1
        for page in (window._movie_page, window._gameplay_page)
    ))
    yield window
    window.close()


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
@pytest.mark.parametrize("focus", ["window", "browser", "thumbnail"])
def test_catalog_keyboard_zoom_reaches_active_page(
    app, catalog_window, media_type, focus,
):
    from PyQt5.QtTest import QSignalSpy
    from visualizers.catalog_visualizer import _THUMB_SIZE, _ZOOM_STEP, _zoom_key
    from tool import prefs

    window = catalog_window
    window.select_media_type(media_type)
    page = window._page_for(media_type)
    other = window._page_for("gameplay" if media_type == "movie" else "movie")
    item = page._item_by_index[0]
    target = {"window": window, "browser": page, "thumbnail": item._thumb}[focus]
    target.setFocus()
    app.processEvents()
    assert app.focusWidget() is target
    original = page.zoom()
    other_zoom = other.zoom()
    changed = QSignalSpy(page._zoom_manager.zoomChanged)
    zoom = original
    for key, modifiers, delta in (
        (Qt.Key_Plus, Qt.ControlModifier, _ZOOM_STEP),
        (Qt.Key_Equal, Qt.ControlModifier, _ZOOM_STEP),
        (Qt.Key_Minus, Qt.ControlModifier, -_ZOOM_STEP),
        (Qt.Key_Plus, Qt.ControlModifier | Qt.ShiftModifier, _ZOOM_STEP),
    ):
        before = len(changed)
        QTest.keyClick(app.focusWidget(), key, modifiers)
        app.processEvents()
        zoom += delta
        assert page.zoom() == pytest.approx(zoom)
        assert item._thumb.height() == round(_THUMB_SIZE * zoom)
        assert len(changed) == before + 1
        assert prefs.get(_zoom_key(media_type)) == pytest.approx(zoom)
        assert other.zoom() == other_zoom
    QTest.keyClick(app.focusWidget(), Qt.Key_0, Qt.ControlModifier)
    assert page.zoom() == original
    assert len(changed) == 5


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_catalog_zoom_buttons_wheel_and_limits(app, catalog_window, media_type):
    from PyQt5.QtCore import QPoint, QPointF
    from PyQt5.QtGui import QWheelEvent
    from PyQt5.QtTest import QSignalSpy
    from visualizers.catalog_visualizer import _THUMB_SIZE, _ZOOM_STEP

    window = catalog_window
    window.select_media_type(media_type)
    page = window._page_for(media_type)
    manager = page._zoom_manager
    original = page.zoom()
    changed = QSignalSpy(manager.zoomChanged)
    QTest.mouseClick(window._zoom_in_btns[media_type], Qt.LeftButton)
    assert page.zoom() == pytest.approx(original + _ZOOM_STEP)
    QTest.mouseClick(window._zoom_out_btns[media_type], Qt.LeftButton)
    assert page.zoom() == pytest.approx(original)
    viewport = page._scroll.viewport()
    wheel = QWheelEvent(QPointF(viewport.rect().center()),
                        QPointF(viewport.mapToGlobal(viewport.rect().center())),
                        QPoint(), QPoint(0, 120), Qt.NoButton,
                        Qt.ControlModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(viewport, wheel)
    assert wheel.isAccepted()
    assert page.zoom() == pytest.approx(original + _ZOOM_STEP)
    assert page._item_by_index[0]._thumb.height() == round(_THUMB_SIZE * page.zoom())
    assert len(changed) == 3
    window.setFocus()
    QTest.keyClick(app.focusWidget(), Qt.Key_Minus, Qt.ControlModifier)
    assert page.zoom() == pytest.approx(original)
    assert len(changed) == 4
    for limit, key, button in (
        (manager._min, Qt.Key_Minus, window._zoom_out_btns[media_type]),
        (manager._max, Qt.Key_Plus, window._zoom_in_btns[media_type]),
    ):
        page.set_zoom(limit)
        before = len(changed)
        QTest.keyClick(app.focusWidget(), key, Qt.ControlModifier)
        assert page.zoom() == limit
        assert len(changed) == before
        assert not button.isEnabled()


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_catalog_launch_focuses_active_browser_without_click(
    app, tmp_path, monkeypatch, media_type,
):
    from unittest.mock import Mock
    from visualizers.catalog_visualizer import CatalogVisualizer, _CatalogBrowserPage
    from visualizers.launcher import run_visualizer_window

    records = [{"filename": f"{index}.mp4", "title": str(index)} for index in range(4)]
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: records)
    monkeypatch.setattr(_CatalogBrowserPage, "_thumbnail_path_for", lambda *_args: None)
    monkeypatch.setattr(
        "visualizers.components.singleton_guard.claim_or_ping_and_bind", lambda *_args: True,
    )
    window = run_visualizer_window(
        "catalog", lambda: CatalogVisualizer(str(tmp_path), media_type=media_type),
        check_existing=False,
    )
    app.processEvents()
    page = window._page_for(media_type)
    assert app.activeWindow() is window
    assert app.focusWidget() is page
    QTest.keyClick(app.focusWidget(), Qt.Key_End)
    assert page._selected_index == 3
    QTest.keyClick(app.focusWidget(), Qt.Key_Left)
    assert page._selected_index == 2
    geometry = window.geometry()
    activate = Mock()
    monkeypatch.setattr(window, "activateWindow", activate)
    other_type = "gameplay" if media_type == "movie" else "movie"
    window.select_media_type(other_type)
    app.processEvents()
    assert window.geometry() == geometry
    assert app.focusWidget() is window._page_for(other_type)
    QTest.keyClick(app.focusWidget(), Qt.Key_End)
    assert window._page_for(other_type)._selected_index == 3
    window._request_browser_reflow()
    app.processEvents()
    activate.assert_not_called()
    window.close()


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_catalog_interrupted_population_resumes_across_close_reopen(
    app, tmp_path, monkeypatch, media_type,
):
    from collections import Counter
    from unittest.mock import Mock
    from visualizers.catalog_visualizer import CatalogVisualizer, _CatalogBrowserPage
    from visualizers._window_helpers import switch_to_visualizer

    image = QImage(16, 24, QImage.Format_RGB32)
    image.fill(Qt.red)
    path = tmp_path / "poster.png"
    assert image.save(str(path))
    records = [{"filename": f"{index}.mp4", "title": str(index)} for index in range(4)]
    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: records)
    release = threading.Event()
    calls = Counter()

    def resolve(page, record):
        index = int(record["filename"].split(".")[0])
        if threading.current_thread() is not threading.main_thread():
            calls[page._media_type, index] += 1
        if index == 1:
            assert release.wait(2)
        return path

    monkeypatch.setattr(_CatalogBrowserPage, "_thumbnail_path_for", resolve)
    window = CatalogVisualizer(str(tmp_path), media_type=media_type)
    window.show()
    window.activateWindow()
    pages = [window._movie_page, window._gameplay_page]
    _wait_until(lambda: all(page._loaded_thumbnail_indices == {0} for page in pages))
    first_items = [page._item_by_index[0] for page in pages]
    first_calls = [calls[page._media_type, 0] for page in pages]
    unblock = threading.Timer(0.05, release.set)
    unblock.start()
    try:
        QTest.keyClick(window, Qt.Key_Escape)
        assert not window.isVisible()
        unblock.join()
        for _ in range(3):
            switch_to_visualizer("catalog")
            assert window.isVisible()
            assert window._active_media_type() == media_type
            window.close()
        switch_to_visualizer("catalog")
        _wait_until(lambda: all(page._thumbnail_complete for page in pages))
        for page, item, count in zip(pages, first_items, first_calls):
            assert page._item_by_index[0] is item
            assert calls[page._media_type, 0] == count
            assert all(cell._qimg is not None for cell in page._item_by_index)
        window.close()
        starts = Mock()
        monkeypatch.setattr(ThumbnailManager, "start", starts)
        for _ in range(3):
            switch_to_visualizer("catalog")
            app.processEvents()
            window.close()
        starts.assert_not_called()
    finally:
        release.set()
        unblock.join()
        window.close()


def test_catalog_superseded_worker_cannot_populate_new_records(app, tmp_path, monkeypatch):
    from visualizers.catalog_visualizer import _CatalogBrowserPage

    old_image = QImage(8, 8, QImage.Format_RGB32)
    old_image.fill(Qt.red)
    new_image = QImage(8, 8, QImage.Format_RGB32)
    new_image.fill(Qt.blue)
    old_path, new_path = tmp_path / "old.png", tmp_path / "new.png"
    assert old_image.save(str(old_path))
    assert new_image.save(str(new_path))
    entered, release = threading.Event(), threading.Event()

    def resolve(page, record):
        if record["filename"] == "old":
            entered.set()
            assert release.wait(2)
            return old_path
        return new_path

    monkeypatch.setattr(_CatalogBrowserPage, "_thumbnail_path_for", resolve)
    page = _CatalogBrowserPage(str(tmp_path), "movie", "Movies")
    page.set_records([{"filename": "old"}])
    assert entered.wait(1)
    unblock = threading.Timer(0.05, release.set)
    unblock.start()
    try:
        page.set_records([{"filename": "new"}])
        _wait_until(lambda: page._thumbnail_complete)
        assert page._item_by_index[0]._qimg.pixelColor(0, 0) == Qt.blue
    finally:
        release.set()
        unblock.join()
        page._stop_loader()
        page.deleteLater()


def test_catalog_cancelled_thumbnail_delivery_stops_at_destruction(app, tmp_path, monkeypatch):
    from unittest.mock import Mock
    from visualizers.catalog_visualizer import CatalogVisualizer, _CatalogBrowserPage, _BrowserItem

    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(Qt.red)
    path = tmp_path / "poster.png"
    assert image.save(str(path))
    entered, release = threading.Event(), threading.Event()

    def resolve(page, record):
        entered.set()
        assert release.wait(2)
        return path

    monkeypatch.setattr("data.metadata.get_metadata", lambda *args, **kwargs: [{"filename": "film.mp4"}])
    monkeypatch.setattr(_CatalogBrowserPage, "_thumbnail_path_for", resolve)
    applied = Mock()
    monkeypatch.setattr(_BrowserItem, "set_image", applied)
    monkeypatch.setattr(CatalogVisualizer, "_update_thumbnail_preview", Mock())
    window = CatalogVisualizer(str(tmp_path))
    assert entered.wait(1)
    unblock = threading.Timer(0.05, release.set)
    unblock.start()
    try:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        assert sip.isdeleted(window)
        applied.assert_not_called()
    finally:
        release.set()
        unblock.join()


def test_browser_deferred_navigation_stops_at_destruction(app, tmp_path, monkeypatch):
    from visualizers.components.illustration_browser import IllustrationBrowser

    browser = IllustrationBrowser(str(tmp_path), media_type=None)
    browser._has_completed_catalog_load = True
    browser.navigate_to_filters(item="film", field="objects")
    calls = []
    monkeypatch.setattr(browser, "navigate_to_filters", lambda **values: calls.append(values))
    browser.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QTest.qWait(300)
    assert sip.isdeleted(browser)
    assert calls == []


def test_thumbnail_stop_joins_blocked_resolver(app):
    entered = threading.Event()
    release = threading.Event()

    def resolve(_record):
        entered.set()
        assert release.wait(2)
        return None

    manager = ThumbnailManager()
    manager.start([{}], 32, resolve, lambda *_args: None)
    loader = manager._loader
    unblock = threading.Timer(0.45, release.set)
    unblock.start()
    try:
        assert entered.wait(1)
        manager.stop()
        assert not loader.isRunning()
        assert manager._loader is None
    finally:
        release.set()
        unblock.join()
        assert loader.wait(1000)
        manager.stop()
        loader.deleteLater()
        manager.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.parametrize("partial_message", [b"", b'{"action":'])
def test_ipc_stop_unblocks_connected_peer(partial_message, app, tmp_path, monkeypatch):
    reading = threading.Event()
    delivered = []
    socket_class = socket.socket

    class ObservedSocket(socket_class):
        def recv(self, *arguments):
            reading.set()
            return super().recv(*arguments)

    class Server(IpcServer):
        def _handle_message(self, message):
            delivered.append(message)

    monkeypatch.setattr(socket, "socket", ObservedSocket)
    path = tmp_path / "lifecycle.sock"
    server = Server(path)
    server.start()
    peer = socket_class(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        deadline = time.monotonic() + 1
        while not path.exists() and time.monotonic() < deadline:
            QTest.qWait(5)
        assert path.exists()
        peer.connect(str(path))
        if partial_message:
            peer.sendall(partial_message)
        assert reading.wait(1)
        server.stop()
        assert server.wait(500)
        assert delivered == []
        assert not path.exists()
    finally:
        peer.close()
        server.stop()
        assert server.wait(1000)
        server.deleteLater()


def test_project_replacement_joins_previous_worker(app, monkeypatch):
    from visualizers.project_visualizer import ProjectVisualizer

    entered = threading.Event()
    release = threading.Event()

    def load_live(_project):
        entered.set()
        assert release.wait(2)
        return []

    monkeypatch.setattr("services.corpus_stats.get_live_project_columns", load_live)
    monkeypatch.setattr("services.corpus_stats.get_cached_project_columns", lambda *_args: [])
    monkeypatch.setattr("services.backup_mirror.backup_status", lambda *_args: {})
    window = ProjectVisualizer()
    window.show()
    previous = window._project_columns_worker
    unblock = threading.Timer(0.2, release.set)
    unblock.start()
    try:
        assert entered.wait(1)
        window._start_project_columns_load(force=True)
        assert previous.parent() is window
        assert not previous.isRunning()
        assert window._project_columns_worker is not previous
        assert window._project_columns_worker.parent() is window
    finally:
        release.set()
        unblock.join()
        window.close()


def test_singleton_guard_joins_when_application_quits(app, tmp_path):
    from visualizers.components.singleton_guard import claim_or_ping_and_bind

    try:
        assert claim_or_ping_and_bind("lifecycle", str(tmp_path), app)
        guard = app._singleton_guards["lifecycle"]
        app.aboutToQuit.emit()
        assert not guard.isRunning()
    finally:
        guard = app._singleton_guards.pop("lifecycle", None)
        if guard is not None:
            guard.shutdown()
            guard.deleteLater()


def test_live_video_stop_joins_before_releasing_reader(app, monkeypatch):
    from visualizers.sync_visualizer import LiveVideoWidget, _VideoReaderThread

    entered = threading.Event()
    release = threading.Event()

    def read(_reader):
        entered.set()
        assert release.wait(5)

    monkeypatch.setattr(_VideoReaderThread, "_run", read)
    widget = LiveVideoWidget("unused-device")
    reader = widget._thread
    unblock = threading.Timer(3.2, release.set)
    unblock.start()
    try:
        assert entered.wait(1)
        widget.stop()
        assert not reader.isRunning()
        assert widget._thread is None
    finally:
        release.set()
        unblock.join()
        reader.request_stop()
        assert reader.wait(1000)
        widget.stop()
        widget.deleteLater()


def test_segmentation_close_is_cooperative(app, tmp_path, monkeypatch):
    from visualizers.segmentation_visualizer import SAMExplorer

    monkeypatch.setattr("data.metadata.get_metadata", lambda *_args, **_kwargs: [])
    window = SAMExplorer(str(tmp_path))
    worker = WaitingWorker()
    window._seg_worker = worker
    worker.start()
    try:
        assert worker.entered.wait(1)
        window.close()
        assert not worker.terminate_requested
        assert worker.observed_interruption
        assert not worker.isRunning()
    finally:
        worker.cancel()
        assert worker.wait(1000)
        worker.deleteLater()