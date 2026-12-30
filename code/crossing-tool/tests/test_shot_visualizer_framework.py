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
from PyQt5.QtGui import QColor, QKeyEvent, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QTextEdit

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


@pytest.fixture
def annotation_table(app, fake_prefs, fake_movie, tmp_path, monkeypatch):
    theme._register_fonts()
    win = _make_window(app, tmp_path)
    monkeypatch.setattr("data.index.load_fields", lambda _path: ["wearing"])
    table = win.ann_fields_table
    table.setParent(None)
    original_style = app.styleSheet()
    app.setStyleSheet(theme._STYLESHEET)
    table.resize(340, table.height())
    table.show()
    try:
        yield win, table
    finally:
        table.close()
        win.close()
        app.setStyleSheet(original_style)


@pytest.mark.parametrize("text", [
    "",
    "hat",
    "cowboy hat, vest, shirt, boots, bandana, hat, overalls, plaid shirt",
    "cowboy hat\nplaid shirt\nboots",
])
def test_annotation_editor_preserves_cell_layout(app, annotation_table, text):
    win, table = annotation_table
    win._populate_fields_table({"wearing": text}, {})
    item = table.item(0, 1)
    table.setCurrentItem(item)
    app.processEvents()

    def cell_image():
        return table.viewport().grab(table.visualItemRect(item)).toImage()

    wide_display = cell_image()
    table.editItem(item)
    app.processEvents()
    editor = table.findChild(QTextEdit)
    assert editor.isVisible() and editor.toPlainText() == text
    cursor = editor.textCursor()
    cursor.clearSelection()
    editor.setTextCursor(cursor)
    editor.setCursorWidth(0)
    app.processEvents()

    assert editor.geometry() == table.visualItemRect(item)
    assert cell_image().pixelColor(editor.width() - 2, 1) == QColor(theme.ACCENT)
    def ink(image):
        return {(x, y) for y in range(image.height()) for x in range(image.width())
                if image.pixelColor(x, y).value() < 225}

    def lines(image):
        dots = ink(image)
        bands = []
        for y in sorted({y for _, y in dots}):
            xs = [x for x, yy in dots if yy == y]
            if not bands or y > bands[-1][1] + 1:
                bands.append([y, y, min(xs), max(xs)])
            else:
                bands[-1][1] = y
                bands[-1][2] = min(bands[-1][2], min(xs))
                bands[-1][3] = max(bands[-1][3], max(xs))
        return bands

    def assert_same_layout(display, editing):
        display_lines, edit_lines = lines(display), lines(editing)
        assert len(display_lines) == len(edit_lines)
        for expected, actual in zip(display_lines, edit_lines):
            # The two paint devices can antialias the outer glyph pixels differently.
            assert all(abs(a - b) <= 1 for a, b in zip(expected, actual))

    assert_same_layout(wide_display, cell_image())

    table.resize(210, table.height())
    app.processEvents()
    app.processEvents()
    assert editor.geometry() == table.visualItemRect(item)
    assert editor.verticalScrollBar().maximum() == 0
    narrow_edit = cell_image()
    # Exercise table cancellation independently of the global window shortcut.
    table.itemDelegateForColumn(1).eventFilter(editor, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    app.processEvents()
    assert not any(child.isVisible() for child in table.findChildren(QTextEdit))
    assert_same_layout(cell_image(), narrow_edit)
    assert item.text() == text


def test_annotation_editor_selects_copies_pastes_and_commits(
    app, annotation_table, tmp_path, monkeypatch,
):
    import json
    import numpy as np
    from PyQt5.QtTest import QSignalSpy
    from data.annotate import write_annotation_aggregate
    from data.resource_locations import annotation_commitment, resolve_annotation
    from tool.project_access import canonical_registry, enroll

    win, table = annotation_table
    tmp_path = tmp_path / "canonical"
    tmp_path.mkdir()
    enroll(tmp_path, approved=True)
    registry = canonical_registry(tmp_path)
    monkeypatch.setattr(win, "project_path", str(tmp_path))
    monkeypatch.setattr(win, "_resource_registry", registry)
    metadata = tmp_path / "data/metadata/movie.json"
    metadata.parent.mkdir(parents=True, exist_ok=True)
    metadata.write_text(json.dumps({"media": [{"filename": win.filename, "media_id": "tmdb_1"}]}))
    shot_id = "tmdb_1@f000000-f000020"
    win.shots = [{"shot_id": shot_id}]
    win.current_shot_index = 0
    ann = {"wearing": ["cowboy hat", "boots"], "description": "Original description"}
    entries = [{"shot": {"shot_id": shot_id, "annotation": ann}, "annotation": {"model": "fixture"}}]
    with pytest.raises(ValueError, match="Explicit storage write approval required"):
        write_annotation_aggregate(tmp_path, win.filename, "movie", entries, registry=registry,
                                   expected_revision=0, expected_hashes={})
    write_annotation_aggregate(tmp_path, win.filename, "movie", entries, registry=registry,
                               approved=True, expected_revision=0, expected_hashes={})
    commitment = lambda: annotation_commitment(tmp_path, win.filename, "movie", registry)
    win._annotation_commitment = commitment()
    win.annotation_index = {shot_id: ann}
    path = resolve_annotation(tmp_path, win.filename, "movie", registry=registry)
    failures = []
    monkeypatch.setattr("visualizers.shot_visualizer.QMessageBox.critical",
                        lambda _window, title, error: failures.append((title, error)))
    monkeypatch.setattr(win, "_refresh_shot_row", lambda _index: None)
    win._populate_fields_table(ann, {})
    assert commitment()["revision"] == 1
    item = table.item(0, 1)
    table.setCurrentItem(item)
    table.editItem(item)
    app.processEvents()
    editor = table.findChild(QTextEdit)
    clipboard = app.clipboard()
    original = clipboard.text()
    try:
        QTest.mouseClick(editor.viewport(), Qt.LeftButton, pos=editor.cursorRect().center())
        assert not editor.textCursor().hasSelection()
        QTest.keyClick(editor, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(editor, Qt.Key_C, Qt.ControlModifier)
        assert clipboard.text() == "cowboy hat, boots"
        clipboard.setText("hat,\n bandana, boots")
        QTest.keyClick(editor, Qt.Key_V, Qt.ControlModifier)
        QTest.keyClick(editor, Qt.Key_Return)
        assert not editor.isVisible()
        assert item.text() == "hat,\n bandana, boots"
        saved = json.loads(path.read_text())[0]
        assert saved["shot"]["annotation"]["wearing"] == [
            "hat", "bandana", "boots",
        ]
        assert saved["shot"]["annotation"]["description"] == "Original description"
        assert saved["annotation"] == {"model": "fixture", "edit_service": "manual", "edited_fields": ["wearing"]}
        assert commitment()["revision"] == 2
        win._commit_annotation_cell(table.indexFromItem(item), item.text())
        assert commitment()["revision"] == 2
        table.editItem(item)
        app.processEvents()
        editor = table.findChild(QTextEdit)
        QTest.keyClicks(editor, "discard this")
        table.itemDelegateForColumn(1).eventFilter(editor, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        assert item.text() == "hat,\n bandana, boots"
        assert commitment()["revision"] == 2
        assert not failures
        latest = commitment()
        saved["shot"]["annotation"]["description"] = "Concurrent description"
        write_annotation_aggregate(tmp_path, win.filename, "movie", [saved], registry=registry,
                                   approved=True, expected_revision=latest["revision"],
                                   expected_hashes=latest["artifacts"])
        win._commit_annotation_cell(table.indexFromItem(item), "should not save")
        assert failures and "changed since they were loaded" in failures[0][1]
        assert item.text() == "hat,\n bandana, boots"
        assert commitment()["revision"] == 3

        mapping = tmp_path / "preferences/data/mapping.yaml"
        mapping.parent.mkdir(parents=True, exist_ok=True)
        mapping.write_text("mapping:\n  fields: [description]\n")
        monkeypatch.setattr("data.index.embed_texts", lambda lines, *_: np.ones((len(lines), 3), dtype=np.float32))
        assert win.ann_index_film.isEnabled()
        win.ann_index_film.click()
        finished = QSignalSpy(win._annotation_index_worker.finished)
        assert finished.wait(3000)
        assert "index is current" in win.ann_index_status.text()
        text = resolve_annotation(tmp_path, win.filename, "movie", ".annotations.txt", registry=registry)
        assert "Concurrent description" in text.read_text()
    finally:
        clipboard.setText(original)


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
