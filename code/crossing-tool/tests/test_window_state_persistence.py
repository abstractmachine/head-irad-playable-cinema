"""Smoke tests for window fullscreen/geometry/panel-visibility persistence.

Covers three related fixes:

1. `raise_existing_window()` used to call `showNormal()` unconditionally
   when re-raising an already-open window, which force-exited fullscreen
   mode even when the window had been intentionally left fullscreen. This
   is the mechanism shared by both the Project Inspector's launcher
   buttons and the global F1-F10/F12 shortcuts (`switch_to_visualizer`),
   so it manifested as "the F# launchers don't respect the previous
   fullscreen state".

2. `WindowVisualizer` now also persists whether the inspector panel was
   hidden (plain Tab toggle) alongside geometry/fullscreen state, so
   closing and reopening a visualizer restores all three: position/size,
   fullscreen-vs-windowed, and panel visibility.

3. Restoring a window that was closed while fullscreen used to reopen
   looking merely maximized instead of truly fullscreen (some window
   managers ignore/undo a fullscreen request sent right after an initial
   normal `show()`), and used to clobber the previously-known *windowed*
   size/position with the fullscreen (screen-covering) rect, since
   `win.geometry()` returns that rect while fullscreen. `WindowVisualizer`
   now tracks its last known windowed geometry separately (via
   resizeEvent/moveEvent, and explicitly before entering fullscreen) and
   persists that instead, and `show()` goes straight to
   `showFullScreen()` when restoring a fullscreen window instead of
   calling plain `show()` first.
"""

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QCoreApplication, QEvent, QRect, Qt
from PyQt5.QtWidgets import QApplication, QLabel, QLineEdit, QMainWindow

from visualizers.window_visualizer import WindowVisualizer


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


class _DummyVisualizer(WindowVisualizer):
    def create_browser(self):
        return QLabel("browser")

    def create_inspector(self):
        return QLabel("inspector")


class _LateGeometryVisualizer(_DummyVisualizer):
    def __init__(self, pref_key):
        self.geometry_at_first_show = None
        super().__init__(pref_key=pref_key)
        self.setGeometry(5, 10, 320, 240)

    def showEvent(self, event):
        geometry = self.geometry()
        self.geometry_at_first_show = (
            geometry.x(), geometry.y(), geometry.width(), geometry.height(),
        )
        super().showEvent(event)


def _pump(app, ticks: int = 5) -> None:
    for _ in range(ticks):
        app.processEvents()


def test_raise_existing_window_preserves_fullscreen(app, fake_prefs, monkeypatch):
    """Re-raising an already-open window must not force it out of fullscreen."""
    from visualizers._window_helpers import raise_existing_window

    win = QMainWindow()
    win.setWindowTitle("Book")
    win.show()
    win.showFullScreen()
    _pump(app)

    monkeypatch.setattr(QApplication, "topLevelWidgets", staticmethod(lambda: [win]))
    try:
        assert win.isFullScreen()
        assert raise_existing_window("book") is True
        _pump(app)
        assert win.isFullScreen(), "re-raising should preserve fullscreen state"
    finally:
        win.close()
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert sip.isdeleted(win)


@pytest.mark.parametrize("title", ["Catalog", "Metadata"])
def test_catalog_raises_current_or_retained_window_identity(app, fake_prefs, monkeypatch, title):
    from visualizers._window_helpers import raise_existing_window

    win = QMainWindow()
    win.setWindowTitle(title)
    win.showMinimized()
    monkeypatch.setattr(QApplication, "topLevelWidgets", staticmethod(lambda: [win]))
    try:
        assert raise_existing_window("catalog")
        assert not win.isMinimized()
    finally:
        win.close()
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_raise_existing_window_still_unminimizes_when_not_fullscreen(app, fake_prefs, monkeypatch):
    """Non-fullscreen windows should still be restored from minimized state."""
    import json
    from visualizers._window_helpers import _candidate_titles, _title_matches
    from visualizers._window_helpers import raise_existing_window

    win = QMainWindow()
    win.setWindowTitle("Book")
    win.show()
    win.showMinimized()
    _pump(app)

    top_level_widgets = QApplication.topLevelWidgets
    lookups = []

    def traced_top_level_widgets():
        widgets = top_level_widgets()
        candidates = {title.lower() for title in _candidate_titles("book")}
        matches = [
            {"order": order, "python_id": id(widget),
             "qt_id": int(sip.unwrapinstance(widget)), "title": widget.windowTitle(),
             "visible": widget.isVisible(), "minimized": widget.isMinimized(),
             "fullscreen": widget.isFullScreen(), "target": widget is win}
            for order, widget in enumerate(widgets)
            if any(_title_matches(title, widget.windowTitle().lower()) for title in candidates)
        ]
        snapshot = {"application_id": id(QApplication.instance()), "target_id": id(win),
                "matches": matches,
                "unscoped_selected_id": matches[0]["python_id"] if matches else None,
                "lookup_order": [id(win)], "selected_id": id(win)}
        lookups.append(snapshot)
        print("WINDOW_LOOKUP " + json.dumps(snapshot), flush=True)
        return [win]

    monkeypatch.setattr(QApplication, "topLevelWidgets", staticmethod(traced_top_level_widgets))
    try:
        assert raise_existing_window("book") is True
        assert lookups[0]["selected_id"] == id(win), json.dumps(lookups, indent=2)
        _pump(app)
        assert not win.isMinimized(), json.dumps(lookups, indent=2)
        assert not win.isFullScreen()
    finally:
        win.close()
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert sip.isdeleted(win)


def test_window_visualizer_persists_geometry_fullscreen_and_panel_visibility(app, fake_prefs):
    win1 = _DummyVisualizer(pref_key="window_test_dummy")
    win1.show()
    _pump(app)

    # Enter fullscreen (Shift+Tab) and hide the inspector panel (Tab).
    win1.keyPressEvent(_make_key_event(Qt.Key_Tab, Qt.ShiftModifier))
    _pump(app)
    assert win1.isFullScreen()

    win1.keyPressEvent(_make_key_event(Qt.Key_Tab, Qt.NoModifier))
    _pump(app)
    assert win1._inspector_hidden is True
    assert win1._inspector_shell.isVisible() is False

    win1.close()
    _pump(app)

    saved = fake_prefs["window_test_dummy"]
    assert len(saved) == 6
    assert saved[4] == 1  # fullscreen flag
    assert saved[5] == 1  # panel-hidden flag

    win2 = _DummyVisualizer(pref_key="window_test_dummy")
    win2.show()
    _pump(app, ticks=10)

    assert win2.isFullScreen()
    assert win2._inspector_hidden is True
    assert win2._inspector_shell.isVisible() is False

    win2.close()


def test_windowed_geometry_preserved_when_closed_while_fullscreen(app, fake_prefs):
    """Closing a window while fullscreen must not clobber its previously-
    known windowed size/position with the fullscreen (screen-covering)
    rect — `win.geometry()` returns that rect while fullscreen, so the
    tracked pre-fullscreen geometry must be used instead when saving."""
    win = _DummyVisualizer(pref_key="window_test_geom_fs")
    win.show()
    _pump(app)

    win.setGeometry(50, 60, 700, 500)
    _pump(app)
    assert not win.isFullScreen()

    win.keyPressEvent(_make_key_event(Qt.Key_Tab, Qt.ShiftModifier))
    _pump(app)
    assert win.isFullScreen()

    win.close()
    _pump(app)

    saved = fake_prefs["window_test_geom_fs"]
    assert saved[:4] == [50, 60, 700, 500]
    assert saved[4] == 1

    # Reopening must start truly fullscreen (via show()'s pending-fullscreen
    # path, not a plain show() call) and, once toggled back to windowed via
    # Shift+Tab, must land on the originally-saved windowed geometry.
    win2 = _DummyVisualizer(pref_key="window_test_geom_fs")
    win2.show()
    _pump(app, ticks=10)
    assert win2.isFullScreen()

    win2.keyPressEvent(_make_key_event(Qt.Key_Tab, Qt.ShiftModifier))
    _pump(app)
    assert not win2.isFullScreen()
    g = win2.geometry()
    assert (g.x(), g.y(), g.width(), g.height()) == (50, 60, 700, 500)

    win2.close()


def test_show_goes_straight_to_fullscreen_when_pending(app, fake_prefs):
    """show() must consume `_pending_fullscreen` and call showFullScreen()
    directly rather than showing normal first — that intermediate state is
    what let some window managers leave the window merely maximized."""
    win = _DummyVisualizer(pref_key="window_test_pending_fs")
    win.show()
    win.keyPressEvent(_make_key_event(Qt.Key_Tab, Qt.ShiftModifier))
    _pump(app)
    win.close()
    _pump(app)

    win2 = _DummyVisualizer(pref_key="window_test_pending_fs")
    assert win2._pending_fullscreen is True
    win2.show()
    # No event-loop pump yet: show() itself must have already gone
    # fullscreen synchronously, not deferred it to a later tick.
    assert win2.isFullScreen()
    assert win2._pending_fullscreen is False

    win2.close()


def test_saved_geometry_is_reasserted_before_first_show_event(app, fake_prefs):
    fake_prefs["window_test_first_show"] = [50, 60, 700, 500, 0, 0]

    win = _LateGeometryVisualizer(pref_key="window_test_first_show")
    try:
        # Simulates a subclass applying its own default after the shared base
        # restored geometry but before the launcher invokes show().
        geometry = win.geometry()
        assert (
            geometry.x(), geometry.y(), geometry.width(), geometry.height(),
        ) == (5, 10, 320, 240)
        assert not win.isVisible()

        win.show()

        assert win.geometry_at_first_show == (50, 60, 700, 500)
        assert win.isVisible()
    finally:
        win.close()


def test_unsaved_subclass_default_geometry_is_preserved_at_first_show(app, fake_prefs):
    win = _LateGeometryVisualizer(pref_key="window_test_unsaved_first_show")
    try:
        win.show()

        assert win.geometry_at_first_show == (5, 10, 320, 240)
    finally:
        win.close()


def test_initial_activation_is_deferred_and_not_repeated(app, fake_prefs, monkeypatch):
    win = _DummyVisualizer()
    calls = []
    monkeypatch.setattr(win, "raise_", lambda: calls.append(("raise", win.isVisible())))
    monkeypatch.setattr(win, "activateWindow", lambda: calls.append(("activate", win.isVisible())))
    editor = QLineEdit(win)
    try:
        win.show()
        assert calls == []
        _pump(app)
        assert calls == [("raise", True), ("activate", True)]
        editor.setFocus()
        win.resize(win.width() + 10, win.height() + 10)
        win.update()
        _pump(app)
        assert win.focusWidget() is editor
        assert calls == [("raise", True), ("activate", True)]
    finally:
        win.close()
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.parametrize(
    "saved,screens,expected",
    [
        ([50, 60, 700, 500], [(0, 0, 1920, 1080)], [50, 60, 700, 500]),
        ([-1500, 80, 1200, 700], [(0, 0, 800, 600), (-1600, 0, 1600, 900)],
         [-1500, 80, 1200, 700]),
        ([900, 80, 1000, 700], [(0, 0, 800, 600), (800, 0, 1600, 900)],
         [900, 80, 1000, 700]),
        ([2500, 100, 1000, 700], [(0, 0, 800, 600)], [0, 0, 800, 600]),
        ([1850, 1000, 700, 500], [(0, 0, 1920, 1080)], [1220, 580, 700, 500]),
    ],
)
def test_geometry_round_trip_uses_available_monitors(
    app, fake_prefs, monkeypatch, saved, screens, expected,
):
    from styles.theme import restore_window_geometry, save_window_geometry

    class Screen:
        def __init__(self, geometry):
            self.geometry = QRect(*geometry)

        def availableGeometry(self):
            return self.geometry

    displays = [Screen(rectangle) for rectangle in screens]
    monkeypatch.setattr(QApplication, "primaryScreen", staticmethod(lambda: displays[0]))
    monkeypatch.setattr(QApplication, "screens", staticmethod(lambda: displays))
    fake_prefs["window_monitors"] = saved
    win = _DummyVisualizer()
    try:
        assert restore_window_geometry(win, "window_monitors") == (None, False)
        geometry = win.geometry()
        assert [geometry.x(), geometry.y(), geometry.width(), geometry.height()] == expected
        win._capture_normal_geometry()
        assert win._normal_geometry == geometry
        save_window_geometry(win, "window_monitors")
        assert fake_prefs["window_monitors"] == [*expected, 0, 0]
    finally:
        win.close()
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_raising_existing_window_does_not_restore_old_geometry(app, fake_prefs, monkeypatch):
    from visualizers._window_helpers import raise_existing_window

    fake_prefs["window_navigation"] = [50, 60, 700, 500, 0, 0]
    win = _DummyVisualizer(pref_key="window_navigation")
    win.setWindowTitle("Catalog")
    monkeypatch.setattr(QApplication, "topLevelWidgets", staticmethod(lambda: [win]))
    try:
        win.show()
        _pump(app)
        win.setGeometry(80, 90, 650, 450)
        before = win.geometry()
        for _ in range(2):
            assert raise_existing_window("catalog")
            _pump(app)
            assert win.geometry() == before
    finally:
        win.close()
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_illustration_preserves_saved_windowed_geometry(app, fake_prefs, monkeypatch, tmp_path):
    from PyQt5.QtCore import QRect
    from PyQt5.QtWidgets import QApplication
    from visualizers.illustration_visualizer import IllustrationWindow, _IllIpcServer

    class _DesktopScreen:
        @staticmethod
        def availableGeometry():
            return QRect(0, 0, 1920, 1080)

    monkeypatch.setattr(
        QApplication, "primaryScreen", staticmethod(lambda: _DesktopScreen())
    )
    monkeypatch.setattr(_IllIpcServer, "start", lambda self: None)
    monkeypatch.setattr(_IllIpcServer, "stop", lambda self: None)
    monkeypatch.setattr(_IllIpcServer, "wait", lambda self, timeout=0: True)
    monkeypatch.setattr(
        "visualizers.illustration_visualizer.IllustrationPane._count_pending_engravings",
        lambda self: 0,
    )

    win1 = IllustrationWindow(str(tmp_path), media_type=None)
    win1.show()
    _pump(app)
    win1.setGeometry(70, 80, 1100, 680)
    _pump(app)
    win1.close()
    _pump(app)

    assert fake_prefs["window_illustration"][:4] == [70, 80, 1100, 680]

    win2 = IllustrationWindow(str(tmp_path), media_type=None)
    win2.show()
    _pump(app, ticks=10)
    geometry = win2.geometry()
    assert (
        geometry.x(), geometry.y(), geometry.width(), geometry.height()
    ) == (70, 80, 1100, 680)
    win2.close()


def _make_key_event(key, modifiers):
    from PyQt5.QtGui import QKeyEvent
    from PyQt5.QtCore import QEvent
    return QKeyEvent(QEvent.KeyPress, key, modifiers)
