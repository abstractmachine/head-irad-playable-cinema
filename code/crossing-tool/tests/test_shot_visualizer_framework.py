"""Smoke tests for ShotlistVisualizer's WindowVisualizer-based shell.

These exercise only the refactored window/browser/inspector architecture
(Browser | Scene | Shot | Inspector splitter, Tab toggle, shared keyboard
shortcuts) — not the underlying video/audio/annotation business logic,
which is unchanged and already covered elsewhere. Video/shotlist loading
is stubbed out entirely (no real video file is needed) so the test can
focus purely on shell construction.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PyQt5.QtCore import QEvent, QPoint, Qt
from PyQt5.QtGui import QKeyEvent, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from styles import theme
from visualizers.shot_visualizer import ShotlistVisualizer
from visualizers.components.ipc_server import IpcServer


@pytest.fixture
def app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


@pytest.fixture
def fake_prefs(monkeypatch):
    store: dict = {}
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: store.get(key, default))
    monkeypatch.setattr("tool.prefs.set", lambda key, value: store.__setitem__(key, value))
    return store


@pytest.fixture
def fake_movie(monkeypatch):
    """Stub video/shotlist loading so the window can be built without a
    real video file on disk."""
    monkeypatch.setattr(
        "data.metadata.get_metadata",
        lambda project_path, media_type=None, query=None: [
            {"filename": "movie.mp4"}
        ],
    )

    def fake_open_video(self, fatal=True):
        self.cap = None
        self.frame_rate = 24.0
        self.total_frames = 100
        self.video_native_width = 320
        self.video_native_height = 180
        self.sar_num, self.sar_den = 1, 1
        return True

    def fake_load_data(self, fatal_on_missing=True):
        self.shots = []
        self.media_id = "fake"
        self.audio_gain_db = 0.0
        self.audio_channels = None
        self._has_ann_file = False
        self.annotation_index = {}
        self._annotation_entry_index = {}
        self._embedding_row_index = {}
        self._embeddings = None
        self._embeddings_loaded = False
        self._ann_path = None
        self._ann_entries = []
        self.subtitle_cues = []
        return True

    monkeypatch.setattr(ShotlistVisualizer, "_open_video", fake_open_video)
    monkeypatch.setattr(ShotlistVisualizer, "_load_data", fake_load_data)


def _make_window(app, tmp_path):
    win = ShotlistVisualizer(str(tmp_path), ["movie.mp4"], 0, "movie", verbose=False)
    app.processEvents()
    return win


def test_window_builds_four_pane_splitter(app, fake_prefs, fake_movie, tmp_path):
    win = _make_window(app, tmp_path)
    try:
        # Browser, Scene panel, Shot panel, Inspector — flat splitter siblings.
        assert win._splitter.count() == 4
        assert win._scene_panel is not None
        assert win._shot_panel is not None
        assert win._inspector_shell is not None
    finally:
        win.close()


def test_ipc_server_uses_shared_base(app, fake_prefs, fake_movie, tmp_path):
    win = _make_window(app, tmp_path)
    try:
        assert isinstance(win._ipc_server, IpcServer)
    finally:
        win.close()


def test_raise_only_navigation_restores_shotlist_without_changing_selection(
    app, fake_prefs, fake_movie, tmp_path, monkeypatch,
):
    from visualizers.shot_visualizer import open_at_shot

    win = _make_window(app, tmp_path)
    win.showMinimized()
    app.processEvents()
    monkeypatch.setattr(
        "visualizers.shot_visualizer.ipc_send_raise",
        lambda *args, **kwargs: pytest.fail("Should reuse the in-process Shotlist"),
    )
    try:
        open_at_shot(str(tmp_path), "")
        app.processEvents()
        assert not win.isMinimized()
        assert win.filename == "movie.mp4"
        assert win.media_type == "movie"
    finally:
        win.close()


def test_stale_shotlist_socket_does_not_suppress_launch(app, tmp_path, monkeypatch):
    from unittest.mock import Mock
    from visualizers.shot_visualizer import open_at_shot

    stale_socket = tmp_path / "stale.sock"
    stale_socket.touch()
    monkeypatch.setattr(QApplication, "topLevelWidgets", staticmethod(lambda: []))
    monkeypatch.setattr("visualizers.shot_visualizer._ipc_socket_path", lambda *args, **kwargs: stale_socket)
    spawn = Mock()
    monkeypatch.setattr("subprocess.Popen", spawn)
    open_at_shot(str(tmp_path), "")
    spawn.assert_called_once()
    assert "--all" in spawn.call_args.args[0]


@pytest.mark.parametrize("navigation", ["f3", "ipc", "startup"])
@pytest.mark.parametrize("minimized", [False, True])
def test_raise_only_preserves_nondefault_shotlist_state(
    app, fake_prefs, fake_movie, tmp_path, monkeypatch, navigation, minimized,
):
    import time
    import visualizers.shot_visualizer as shot_module

    registry = tmp_path / "registry.sqlite3"
    monkeypatch.setattr("tool.project_access.canonical_registry", lambda project: registry)
    fake_prefs["path"] = str(tmp_path)
    win = _make_window(app, tmp_path)
    win.filenames = ["first.mp4", "second.mp4"]
    win.filename = "second.mp4"
    win.current_movie_index = 1
    win.media_type = "gameplay"
    win.shots = [
        {"Scene": "1", "shot_id": "first", "start_frame": 0, "end_frame": 20},
        {"Scene": "7", "shot_id": "second", "start_frame": 21, "end_frame": 80},
    ]
    win.current_shot_index = 1
    win.current_frame_number = 47
    win.rebuild_scene_list()
    win.scene_list.selectRow(1)
    win.show()
    if minimized:
        win.showMinimized()
    app.processEvents()
    before = (win.media_type, win.filename, win.current_movie_index,
              win.current_shot_index, win.current_frame_number, win.scene_list.currentRow())
    for name in ("_load_data", "_open_video", "switch_to_movie", "jump_to_shot"):
        monkeypatch.setattr(win, name, lambda *args: pytest.fail("Raise must not reload or seek"))
    monkeypatch.setattr(shot_module, "get_metadata", lambda *args, **kwargs: pytest.fail("Raise must not resolve a playlist"))
    raised = []
    win._ipc_server.raise_requested.connect(lambda: raised.append(True))
    try:
        if navigation == "f3":
            QTest.keyClick(win, Qt.Key_F3)
        else:
            deadline = time.monotonic() + 1
            while not win._ipc_server._socket_path.exists() and time.monotonic() < deadline:
                QTest.qWait(5)
            if navigation == "ipc":
                assert shot_module.ipc_send_raise(str(tmp_path))
            else:
                monkeypatch.setattr("sys.argv", ["shot_visualizer.py", "--project", str(tmp_path), "--all"])
                shot_module.main()
            deadline = time.monotonic() + 1
            while not raised and time.monotonic() < deadline:
                QTest.qWait(5)
            assert raised
        app.processEvents()
        assert not win.isMinimized()
        assert before == (win.media_type, win.filename, win.current_movie_index,
                          win.current_shot_index, win.current_frame_number, win.scene_list.currentRow())
    finally:
        win.close()


@pytest.mark.parametrize("navigation", ["in_process", "ipc"])
def test_explicit_shot_navigation_still_loads_and_seeks(
    app, fake_prefs, fake_movie, tmp_path, monkeypatch, navigation,
):
    import time
    import visualizers.shot_visualizer as shot_module

    win = _make_window(app, tmp_path)
    win.filenames = ["movie.mp4", "other.mp4"]
    loaded, jumped = [], []

    def load(index):
        loaded.append(index)
        win.filename = win.filenames[index]
        win.current_movie_index = index
        win.shots = [{"shot_id": "target", "start_frame": 42}]

    def jump(index):
        jumped.append(index)
        win.current_shot_index = index
        win.current_frame_number = win.shots[index]["start_frame"]

    monkeypatch.setattr(win, "switch_to_movie", load)
    monkeypatch.setattr(win, "jump_to_shot", jump)
    try:
        if navigation == "in_process":
            shot_module.open_at_shot(str(tmp_path), "other.mp4", shot_id="target")
        else:
            deadline = time.monotonic() + 1
            while not win._ipc_server._socket_path.exists() and time.monotonic() < deadline:
                QTest.qWait(5)
            assert shot_module.ipc_send_load(str(tmp_path), "other.mp4", "movie", shot_id="target")
        deadline = time.monotonic() + 1
        while not jumped and time.monotonic() < deadline:
            QTest.qWait(5)
        assert loaded == [1]
        assert jumped == [0]
        assert win.filename == "other.mp4"
        assert win.current_frame_number == 42
    finally:
        win.close()


def test_full_shotlist_startup_race_remains_raise_only(tmp_path, monkeypatch):
    from unittest.mock import Mock
    import visualizers.shot_visualizer as shot_module

    shotlist = tmp_path / "shotlist.csv"
    shotlist.touch()
    monkeypatch.setattr("sys.argv", ["shot_visualizer.py", "--project", str(tmp_path), "--all"])
    monkeypatch.setattr(shot_module, "get_metadata", lambda *args, **kwargs: [{"filename": "first.mp4"}])
    monkeypatch.setattr(shot_module, "get_shotlist_path", lambda *args: shotlist)
    raise_request = Mock(side_effect=[False, True])
    load_request = Mock()
    monkeypatch.setattr(shot_module, "ipc_send_raise", raise_request)
    monkeypatch.setattr(shot_module, "ipc_send_load", load_request)
    shot_module.main()
    assert raise_request.call_count == 2
    load_request.assert_not_called()


def test_subtitles_are_doubled_and_inset_inside_scaled_frame(
    app, fake_prefs, fake_movie, tmp_path
):
    win = _make_window(app, tmp_path)
    try:
        win.frame_label.resize(800, 600)
        scaled_frame = QPixmap(700, 400)

        win._position_subtitle_overlay(scaled_frame)

        margins = win._subtitle_overlay_layout.contentsMargins()
        line_spacing = win.subtitle_label.fontMetrics().lineSpacing()
        assert win.subtitle_label.font().pointSize() == round(theme.SUBTITLE_PT * 2 * 0.75)
        assert margins.left() == 58
        assert margins.right() == 58
        assert margins.bottom() == 100 + line_spacing
    finally:
        win.close()


def test_timeline_has_fifteen_times_taller_hit_area(app, fake_prefs, fake_movie, tmp_path):
    win = _make_window(app, tmp_path)
    win.show()
    app.processEvents()
    pressed = []
    released = []
    win.timeline_slider.mousePressed.connect(lambda: pressed.append(True))
    win.timeline_slider.mouseReleased.connect(lambda: released.append(True))
    try:
        hit_area = win.timeline_hit_area
        scrollbar = win.timeline_slider

        assert hit_area.height() == theme.SCROLLBAR_W * 15
        assert scrollbar.height() == theme.SCROLLBAR_W
        assert scrollbar.y() == theme.SCROLLBAR_W * 14

        click_pos = QPoint(hit_area.width() * 3 // 4, theme.SCROLLBAR_W)
        QTest.mouseClick(hit_area, Qt.LeftButton, pos=click_pos)

        assert scrollbar.value() >= scrollbar.maximum() * 2 // 3
        assert pressed == [True]
        assert released == [True]

        start_pos = QPoint(hit_area.width() // 4, theme.SCROLLBAR_W)
        end_pos = QPoint(hit_area.width() * 3 // 4, theme.SCROLLBAR_W)
        QTest.mouseMove(hit_area, start_pos)
        assert scrollbar._active is True

        QTest.mousePress(hit_area, Qt.LeftButton, pos=start_pos)
        assert scrollbar._drag_active is True
        QTest.mouseMove(hit_area, end_pos)
        QTest.mouseRelease(hit_area, Qt.LeftButton, pos=end_pos)

        assert scrollbar.value() >= scrollbar.maximum() * 2 // 3
        assert scrollbar._drag_active is False
        assert pressed == [True, True]
        assert released == [True, True]

        # Playback advances the timeline programmatically on every frame.
        # Once the cursor leaves the enlarged hit area, those value changes
        # must not pin the scrubber in its highlighted state.
        QTest.mouseMove(win.frame_label, QPoint(10, 10))
        app.processEvents()
        scrollbar.setValue(max(0, scrollbar.value() - 1))
        assert scrollbar._active is False
    finally:
        win.close()


def test_video_container_fills_browser_with_no_scrubber_carveout(
    app, fake_prefs, fake_movie, tmp_path
):
    """The timeline scrubber's larger hover target must be a floating
    overlay on top of the video, never a browser_layout sibling that
    reserves/shrinks the movie's rectangle."""
    win = _make_window(app, tmp_path)
    win.show()
    win.resize(900, 500)
    app.processEvents()
    try:
        browser_layout = win._browser.layout()
        # video_container is the ONLY browser_layout child — the scrubber's
        # hover target is not a layout sibling reserving vertical space.
        assert browser_layout.count() == 1

        video_container = win.frame_label.parentWidget()
        assert video_container.parentWidget() is win._browser
        # No reserved bottom padding: video_container (and therefore
        # frame_label) fills the Browser's entire content rect.
        assert video_container.height() == win._browser.height()
        assert video_container.width() == win._browser.width()

        # The scrubber's larger hover target overlays the video instead of
        # displacing it, and stays pinned to the bottom, full width.
        assert win.timeline_hit_area.parentWidget() is video_container
        hit_height = theme.SCROLLBAR_W * 15
        assert win.timeline_hit_area.width() == video_container.width()
        assert win.timeline_hit_area.height() == hit_height
        assert win.timeline_hit_area.y() == video_container.height() - hit_height
    finally:
        win.close()


def test_fullscreen_keeps_the_cached_video_frame_visible(
    app, fake_prefs, fake_movie, tmp_path,
):
    win = _make_window(app, tmp_path)
    frame = QPixmap(320, 180)
    frame.fill(Qt.red)
    try:
        win._last_pixmap = frame
        win.show()
        win.resize(900, 500)
        app.processEvents()
        win._rescale_current_frame()

        event = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Backtab, Qt.ShiftModifier)
        win.keyPressEvent(event)
        app.processEvents()

        displayed = win.frame_label.pixmap()
        assert win.isFullScreen()
        assert win.frame_label.isVisible()
        assert win.frame_label.width() > 0
        assert win.frame_label.height() > 0
        assert displayed is not None and not displayed.isNull()
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()


def test_window_state_change_restores_the_cached_video_frame(
    app, fake_prefs, fake_movie, tmp_path,
):
    win = _make_window(app, tmp_path)
    frame = QPixmap(320, 180)
    frame.fill(Qt.red)
    try:
        win._last_pixmap = frame
        win.show()
        win.resize(900, 500)
        app.processEvents()
        win.frame_label.setPixmap(QPixmap())

        win.changeEvent(QEvent(QEvent.WindowStateChange))
        app.processEvents()

        displayed = win.frame_label.pixmap()
        assert displayed is not None and not displayed.isNull()
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()


def test_zero_sized_video_label_does_not_clear_the_cached_frame(app):
    frame = QPixmap(320, 180)
    frame.fill(Qt.red)
    label = MagicMock()
    label.size.return_value.width.return_value = 0
    label.size.return_value.height.return_value = 0
    window = SimpleNamespace(
        _last_pixmap=frame,
        frame_label=label,
        _position_subtitle_overlay=MagicMock(),
    )

    ShotlistVisualizer._rescale_current_frame(window)

    label.setPixmap.assert_not_called()
    window._position_subtitle_overlay.assert_not_called()


def test_tab_toggles_scene_shot_and_inspector_together(app, fake_prefs, fake_movie, tmp_path):
    win = _make_window(app, tmp_path)
    win.show()
    app.processEvents()
    try:
        assert win._scene_panel.isVisible()
        assert win._shot_panel.isVisible()
        assert win._inspector_shell.isVisible()

        event = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Tab, Qt.NoModifier)
        win.keyPressEvent(event)
        app.processEvents()

        assert win._inspector_hidden is True
        assert not win._scene_panel.isVisible()
        assert not win._shot_panel.isVisible()
        assert not win._inspector_shell.isVisible()

        event2 = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Tab, Qt.NoModifier)
        win.keyPressEvent(event2)
        app.processEvents()

        assert win._inspector_hidden is False
        assert win._scene_panel.isVisible()
        assert win._shot_panel.isVisible()
        assert win._inspector_shell.isVisible()
    finally:
        win.close()


def test_escape_closes_window(app, fake_prefs, fake_movie, tmp_path):
    win = _make_window(app, tmp_path)
    win.show()
    app.processEvents()
    assert win.isVisible()

    event = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
    win.keyPressEvent(event)
    app.processEvents()

    assert not win.isVisible()
