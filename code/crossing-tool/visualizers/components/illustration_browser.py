"""IllustrationBrowser — canonical collection-browsing surface.

The browser is the reusable visualization surface for illustration collections.
It owns browsing mechanics only: loading, filtering, pagination, keyboard
navigation, drag-and-drop payloads, and selection.

The browser does not own editing, generation, business logic, project logic,
or CLI operations. It never needs to know why the user is viewing records; it
only knows how to browse and select them.

Configured once at construction time.  Two built-in sources are supported:

    ``"silhouettes"``  — reads the compact silhouette browse index
    ``"engravings"``   — reads the compact engraving browse index

Filter hierarchy
----------------
The browser uses a five-level cascade::

    Media   →  a specific type from MEDIA_TYPES ("movie"/"gameplay"), or
               ALL_MEDIA ("<All Media>") — a real, active cross-media query,
               never an "uninitialized/nothing selected" placeholder. A
               falsy media_type (None/"") is a separate, third state —
               UNINITIALIZED — used only at construction time to skip all
               I/O until a real value (a MEDIA_TYPES entry or ALL_MEDIA) is
               chosen; it has no dropdown entry of its own.
      ↓
    Item    →  specific film (filename_stem), or ALL ("-- all --")
      ↓
    Field   →  annotation field (objects, setting …), or ALL
      ↓
    Letter  →  first-letter group (A–Z), or ALL
      ↓
    Keyword →  specific label (horse, revolver …), or ALL

Sources that have no field taxonomy (engravings) receive ``ALL`` for Field
and the cascade degrades gracefully to a flat scope-filtered browser.

See ``services.illustration_index`` for the canonical definitions of
``ALL``, ``ALL_MEDIA``, and ``MEDIA_TYPES`` — the query layer that both
sources delegate to.

Selection
---------
Selection belongs exclusively to the browser. Everything that reacts to
selection (inspectors, toolbars, workflow controls) subscribes to
``selectionChanged`` rather than maintaining a second selection state.

Usage::

    browser = IllustrationBrowser(
        project_path="/path/to/project",
        source="silhouettes",
    )
    browser.selectionChanged.connect(inspector.setItem)
    browser.itemActivated.connect(window.on_insert_requested)
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QEvent, QObject, QThread, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListView,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from styles import theme
from services.illustration_index import ALL, ALL_MEDIA, MEDIA_TYPES
from visualizers.components.illustration_source import IllustrationSource
from visualizers.components.thumbnail_cell import ThumbnailCell
from visualizers.components.thumbnail_loader import ThumbnailLoader
from visualizers.components.combo_popup import attach_combo_popup
from visualizers.components.deferred import defer_callback
from visualizers.components.sweep_bar import SweepBar
from visualizers.components.zoom_manager import ZoomManager


def _timing_print(start: float | None, thread: str, message: str, phase=None) -> None:
    return

# ---------------------------------------------------------------------------
# Combo popup border fix
# ---------------------------------------------------------------------------

class _ComboPopupFixer(QObject):
    """Event filter installed on a QComboBox's internal view.

    When the view is reparented into Qt's internal QComboBoxPrivateContainer
    (a QFrame that draws the popup border), this filter immediately removes
    that frame's border via setFrameStyle(0).  The event used is
    QEvent.ParentChange, which fires at exactly that moment.

    Setting styles on the *combo* widget or its *panel* parent cannot reach
    the popup container because it becomes a separate top-level window.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.ParentChange:
            container = obj.parentWidget()
            # The container is a QFrame subclass; 0 = QFrame.NoFrame.
            if container is not None:
                container.setFrameStyle(0)
        return False


# ---------------------------------------------------------------------------
# Background catalog loader
# ---------------------------------------------------------------------------

class _CatalogLoader(QThread):
    """Background worker: calls ``IllustrationSource._load()`` off the main
    thread so the UI stays responsive during a catalog scan.

    After loading the raw items it fetches the title list required for the
    first combo. Lower filter levels load their scoped facets only after the
    initial filter state has been established.

    The caller is responsible for disconnecting stale loaders before starting
    a new one (see ``IllustrationBrowser._stop_catalog_loader``).
    """

    loaded = pyqtSignal()  # zero args: avoids PyQt5 copying 343K items across threads

    def __init__(
        self,
        source: IllustrationSource,
        media_type: str,
        timing_start: float | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        import copy
        self._source      = copy.copy(source)
        self._media_type  = media_type
        self._timing_start = timing_start
        self._cancelled   = False
        self.result_items: list = []
        self.result_cache: dict = {}
        self.result_status: dict = {"status": "missing"}
        self.destination_identity = None
        self.destination_page_size = 50
        self.result_destination = None
        self.result_error = ""

    def cancel(self) -> None:
        """Signal that the result should be discarded even if the scan
        finishes.  The underlying I/O cannot be interrupted."""
        self._cancelled = True

    @staticmethod
    def _build_filter_cache(items: list) -> dict:
        """Single O(n) pass extracting all combo data from *items*.

        Returns a dict with pre-sorted lists / dicts ready for addItem()
        calls so the main-thread cascade never needs to iterate the full
        item list again.

        Yields the GIL every 10 000 records so the main-thread animation
        stays smooth during the pass.
        """
        films: set[str]  = set()
        fields: set[str] = set()
        letters: set[str] = set()
        counts: dict[str, int] = {}
        for i, r in enumerate(items):
            stem = _clean_stem(r.get("filename_stem", ""))
            if stem:
                films.add(stem)
            fields.add(r.get("field") or ALL)
            lbl = r.get("label", "")
            if lbl:
                ch = lbl[0].upper()
                letters.add(ch if ch.isalpha() else "#")
                counts[lbl] = counts.get(lbl, 0) + 1
            # Yield the GIL every 10 000 items so the main thread can
            # repaint the progress-bar animation without stutter.
            if i % 10_000 == 9_999:
                time.sleep(0)
        has_hash = "#" in letters
        return {
            "films":    sorted(films, key=str.casefold),
            "fields":   fields,
            "letters":  (["#"] if has_hash else []) + sorted(letters - {"#"}, key=str.casefold),
            "counts":   counts,           # label → total count (unfiltered)
        }

    def run(self) -> None:
        if self.destination_identity is not None:
            try:
                self.result_destination = self._source.resolve_destination(
                    self.destination_identity, self.destination_page_size,
                )
            except Exception as error:
                self.result_error = str(error)
            if not self._cancelled:
                self.loaded.emit()
            return
        phase_start = time.perf_counter()
        _timing_print(self._timing_start, "WORKER", "catalog worker entered")
        self._source.reload(self._media_type)
        items = self._source.items()
        _timing_print(
            self._timing_start,
            "WORKER",
            f"catalog source load complete records={len(items)}",
            phase_start,
        )
        if not self._cancelled:
            cache_start = time.perf_counter()
            status = self._source.load_status()
            facets = self._source.facets(
                human_best=None,
                engraved=None,
                include_fields=False,
                include_letters=False,
                include_labels=False,
            )
            cache = {
                "films": facets.get("titles", []),
                "fields": set(facets.get("fields", [])),
                "letters": facets.get("letters", []),
                "counts": {
                    row["label"]: row["count"]
                    for row in facets.get("labels", [])
                },
            }
            _timing_print(
                self._timing_start,
                "WORKER",
                "catalog facets resolved "
                f"titles={len(cache.get('films', []))} "
                f"fields={len(cache.get('fields', []))} "
                f"labels={len(cache.get('counts', {}))}",
                cache_start,
            )
            # Store results on self so the main-thread slot can read them
            # without any cross-thread argument marshalling by PyQt5.
            self.result_items = items
            self.result_cache = cache
            self.result_status = status
            self.loaded.emit()   # zero-arg signal — no data copied


class _KeywordLoader(QThread):
    """Derive one keyword list and its scoped records off the GUI thread."""

    loaded = pyqtSignal()

    def __init__(
        self,
        items,
        scope: Optional[str],
        field: str,
        letter: str,
        timing_start: float | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._items = items
        self._scope = scope
        self._field = field
        self._letter = letter
        self._timing_start = timing_start
        self._cancelled = False
        self.result_records: list[dict] = []
        self.result_counts: dict[str, int] = {}
        self.result_labels: list[str] = []

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        phase_start = time.perf_counter()
        if isinstance(self._items, IllustrationSource):
            facets = self._items.facets(
                title=self._scope,
                field=self._field,
                letter=self._letter,
                include_titles=False,
                include_fields=False,
                include_letters=False,
            )
            if self._cancelled:
                return
            self.result_counts = {
                row["label"]: row["count"] for row in facets.get("labels", [])
            }
            self.result_labels = [row["label"] for row in facets.get("labels", [])]
            self.loaded.emit()
            return
        records: list[dict] = []
        counts: dict[str, int] = {}
        for index, record in enumerate(self._items):
            if index % 1024 == 0 and self._cancelled:
                return
            if self._scope and _clean_stem(record.get("filename_stem", "")) != self._scope:
                continue
            if self._field != ALL and (record.get("field") or ALL) != self._field:
                continue
            label = record.get("label", "")
            if self._letter == "#":
                if not label or label[0].isalpha():
                    continue
            elif self._letter != ALL and label[:1].upper() != self._letter:
                continue
            records.append(record)
            if label:
                counts[label] = counts.get(label, 0) + 1
            if index % 10_000 == 9_999:
                time.sleep(0)

        if self._cancelled:
            return
        self.result_records = records
        self.result_counts = counts
        self.result_labels = sorted(counts, key=str.casefold)
        _timing_print(
            self._timing_start,
            "WORKER",
            "default keyword/filter traversal complete "
            f"records_scanned={len(self._items)} records_matched={len(records)} "
            f"labels={len(self.result_labels)}",
            phase_start,
        )
        self.loaded.emit()

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

_THUMB_GAP = 6    # px gap between cells in the grid
_PAGE_SIZE  = 50  # default items per page
_THUMB_SIZE = 80  # default thumbnail cell dimension (px, square)

# Annotation field display order — matches the vocabulary used by the
# silhouette catalog and the existing CatalogBrowser.
_FIELD_ORDER: list[str] = [
    ALL, "setting", "description", "objects",
    "action", "humans", "wearing", "animals", "text",
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clean_stem(stem: str) -> str:
    """Strip TMDb suffix and normalise whitespace in a filename stem."""
    return re.sub(r"\s*\{tmdb-\d+\}", "", stem).strip()


def _record_object_id(record: dict) -> str:
    """Return a record's canonical object_id, matching the index builder's
    own fallback (``services.illustration_index._record_row``): engraving
    records carry an explicit ``object_id`` key (their JSON sidecar is
    always named ``engraving.json``, so the *directory* — not the filename
    stem — is the identity); silhouette records have no such key and fall
    back to the JSON sidecar's own filename stem."""
    return str(record.get("object_id") or Path(str(record.get("path", ""))).stem)

# ---------------------------------------------------------------------------
# IllustrationBrowser
# ---------------------------------------------------------------------------

class IllustrationBrowser(QWidget):
    """Canonical visualizer browser for collection navigation.

    Ownership
    ---------
    This class owns collection browsing state: active filters, current page,
    and current selection. It is the canonical left-side browsing surface for
    visualizers built on this framework.

    Non-responsibilities
    --------------------
    This class does not implement project operations, generation pipelines,
    or business decisions. Those remain in services and CLI commands; this
    widget only exposes browse/select interactions.

    Parameters
    ----------
    project_path:
        Absolute path to the Crossing project directory.
    source:
        ``"silhouettes"`` or ``"engravings"``.
    media_type:
        Initial media type: ``"movie"`` or ``"gameplay"``.
    thumb_size:
        Fixed pixel dimension for thumbnail cells (square).
    page_size:
        Maximum number of thumbnails shown per page.
    parent:
        Optional parent widget.
    """

    # ------------------------------------------------------------------
    selectionChanged = pyqtSignal(dict)
    selectionFilterChanged = pyqtSignal(object)
    engravingFilterChanged = pyqtSignal(object)
    navigationStarted = pyqtSignal()
    navigationFinished = pyqtSignal(str)
    navigationChoices = pyqtSignal(list)
    pageReady = pyqtSignal()
    """Emitted whenever the selected item changes.

    ``item`` is the selected record dict from the current source.
    Inspector and tool widgets observe this signal; they do not own selection.
    """

    itemActivated = pyqtSignal(dict)
    """Emitted on double-click or Enter — the user intends to use the item."""

    catalogReloaded = pyqtSignal()
    """Emitted after a background catalog scan completes and the grid is rebuilt."""

    keywordChanged = pyqtSignal(str)
    """Emitted whenever the active keyword filter changes.

    The payload is the selected keyword label (e.g. ``"horse"``), or an empty
    string when the keyword filter is cleared (``<All Keywords>`` / no selection).
    """

    # ------------------------------------------------------------------ init

    _FIELD_ORDER = _FIELD_ORDER

    # ------------------------------------------------------------------
    def __init__(
        self,
        source: IllustrationSource,
        media_type: Optional[str] = None,
        thumb_size: int = _THUMB_SIZE,
        page_size:  int = _PAGE_SIZE,
        detach_controls: bool = False,
        light_bg: bool = False,
        auto_load: bool = True,
        timing_start: float | None = None,
        parent: Optional[QWidget] = None,
        zoom_pref_key: Optional[str] = None,
    ) -> None:
        """Create an IllustrationBrowser.

        Parameters
        ----------
        detach_controls:
            When ``True`` the filter section, status bar, and pagination bar
            are *not* added to the browser's own layout.  They are instead
            exposed as ``self.filter_panel``, ``self.status_bar``, and
            ``self.pagination_panel`` so the caller can place them in a
            separate pane.  The browser widget itself then shows only the
            thumbnail grid.
        """
        super().__init__(parent)

        self._source           = source
        self._media_type       = media_type
        self._thumb_size       = thumb_size
        self._zoom_manager: Optional[ZoomManager] = None
        if zoom_pref_key is not None:
            from tool import prefs

            self._zoom_manager = ZoomManager(
                self, 1.0, 0.60, 7.00, 0.40,
                persist_cb=lambda value: prefs.set(zoom_pref_key, value),
            )
            self.setFocusPolicy(Qt.StrongFocus)
        self._light_bg         = light_bg
        self._timing_start     = timing_start
        self._timing_ready     = False
        self._timing_first_thumbnail = False
        # _page_size is now a dynamic property — see @property below.
        # The constructor argument is kept for API compatibility but not stored.
        self._detach_controls  = detach_controls
        self._load_requested   = False

        # All items for the current media_type — reloaded by reload()
        self._all_items: list[dict] = []

        # Filtered items — rebuilt by _apply_filters()
        self._filtered_items: list[dict] = []
        self._total_items: int = 0

        # Selection: index into _filtered_items, -1 = no selection
        self._selected_index: int = -1

        # Pagination
        self._page_index: int = 0

        # ThumbnailCell widgets for the current grid page
        self._cells: list[ThumbnailCell] = []
        self._pending_page_records: list[dict] = []
        self._pending_cell_index: int = 0
        self._pending_abs_start: int = 0
        self._grid_population_timer = QTimer(self)
        self._grid_population_timer.setSingleShot(True)
        self._grid_population_timer.timeout.connect(self._append_cell_batch)
        # Actual column count last used when building the grid — used by
        # navigate_grid so arrow keys always match the visible layout.
        self._grid_cols: int = 1

        # Background thumbnail loader — cancelled before each grid rebuild
        self._loader: Optional[ThumbnailLoader] = None
        self._catalog_loader: Optional[_CatalogLoader] = None
        self._keyword_loader: Optional[_KeywordLoader] = None
        self._keyword_scope_items: Optional[list[dict]] = None
        self._pending_keyword_labels: list[str] = []
        self._pending_keyword_counts: dict[str, int] = {}
        self._pending_keyword_index = 0
        self._pending_keyword_previous = ALL
        self._pending_keyword_cascade = -1
        self._keyword_refresh_only = False
        self._pending_initial_filters: Optional[dict[str, Optional[str]]] = None
        self._provisional_keyword: Optional[str] = None
        self._has_completed_catalog_load = False
        self._keyword_population_timer = QTimer(self)
        self._keyword_population_timer.setSingleShot(True)
        self._keyword_population_timer.timeout.connect(self._append_keyword_batch)
        # Monotonic counter: incremented every time a new cascade starts.
        # Deferred steps compare against it so stale lambdas self-cancel.
        self._cascade_id: int = 0
        # Pre-computed filter data built by _CatalogLoader in the background.
        # Keys: "films", "fields", "letters", "counts".
        self._filter_cache: dict = {}
        self._index_status: dict = {
            "status": "loading" if media_type and auto_load else "idle"
        }
        # Debounce timer: fires after the user stops resizing the window.
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._on_resize_settled)

        self._timing_heartbeat = QTimer(self)
        self._timing_heartbeat.setInterval(50)
        self._timing_heartbeat.timeout.connect(self._on_timing_heartbeat)
        self._timing_last_heartbeat = time.perf_counter()

        # Guard against recursive combo-signal handling
        self._updating: bool = False

        self._build_ui()
        if self._zoom_manager is not None:
            self._zoom_manager.set_zoom(
                float(prefs.get(zoom_pref_key, 1.0) or 1.0), persist=False
            )
        _timing_print(self._timing_start, "GUI", "Silhouettes browser UI constructed")
        if auto_load:
            # Defer first load until Qt finishes the initial layout pass.
            QTimer.singleShot(0, self.reload)

    # ------------------------------------------------------------------ public API

    def reload(self) -> None:
        """Reload all items from the source for the current media type.

        When no media type is selected the browser clears immediately (no I/O).
        Otherwise a ``_CatalogLoader`` thread is started so the scan runs off
        the main thread — the UI stays responsive and an accent progress bar is
        shown until the results arrive.

        Data-access responsibility remains in the source. The browser triggers
        reloads but does not scan directories or parse metadata files itself.
        """
        phase_start = time.perf_counter()
        _timing_print(self._timing_start, "GUI", "Silhouettes reload requested")
        self._load_requested = True
        self._timing_ready = False
        self._timing_first_thumbnail = False
        self._timing_last_heartbeat = time.perf_counter()
        if self._timing_start is not None:
            self._timing_heartbeat.start()
        self._stop_catalog_loader()
        self._index_status = {
            "status": "loading" if self._media_type else "idle"
        }
        # Always clear combos and grid immediately so the UI reflects the new
        # (possibly empty) state even before the background scan finishes.
        self._reset_filter_descendants("media")
        if self._pending_initial_filters and not self._has_completed_catalog_load:
            self._show_pending_initial_filters()
        self._all_items      = []
        self._filter_cache   = {}  # invalidate stale cache

        if not self._media_type:
            self._loading_timer.stop()
            self._loading_bar.stop()
            return

        self._status_lbl.setText("")
        self._loading_bar.start()
        self._loading_timer.start()
        self._catalog_loader = _CatalogLoader(
            self._source, self._media_type,
            timing_start=self._timing_start, parent=self,
        )
        self._catalog_loader.loaded.connect(self._on_catalog_loaded)
        self._catalog_loader.start()
        _timing_print(
            self._timing_start, "GUI", "catalog worker started", phase_start
        )

    def _on_catalog_loaded(self) -> None:
        """Slot called on the main thread when the background scan finishes."""
        if self.sender() is not None and self.sender() is not self._catalog_loader:
            return
        phase_start = time.perf_counter()
        loader = self._catalog_loader
        items  = loader.result_items
        cache  = loader.result_cache
        self._index_status = loader.result_status
        self._source._media_type = loader._media_type
        self._source._load_status = dict(loader.result_status)
        self._source._records = list(loader.result_items)
        self._has_completed_catalog_load = True
        self._loading_timer.stop()
        self._loading_bar.stop()
        self._stop_loader()          # cancel any stale thumbnail loader
        self._all_items      = items
        self._filter_cache   = cache  # pre-computed in background thread
        self._total_items    = int(self._index_status.get("count", len(items)))
        self._selected_index = -1
        self._page_index     = 0
        _timing_print(
            self._timing_start,
            "GUI",
            f"catalog result received records={len(items)} status={self._index_status.get('status')}",
            phase_start,
        )
        # Run the combo cascade directly (no extra timer hop — saves the
        # ~2.5 s gap we observed between preamble and _rebuild_item_combo).
        self._rebuild_item_combo()
        self.catalogReloaded.emit()
        pass  # timer fires directly on _loading_bar.tick via connect

    def _on_timing_heartbeat(self) -> None:
        now = time.perf_counter()
        gap = now - self._timing_last_heartbeat
        self._timing_last_heartbeat = now
        if gap > 0.100:
            _timing_print(
                self._timing_start,
                "GUI",
                f"heartbeat gap={gap:.3f}s",
            )

    def _stop_catalog_loader(self, wait_ms: int = 500) -> None:
        """Disconnect and cancel any in-flight catalog load."""
        if self._catalog_loader is not None:
            try:
                self._catalog_loader.loaded.disconnect(self._on_catalog_loaded)
            except Exception:
                pass
            if self._catalog_loader.isRunning():
                self._catalog_loader.cancel()
                if wait_ms:
                    self._catalog_loader.wait(wait_ms)
                self._catalog_loader.finished.connect(self._catalog_loader.deleteLater)
            self._catalog_loader = None
        # _rebuild_item_combo cascades through the full filter hierarchy and
        # calls _apply_filters() at the end — no explicit call needed here.

    def _stop_keyword_loader(self, wait_ms: int = 0) -> None:
        self._keyword_population_timer.stop()
        loader = self._keyword_loader
        if loader is None:
            return
        try:
            loader.loaded.disconnect(self._on_keywords_loaded)
        except (TypeError, RuntimeError):
            pass
        loader.cancel()
        if wait_ms and loader.isRunning():
            loader.wait(wait_ms)
        if loader.isRunning():
            loader.finished.connect(loader.deleteLater)
        else:
            loader.deleteLater()
        self._keyword_loader = None

    def currentItem(self) -> Optional[dict]:
        """Return the browser-owned selected record, or ``None``.

        Inspector and action panels should read selection through this API,
        not by storing duplicate copies of selected state.
        """
        page_index = self._selected_index - self._page_index * self._page_size
        if 0 <= page_index < len(self._filtered_items):
            return self._filtered_items[page_index]
        return None

    def interrupt_navigation(self) -> None:
        """Invalidate pending exact navigation without waiting for its I/O."""
        self._cascade_id += 1
        self._exact_destination_identity = None
        loader = self._catalog_loader
        if loader is not None and loader.destination_identity is not None:
            loader.cancel()
            loader.finished.connect(loader.deleteLater)
            self._catalog_loader = None
            self._loading_timer.stop()
            self._loading_bar.stop()
            self.navigationFinished.emit("")
        if getattr(self, "_navigation_selection", None) is not None:
            self._navigation_selection = None
            self._clear_grid_presentation()
            self._loading_timer.stop()
            self._loading_bar.stop()
            self.navigationFinished.emit("")

    def navigate_to_record(self, identity: dict) -> None:
        """Load an exact indexed destination through the existing catalog worker."""
        import copy
        self.interrupt_navigation()
        self._stop_catalog_loader(wait_ms=0)
        self._stop_keyword_loader()
        self._filtered_items = []
        self._selected_index = -1
        self._total_items = 0
        self._page_index = 0
        self._clear_grid_presentation()
        self.navigationStarted.emit()
        self._index_status = {"status": "loading"}
        self._update_pagination()
        self._loading_bar.start()
        self._loading_timer.start()
        self._load_requested = True
        self._pending_initial_filters = None
        self._exact_destination_identity = dict(identity)
        media = identity.get("media_type")
        if media:
            self._media_type = media
            self._source._media_type = media
            self._media_combo.blockSignals(True)
            self._media_combo.setCurrentIndex(self._media_combo.findData(media))
            self._media_combo.blockSignals(False)
            self._media_combo._refresh_color()
        if identity.get("field") and identity.get("filename_stem") and identity.get("label"):
            label = identity["label"]
            self._present_destination_filters(identity["media_type"], {
                "title": _clean_stem(identity["filename_stem"]),
                "field": identity["field"], "label": label,
                "letter": label[:1].upper() if label[:1].isalpha() else "#",
            })
        loader = _CatalogLoader(copy.copy(self._source), identity.get("media_type"), parent=self)
        loader.destination_identity = dict(identity)
        loader.destination_page_size = self._page_size
        loader.request_generation = self._cascade_id
        loader.loaded.connect(self._on_destination_loaded)
        self._catalog_loader = loader
        loader.start()

    def _on_destination_loaded(self) -> None:
        loader = self.sender()
        if (loader is not self._catalog_loader or loader._cancelled
                or loader.request_generation != self._cascade_id):
            return
        self._catalog_loader = None
        loader.finished.connect(loader.deleteLater)
        destination = loader.result_destination or {}
        error = loader.result_error
        if error or "choices" in destination:
            self._loading_timer.stop()
            self._loading_bar.stop()
            self._index_status = {"status": "error"}
            self._page_lbl.setText(error or "Choose an engraving" )
            self.navigationFinished.emit(error)
            if destination.get("choices"):
                self.navigationChoices.emit(destination["choices"])
            return
        record = destination["record"]
        filters = destination["filters"]
        facets = destination["facets"]
        if loader.destination_page_size != self._page_size:
            self.navigate_to_record(loader.destination_identity)
            return
        self._media_type = record["media_type"]
        self._source._media_type = self._media_type
        self._source.set_selection_filter(None)
        self.selectionFilterChanged.emit(None)
        self._source.set_engraving_filter(None)
        self.engravingFilterChanged.emit(None)
        if hasattr(self._source, "set_mode_filter"):
            self._source.set_mode_filter(None)
        self._index_status = {key: destination[key] for key in ("status", "usable") if key in destination}
        self._has_completed_catalog_load = True
        self._filter_cache = {"films": facets["titles"]}
        self._present_destination_filters(self._media_type, filters, facets)
        self._page_index = destination["page"]
        self._total_items = destination["total"]
        self._filtered_items = destination["records"]
        self._navigation_selection = str(record["path"])
        self.keywordChanged.emit(filters["label"])
        self._rebuild_grid(query=False)

    def _present_destination_filters(self, media: str, filters: dict, facets: dict | None = None) -> None:
        facets = facets or {
            "titles": list(dict.fromkeys([
                *self._filter_cache.get("films", []),
                *(self._item_combo.itemData(index) for index in range(self._item_combo.count())
                  if self._item_combo.itemData(index) is not None),
            ])),
            "fields": [filters["field"]], "letters": [filters["letter"]],
            "labels": [filters["label"]],
        }
        self._media_combo.blockSignals(True)
        self._media_combo.setCurrentIndex(self._media_combo.findData(media))
        self._media_combo.blockSignals(False)
        self._media_combo._refresh_color()
        for combo, placeholder, generic, values, selected in (
            (self._item_combo, "<All Titles>", None, facets["titles"], filters["title"]),
            (self._field_combo, "<All Fields>", ALL, facets["fields"], filters["field"]),
            (self._letter_combo, "<A-Z>", ALL, facets["letters"], filters["letter"]),
            (self._keyword_combo, "<All Keywords>", ALL, facets["labels"], filters["label"]),
        ):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(placeholder, generic)
            for value in values:
                combo.addItem(value, value)
            if combo.findData(selected) < 0:
                combo.addItem(selected, selected)
            combo.setCurrentIndex(combo.findData(selected))
            combo.setEnabled(True)
            combo.blockSignals(False)
            combo._refresh_color()

    def clear_view(self) -> None:
        """Clear current-page presentation while an indexed navigation reloads."""
        self._filtered_items = []
        self._total_items = 0
        self._selected_index = -1
        self._page_index = 0
        self._rebuild_grid()

    def select_current_page_record(self, field: str, value: str) -> bool:
        """Select the first current-page record whose field matches value."""
        for page_index, record in enumerate(self._filtered_items):
            if str(record.get(field, "")) == str(value):
                self._on_cell_clicked(page_index)
                return True
        return False

    # ------------------------------------------------------------------ keyboard navigation (public helpers)

    def stepItem(self, delta: int) -> None:
        """Advance the Item (film scope) combo by *delta* steps."""
        self._step_combo(self._item_combo, delta)

    def stepField(self, delta: int) -> None:
        """Advance the Field combo by *delta* steps."""
        self._step_combo(self._field_combo, delta)

    def stepLetter(self, delta: int) -> None:
        """Advance the Letter combo by *delta* steps."""
        self._step_combo(self._letter_combo, delta)

    def stepKeyword(self, delta: int) -> None:
        """Advance the Keyword combo by *delta* steps."""
        self._step_combo(self._keyword_combo, delta)

    def refresh(self) -> None:
        """Re-apply filters from the source's cached data without reloading from disk.

        Use after an in-memory source change (e.g. sort-order update) that does
        not require a full catalog scan.  Preserves the current filter combo
        selections where the values still exist in the new data.

        This method refreshes browser presentation state only. It does not
        perform project operations or mutate source-of-truth metadata.
        """
        self.interrupt_navigation()
        self._selected_index = -1
        self._page_index     = 0
        self._rebuild_item_combo()

    def navigate_direct(
        self,
        item: Optional[str] = None,
        keyword: Optional[str] = None,
        object_id: Optional[str] = None,
    ) -> None:
        """Fast navigation to a known object, bypassing the cascade.

        Unlike ``navigate_to_filters``, this method does NOT walk the field /
        letter / keyword combos step-by-step.  It establishes the target's
        own canonical semantic context in a single O(n) pass and rebuilds
        the grid immediately — typically <50 ms even on a 400 k-item catalog.

        ``item``/``keyword`` are the caller's source-side hints, used only to
        resolve the target's real ``field``/``label`` values and to
        disambiguate ``object_id`` collisions (unique only within one film +
        label directory, not globally) — they are NOT applied as the final
        Title/Keyword filters. The destination context is deliberately the
        target's own semantic class across the whole corpus, never a replay
        of the source browser's incidental media/title/letter scope:

            Media    — <All Media> (ALL_MEDIA): a real, active cross-media
                       query genuinely spanning every entry in MEDIA_TYPES.
                       This is never treated as "nothing selected" — see
                       services.illustration_index.ALL_MEDIA. Establishing
                       it here guarantees the target is resolvable even when
                       this browser was previously scoped to a different,
                       single media type than the target belongs to.
            Title    — reset to ``<All Titles>`` (generic, ALL)
            Field    — the target's own field (whatever the record has —
                       data-driven, never a hardcoded field list)
            Letter   — reset to ``<A-Z>`` (generic, ALL)
            Keyword  — the target's own label

        ``object_id`` is the canonical identity for the target record. When
        given, the matching cell in the grid is selected after the grid is
        built, regardless of which page it falls on and regardless of the
        filter state active before this call: this is a direct request for
        one known object, not a browse-filter refinement. Pagination is
        always computed against this SAME final (Media=ALL, Title=ALL,
        Field=target, Letter=ALL, Keyword=target) result set — never the
        previous filter state, an unfiltered catalog, or page 0 alone.
        """
        # ── establish Media = <All Media> FIRST — every lookup below, and the
        # final displayed context, must span the whole corpus. source.reload()
        # here only refreshes a cheap index-status read (see
        # IllustrationSource._load — it never scans a full catalog), so doing
        # it synchronously (instead of via the async _CatalogLoader used by
        # reload()) is safe and mirrors the same "bypass the step-by-step
        # cascade" approach already used below for Field/Keyword.
        if self._media_type != ALL_MEDIA:
            self._media_type = ALL_MEDIA
            self._source.reload(ALL_MEDIA)
            self._index_status = self._source.load_status()
        self._media_combo.blockSignals(True)
        media_idx = self._media_combo.findData(ALL_MEDIA)
        self._media_combo.setCurrentIndex(max(0, media_idx))
        self._media_combo.blockSignals(False)
        # Emit currentIndexChanged so _refresh_color runs (Media renders in
        # its generic/dim styling, matching <All Titles>/<All Fields>/etc.).
        self._media_combo.currentIndexChanged.emit(self._media_combo.currentIndex())

        # ── resolve the real field + label from the actual target record ───
        # The object_id SQL filter already guarantees a canonical-identity
        # match; this loop only disambiguates *which* label directory it
        # belongs to when the same object_id string recurs across different
        # labels within the same film (see docstring). item/keyword are
        # read-only hints here, never applied directly as filters below.
        # This search now spans every media type (Media was just established
        # above), so it can never silently fail merely because the browser
        # happened to be scoped to the wrong single media type beforehand.
        #
        # A record's own label-directory name is derived differently per
        # source shape: silhouette JSONs live directly inside their label
        # directory (``rec_path.parent.name``); engraving JSONs are always
        # named ``engraving.json`` nested under ``<label>/<object_id>/<mode>/``,
        # but engraving records already carry the label directory name
        # verbatim in their own ``label`` field. Checking both covers either
        # source without the browser needing to know which one it has.
        field = None
        if object_id and (keyword is None or keyword):
            for r in self._source.records(title=item, object_id=object_id, limit=10_000):
                rec_path = Path(str(r.get("path", "")))
                if (_clean_stem(r.get("filename_stem", "")) == (item or "") and
                        (rec_path.parent.name == (keyword or "") or
                         r.get("label") == (keyword or ""))):
                    keyword = r.get("label") or keyword
                    field = r.get("field") or field
                    break

        # ── establish the destination's canonical semantic context. Title
        # and Letter return to their existing generic sentinel values (the
        # prior browse scope must never leak into the destination); Field
        # and Keyword are set to the target's own values. ────────────────
        self._item_combo.blockSignals(True)
        idx = self._item_combo.findData(None)
        self._item_combo.setCurrentIndex(max(0, idx))
        self._item_combo.blockSignals(False)

        self._letter_combo.blockSignals(True)
        for i in range(self._letter_combo.count()):
            if self._letter_combo.itemData(i) == ALL:
                self._letter_combo.setCurrentIndex(i)
                break
        self._letter_combo.blockSignals(False)

        final_field = field if field not in (None, "", ALL) else ALL
        self._field_combo.blockSignals(True)
        self._field_combo.clear()
        self._field_combo.addItem("<All Fields>", userData=ALL)
        if final_field != ALL:
            self._field_combo.addItem(final_field, userData=final_field)
            self._field_combo.setCurrentIndex(1)
        else:
            self._field_combo.setCurrentIndex(0)
        self._field_combo.blockSignals(False)
        # Emit currentIndexChanged so _refresh_color runs and the selected
        # field displays in TEXT colour (not the grey placeholder colour).
        self._field_combo.currentIndexChanged.emit(self._field_combo.currentIndex())

        # ── establish the final filter state, then locate the target's exact
        # position within that SAME filtered+sorted result set — never assume
        # it is on page 0 or scoped to the source's prior title/letter/media.
        # ``records()`` uses the identical WHERE/ORDER BY as ``page()`` (see
        # illustration_index.query_records/query_page), so index i in the
        # full bounded result list is the same index i that paginates
        # identically to what the grid will display. ───────────────────────
        self._selected_index = -1
        self._page_index     = 0
        final_keyword = keyword or ALL

        # Refresh _filtered_items/_total_items from the real current query
        # now (rather than relying only on _rebuild_grid's cached-status
        # guard below) — the source itself reports an empty page whenever
        # its index is genuinely unusable, so this can never disagree with
        # what _rebuild_grid is about to show, even if this browser's own
        # cached _index_status hasn't been refreshed yet.
        self._query_current_page(label=final_keyword)

        full_matches: list[dict] = []
        abs_idx = -1
        if object_id or final_field != ALL or final_keyword != ALL:
            full_matches = self._source.records(
                title=None, field=final_field, letter=ALL, label=final_keyword,
            )
        if object_id:
            for i, r in enumerate(full_matches):
                if (_record_object_id(r) == object_id and
                        _clean_stem(r.get("filename_stem", "")) == (item or "")):
                    abs_idx = i
                    break

        # ── update keyword combo to reflect the selection ──────────────────
        self._keyword_combo.blockSignals(True)
        self._keyword_combo.clear()
        self._keyword_combo.addItem("<All Keywords>", userData=ALL)
        if keyword:
            self._keyword_combo.addItem(
                f"{keyword}  ({len(full_matches)})", userData=keyword
            )
            self._keyword_combo.setCurrentIndex(1)
        else:
            self._keyword_combo.setCurrentIndex(0)
        self._keyword_combo.blockSignals(False)
        # Emit currentIndexChanged so _refresh_color runs and the selected
        # keyword displays in TEXT colour (not the grey placeholder colour).
        self._keyword_combo.currentIndexChanged.emit(self._keyword_combo.currentIndex())

        # ── rebuild grid and emit keyword signal ───────────────────────────
        self.keywordChanged.emit(keyword or "")
        self._rebuild_grid()

        # ── select the specific item at its real position, on its real page ─
        # select_index() computes the containing page from _page_size and
        # rebuilds the grid again only if that page differs from the current
        # one — so this always lands on the page that actually contains the
        # target, never just wherever page 0 of the query happens to be.
        if object_id and abs_idx >= 0:
            self.select_index(abs_idx)


    def navigate_to_filters(
        self,
        item: Optional[str] = None,
        field: Optional[str] = None,
        letter: Optional[str] = None,
        keyword: Optional[str] = None,
    ) -> None:
        """Set filter levels in cascade order (item → field → letter → keyword).

        When *item* is set alongside lower levels, the lower levels are deferred
        while the async combo-rebuild cascade triggered by changing the item
        combo completes. Keyword selection retries while its worker or bounded
        GUI population is active instead of assuming a fixed completion time.
        """
        if (
            self._index_status.get("status") == "loading"
            and not self._has_completed_catalog_load
            and any(value is not None for value in (item, field, letter, keyword))
        ):
            self._pending_initial_filters = {
                "item": item,
                "field": field,
                "letter": letter,
                "keyword": keyword,
            }
            self._show_pending_initial_filters()
            return

        if item is not None:
            for i in range(self._item_combo.count()):
                if self._item_combo.itemData(i) == item:
                    self._item_combo.setCurrentIndex(i)
                    break
            if field is not None or letter is not None or keyword is not None:
                _f, _l, _kw = field, letter, keyword
                defer_callback(self, lambda: self.navigate_to_filters(
                    field=_f, letter=_l, keyword=_kw), 250)
            return

        if field is not None:
            field_found = False
            for i in range(self._field_combo.count()):
                if self._field_combo.itemData(i) == field:
                    self._field_combo.setCurrentIndex(i)
                    field_found = True
                    break
            field_loading = self._index_status.get("status") == "loading"
            if not field_found and (field_loading or not self._field_combo.isEnabled()):
                # Initial cross-process navigation can arrive before the
                # catalog worker has populated Field. Retry only during that
                # transient unavailable state; an absent field remains a
                # harmless no-op once the cascade is ready.
                defer_callback(
                    self, lambda: self.navigate_to_filters(
                        field=field, letter=letter, keyword=keyword,
                    ), 50,
                )
                return
            if letter is not None or keyword is not None:
                _l, _kw = letter, keyword
                defer_callback(self, lambda: self.navigate_to_filters(
                    letter=_l, keyword=_kw), 250)
            return

        if letter is not None:
            for i in range(self._letter_combo.count()):
                if self._letter_combo.itemData(i) == letter:
                    self._letter_combo.setCurrentIndex(i)
                    break
            if keyword is not None:
                _kw = keyword
                defer_callback(self, lambda: self.navigate_to_filters(keyword=_kw), 250)
            return

        if keyword is not None:
            for i in range(self._keyword_combo.count()):
                if self._keyword_combo.itemData(i) == keyword:
                    self._keyword_combo.setCurrentIndex(i)
                    return
            if (
                self._keyword_loader is not None
                or self._keyword_population_timer.isActive()
                or not self._keyword_combo.isEnabled()
            ):
                defer_callback(
                    self, lambda: self.navigate_to_filters(keyword=keyword), 50,
                )

    def reset_filters(self) -> None:
        """Reset every filter level to its unrestricted "all" state:
        ``<All Media>`` / ``<All Titles>`` / ``<All Fields>`` / ``<A-Z>`` /
        ``<All Keywords>``.

        ``<All Media>`` (ALL_MEDIA) is a real, active cross-media query (see
        ``services.illustration_index.ALL_MEDIA``) — Media is no longer a
        permanent exception left untouched by a "reset to unrestricted"
        action; it is just another filter level with its own genuine "all"
        state, exactly like Title/Field/Letter/Keyword.

        Forces the cascade even when a combo is already at its first index
        (where ``setCurrentIndex`` to the same index would be a no-op and
        fire no signal).
        """
        self._source.set_selection_filter(None)
        self.selectionFilterChanged.emit(None)
        self._source.set_engraving_filter(None)
        self.engravingFilterChanged.emit(None)
        if self._media_type != ALL_MEDIA:
            self._media_combo.blockSignals(True)
            idx = self._media_combo.findData(ALL_MEDIA)
            self._media_combo.setCurrentIndex(max(0, idx))
            self._media_combo.blockSignals(False)
            self._media_type = ALL_MEDIA
            self.reload()
        # Temporarily move to -1 so going back to 0 always fires
        # currentIndexChanged and triggers the full cascade rebuild.
        self._item_combo.blockSignals(True)
        self._item_combo.setCurrentIndex(-1)
        self._item_combo.blockSignals(False)
        self._item_combo.setCurrentIndex(0)   # fires signal → cascade

    def select_index(self, abs_idx: int) -> None:
        """Select the item at *abs_idx* in the current filtered list.

        Navigates to the correct page automatically and emits
        ``selectionChanged``.
        """
        if not (0 <= abs_idx < self._total_items):
            return
        page = abs_idx // self._page_size
        if page != self._page_index:
            self._page_index = page
            self._rebuild_grid()
        page_idx = abs_idx % self._page_size
        self._on_cell_clicked(page_idx)

    def navigate_grid(self, delta_col: int, delta_row: int) -> None:
        """Move the grid selection by (*delta_col*, *delta_row*) cells.

        If nothing is selected, item 0 is selected regardless of direction.

        Left / right move linearly through the cell array and wrap naturally
        at row boundaries (hitting the right edge jumps to the first cell of
        the next row; hitting the left edge jumps to the last cell of the
        previous row).  Up / down move by a full row, staying in the same
        column.  All movement is clamped at the absolute first and last cell.
        """
        n = len(self._cells)
        if n == 0:
            return
        if self._selected_index < 0:
            self._on_cell_clicked(0)
            return
        cols     = max(1, self._grid_cols)
        page_idx = self._selected_index - self._page_index * self._page_size

        if delta_row != 0:
            # Up / down: jump one full row, stay in the same column
            row, col   = divmod(page_idx, cols)
            total_rows = (n - 1) // cols + 1
            new_row    = max(0, min(total_rows - 1, row + delta_row))
            new_idx    = min(new_row * cols + col, n - 1)
        else:
            # Left / right: move one step in reading order; wraps at row ends
            new_idx = max(0, min(n - 1, page_idx + delta_col))

        if new_idx != page_idx:
            self._on_cell_clicked(new_idx)
            if 0 <= new_idx < len(self._cells):
                self._scroll.ensureWidgetVisible(self._cells[new_idx])

    def refresh_highlights(self) -> None:
        """Update ``human_best`` highlight state on all visible cells.

        Lighter than a full ``refresh()`` — use after mark/unmark best
        operations where only the highlight border needs to change.
        """
        for i, cell in enumerate(self._cells):
            if i < len(self._filtered_items):
                cell.set_highlighted(
                    bool(self._filtered_items[i].get("human_best"))
                )

    # ------------------------------------------------------------------ UI construction

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Always build all sections — they may live inside the browser or be
        # placed externally when detach_controls=True.
        self.filter_panel    = self._build_filter_section()
        self.status_bar      = self._build_status_bar()
        self.pagination_panel = self._build_pagination_bar()

        if self._detach_controls:
            # Pure-grid mode: only the thumbnail area is in the browser widget.
            outer.addWidget(self._build_grid_area(), 1)
        else:
            outer.addWidget(self.filter_panel)
            outer.addWidget(self.status_bar)
            outer.addWidget(self._build_grid_area(), 1)
            outer.addWidget(self.pagination_panel)

    def _build_filter_section(self) -> QWidget:
        widget = QWidget()
        # No explicit background — inherits from parent (CollapsibleSection body)
        # so it matches the Sort and Info sections visually.
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SECTION_GAP)

        combo_style = (
            f"QComboBox {{ background: {theme.BTN_BG}; color: {theme.TEXT};"
            f" font-family: '{theme.FAMILY_UI}'; font-size: {theme.BASE_PT}pt;"
            f" font-weight: bold; border: none;"
            f" border-radius: 3px; padding: 0px 6px;"
            f" min-height: 24px; max-height: 24px; }}"
            f"QComboBox::drop-down {{ border: none; }}"
        )
        lbl_style = (
            f"color: {theme.TEXT_DIM}; font-family: '{theme.FAMILY_UI}';"
            f" font-size: {theme.BASE_PT}pt; font-weight: {theme.WEIGHT_UI}; background: transparent;"
        )

        def _combo(combo: QComboBox) -> None:
            def _refresh_color(_idx: int = 0, _c=combo) -> None:
                _col = theme.TEXT_DIM if _c.currentData() in (None, ALL, ALL_MEDIA) else theme.TEXT
                _c.setStyleSheet(
                    f"QComboBox {{ background: {theme.BTN_BG}; color: {_col};"
                    f" font-family: '{theme.FAMILY_UI}'; font-size: {theme.BASE_PT}pt;"
                    f" font-weight: {theme.WEIGHT_UI}; border: none;"
                    f" border-radius: 3px; padding: 0px 6px;"
                    f" min-height: 24px; max-height: 24px; }}"
                    f"QComboBox::drop-down {{ border: none; }}"
                )
            combo.currentIndexChanged.connect(_refresh_color)
            combo._refresh_color = _refresh_color
            _refresh_color()
            combo.setFocusPolicy(Qt.NoFocus)
            combo.setMaxVisibleItems(6)
            # AdjustToMinimumContentsLength decouples the combo's own width
            # from the length of its longest item — without this, a long
            # movie title or keyword label (Item/Keyword combos scan the
            # loaded catalog) makes QComboBox report a huge sizeHint()/
            # minimumSizeHint() that forces the whole Filter row (and thus
            # the Inspector) wider once the catalog populates. Matches the
            # same fix already used for shot_visualizer.py's movie_combo.
            combo.setMinimumContentsLength(8)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLength)
            # Attach the canonical popup view and styling
            attach_combo_popup(combo)
            layout.addWidget(combo)

        # Media — <All Media> (ALL_MEDIA) is a real, active cross-media query
        # state, not "nothing selected". A falsy media_type (UNINITIALIZED,
        # used only at construction time to skip all I/O) has no dropdown
        # entry of its own — the combo is simply left with no current
        # selection so it never visually implies a query is active.
        self._media_combo = QComboBox()
        self._media_combo.addItem("<All Media>", userData=ALL_MEDIA)
        for mt in MEDIA_TYPES:
            self._media_combo.addItem(mt, userData=mt)
        if self._media_type:
            idx = self._media_combo.findData(self._media_type)
            if idx >= 0:
                self._media_combo.setCurrentIndex(idx)
        else:
            self._media_combo.setCurrentIndex(-1)
        self._media_combo.currentIndexChanged.connect(self._on_media_changed)
        _combo(self._media_combo)

        # Item (film scope)
        self._item_combo = QComboBox()
        self._item_combo.currentIndexChanged.connect(self._on_item_changed)
        _combo(self._item_combo)

        # Field
        self._field_combo = QComboBox()
        self._field_combo.currentIndexChanged.connect(self._on_field_changed)
        _combo(self._field_combo)

        # Letter
        self._letter_combo = QComboBox()
        self._letter_combo.currentIndexChanged.connect(self._on_letter_changed)
        _combo(self._letter_combo)

        # Keyword
        self._keyword_combo = QComboBox()
        self._keyword_combo.currentIndexChanged.connect(self._on_keyword_changed)
        _combo(self._keyword_combo)

        # Let the browser intercept navigation keys from combo dropdowns
        for combo in (
            self._item_combo, self._field_combo,
            self._letter_combo, self._keyword_combo,
        ):
            combo.installEventFilter(self)

        return widget

    def _build_status_bar(self) -> QWidget:
        bar = QWidget()
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Thin sweep bar — always in layout (2 px) so the height is constant.
        # A custom widget paints a fixed-width ACCENT stripe that sweeps left
        # to right.  No QProgressBar track is ever drawn, so the idle state is
        # truly invisible and the animation colour is exact regardless of style.
        self._loading_bar = SweepBar(self)
        self._loading_timer = QTimer(self)
        self._loading_timer.setInterval(20)   # ~50 fps
        self._loading_timer.timeout.connect(self._loading_bar.tick)
        # NOTE: loading bar is NOT added to this layout; the caller (CatalogBrowser)
        # inserts it into the Filter section header via set_subbar() so it is
        # visible even when the Filter section is collapsed.

        # Status label — kept as an attribute but NOT added to the layout;
        # 'No items' is now shown inside the pagination bar between the arrows.
        self._status_lbl = QLabel("")
        return bar

    def _build_grid_area(self) -> QScrollArea:
        self._scroll = QScrollArea()
        self._scroll.setVerticalScrollBar(theme.JumpScrollBar())
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setFocusPolicy(Qt.NoFocus)
        self._scroll.viewport().installEventFilter(self)
        self._scroll.setStyleSheet(
            f"QScrollArea {{ background: {theme.CANVAS_BG}; border: none; }}"
        )

        self._grid_widget = QWidget()
        self._grid_widget.installEventFilter(self)
        self._grid_widget.setStyleSheet(f"background: {theme.CANVAS_BG};")
        self._grid_layout = QGridLayout(self._grid_widget)
        self._grid_layout.setContentsMargins(
            _THUMB_GAP, _THUMB_GAP, _THUMB_GAP, _THUMB_GAP
        )
        self._grid_layout.setSpacing(_THUMB_GAP)
        self._grid_layout.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        self._scroll.setWidget(self._grid_widget)
        return self._scroll

    def _build_pagination_bar(self) -> QWidget:
        bar = QWidget()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(4)

        # Use the shared action button stylesheet so pagination arrows use
        # the canonical highlight/hover/pressed/checked colors (ACCENT).
        _page_btn_style = theme.action_button_stylesheet()

        self._prev_btn = QPushButton("◀")
        self._prev_btn.setFixedSize(24, 24)
        self._prev_btn.setFocusPolicy(Qt.NoFocus)
        self._prev_btn.setStyleSheet(_page_btn_style)
        self._prev_btn.clicked.connect(self._on_prev_page)
        lay.addWidget(self._prev_btn)

        self._page_lbl = QLabel("—")
        self._page_lbl.setAlignment(Qt.AlignCenter)
        self._page_lbl.setStyleSheet(
            f"color: {theme.TEXT}; font-family: '{theme.FAMILY_MONO}';"
            f" font-size: {theme.BASE_PT}pt; font-weight: {theme.WEIGHT_MONO};"
        )
        lay.addWidget(self._page_lbl, 1)

        self._next_btn = QPushButton("▶")
        self._next_btn.setFixedSize(24, 24)
        self._next_btn.setFocusPolicy(Qt.NoFocus)
        self._next_btn.setStyleSheet(_page_btn_style)
        self._next_btn.clicked.connect(self._on_next_page)
        lay.addWidget(self._next_btn)

        return bar

    # ------------------------------------------------------------------ filter cascade

    def _on_media_changed(self, _idx: int) -> None:
        if self._updating:
            return
        self.interrupt_navigation()
        new_type = self._media_combo.currentData()  # ALL_MEDIA, "movie", or "gameplay"
        if new_type != self._media_type:
            self._media_type = new_type
            self.reload()

    def _on_item_changed(self, _idx: int) -> None:
        if self._updating:
            return
        self.interrupt_navigation()
        self._reset_filter_descendants("item")
        self._rebuild_field_combo()

    def _on_field_changed(self, _idx: int) -> None:
        if self._updating:
            return
        self.interrupt_navigation()
        self._reset_filter_descendants("field")
        self._rebuild_letter_combo()

    def _on_letter_changed(self, _idx: int) -> None:
        if self._updating:
            return
        self.interrupt_navigation()
        self._reset_filter_descendants("letter")
        self._rebuild_keyword_combo()

    def _on_keyword_changed(self, _idx: int) -> None:
        if self._updating:
            return
        self.interrupt_navigation()
        self._filtered_items = []
        self._total_items = 0
        self._selected_index = -1
        self._page_index     = 0
        self._clear_grid_presentation()
        self._update_pagination()
        self._apply_filters()

    # ------------------------------------------------------------------ combo rebuilds
    # Each level rebuilds the levels below it, ultimately ending at
    # _apply_filters() → _rebuild_grid().
    #
    # The cascade is PROGRESSIVE: each function increments _cascade_id,
    # does its own work synchronously, then schedules the next level via
    # QTimer.singleShot(0, …) so the event loop can repaint / animate
    # between steps.  A deferred lambda is a no-op when _cascade_id has
    # changed (i.e. a newer interaction started a fresh cascade).

    def _reset_filter_descendants(self, parent: str) -> None:
        """Clear controls and results below *parent* before fresh facets load."""
        descendants = {
            "media": (
                (self._item_combo, "<All Titles>", None),
                (self._field_combo, "<All Fields>", ALL),
                (self._letter_combo, "<A-Z>", ALL),
                (self._keyword_combo, "<All Keywords>", ALL),
            ),
            "item": (
                (self._field_combo, "<All Fields>", ALL),
                (self._letter_combo, "<A-Z>", ALL),
                (self._keyword_combo, "<All Keywords>", ALL),
            ),
            "field": (
                (self._letter_combo, "<A-Z>", ALL),
                (self._keyword_combo, "<All Keywords>", ALL),
            ),
            "letter": ((self._keyword_combo, "<All Keywords>", ALL),),
        }[parent]
        self._cascade_id += 1
        self._stop_keyword_loader()
        self._keyword_scope_items = None
        self._pending_keyword_labels = []
        self._pending_keyword_counts = {}
        self._pending_keyword_index = 0
        self._filtered_items = []
        self._total_items = 0
        self._selected_index = -1
        self._page_index = 0
        self._clear_grid_presentation()
        self._update_pagination()

        previous_updating = self._updating
        self._updating = True
        for combo, label, value in descendants:
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(label, userData=value)
            combo.setCurrentIndex(0)
            combo.setEnabled(False)
            combo.blockSignals(False)
            combo.currentIndexChanged.emit(combo.currentIndex())
        self._updating = previous_updating

    def _show_pending_initial_filters(self) -> None:
        filters = self._pending_initial_filters or {}
        combos = (
            (self._item_combo, "<All Titles>", None, filters.get("item")),
            (self._field_combo, "<All Fields>", ALL, filters.get("field")),
            (self._letter_combo, "<A-Z>", ALL, filters.get("letter")),
            (self._keyword_combo, "<All Keywords>", ALL, filters.get("keyword")),
        )
        previous_updating = self._updating
        self._updating = True
        for combo, label, generic_value, value in combos:
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(label, userData=generic_value)
            if value not in (None, "", ALL):
                combo.addItem(str(value), userData=value)
                combo.setCurrentIndex(1)
            else:
                combo.setCurrentIndex(0)
            combo.setEnabled(False)
            combo.blockSignals(False)
            combo.currentIndexChanged.emit(combo.currentIndex())
        self._updating = previous_updating

    def _clear_grid_presentation(self) -> None:
        """Remove displayed thumbnails without querying the former filters."""
        self._stop_loader()
        self._grid_population_timer.stop()
        self._pending_page_records = []
        self._pending_cell_index = 0
        self._pending_abs_start = 0
        self._grid_layout.setEnabled(True)
        self._grid_widget.setUpdatesEnabled(True)
        self._grid_widget.setVisible(True)
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self._cells = []
        self._grid_widget.update()

    def _rebuild_item_combo(self) -> None:
        """Rebuild the Item (film) combo from all loaded items."""
        phase_start = time.perf_counter()
        self._cascade_id += 1
        _cid = self._cascade_id
        if self._filter_cache:
            films = self._filter_cache["films"]
        else:
            films = sorted(
                set(
                    _clean_stem(r.get("filename_stem", ""))
                    for r in self._all_items
                    if r.get("filename_stem")
                ),
                key=str.casefold,
            )
        initial_filters = self._pending_initial_filters or {}
        prev = initial_filters.get("item", self._item_combo.currentData())
        self._item_combo.blockSignals(True)
        self._item_combo.clear()
        self._item_combo.addItem("<All Titles>", userData=None)
        for stem in films:
            self._item_combo.addItem(stem, userData=stem)
        idx = self._item_combo.findData(prev)
        self._item_combo.setCurrentIndex(max(0, idx))
        self._item_combo.setEnabled(bool(self._media_type))
        self._item_combo.blockSignals(False)
        previous_updating = self._updating
        if initial_filters:
            self._updating = True
        self._item_combo.currentIndexChanged.emit(self._item_combo.currentIndex())
        self._updating = previous_updating
        _timing_print(
            self._timing_start,
            "GUI",
            f"Title combo populated titles={self._item_combo.count() - 1}",
            phase_start,
        )
        defer_callback(self, lambda: self._rebuild_field_combo() if self._cascade_id == _cid else None)

    def _rebuild_field_combo(self) -> None:
        """Rebuild the Field combo for the current item scope."""
        phase_start = time.perf_counter()
        self._cascade_id += 1
        _cid = self._cascade_id
        scope = self._item_combo.currentData()  # None → all
        facets = self._source.facets(
            title=scope,
            human_best=None,
            engraved=None,
            include_titles=False,
            include_letters=False,
            include_labels=False,
        )
        present = set(facets.get("fields", []))

        initial_filters = self._pending_initial_filters or {}
        prev = initial_filters.get("field", self._field_combo.currentData())
        self._field_combo.blockSignals(True)
        self._field_combo.clear()
        self._field_combo.addItem("<All Fields>", userData=ALL)
        for f in self._FIELD_ORDER:
            if f != ALL and f in present:
                self._field_combo.addItem(f, userData=f)
        for f in sorted(present - set(self._FIELD_ORDER) - {ALL}):
            self._field_combo.addItem(f, userData=f)
        idx = self._field_combo.findData(prev)
        self._field_combo.setCurrentIndex(max(0, idx))
        self._field_combo.setEnabled(True)
        self._field_combo.blockSignals(False)
        previous_updating = self._updating
        if initial_filters:
            self._updating = True
        self._field_combo.currentIndexChanged.emit(self._field_combo.currentIndex())
        self._updating = previous_updating
        _timing_print(
            self._timing_start,
            "GUI",
            f"Field combo populated fields={self._field_combo.count() - 1}",
            phase_start,
        )
        defer_callback(self, lambda: self._rebuild_letter_combo() if self._cascade_id == _cid else None)

    def _rebuild_letter_combo(self) -> None:
        """Rebuild the Letter combo for the current item+field scope."""
        phase_start = time.perf_counter()
        self._cascade_id += 1
        _cid = self._cascade_id
        scope = self._item_combo.currentData()
        field = self._field_combo.currentData() or ALL
        facets = self._source.facets(
            title=scope,
            field=field,
            human_best=None,
            engraved=None,
            include_titles=False,
            include_fields=False,
            include_labels=False,
        )
        letters = facets.get("letters", [])
        initial_filters = self._pending_initial_filters or {}
        prev = initial_filters.get("letter", self._letter_combo.currentData())
        self._letter_combo.blockSignals(True)
        self._letter_combo.clear()
        self._letter_combo.addItem("<A-Z>", userData=ALL)
        for ch in letters:
            self._letter_combo.addItem(ch, userData=ch)
        idx = self._letter_combo.findData(prev)
        self._letter_combo.setCurrentIndex(max(0, idx))
        self._letter_combo.setEnabled(True)
        self._letter_combo.blockSignals(False)
        previous_updating = self._updating
        if initial_filters:
            self._updating = True
        self._letter_combo.currentIndexChanged.emit(self._letter_combo.currentIndex())
        self._updating = previous_updating
        _timing_print(
            self._timing_start,
            "GUI",
            f"Letter combo populated letters={self._letter_combo.count() - 1}",
            phase_start,
        )
        defer_callback(self, lambda: self._rebuild_keyword_combo() if self._cascade_id == _cid else None)

    def _rebuild_keyword_combo(self, *, refresh_only: bool = False) -> None:
        """Rebuild the Keyword combo for the current item+field+letter scope."""
        self._cascade_id += 1
        _cid = self._cascade_id
        scope  = self._item_combo.currentData()
        field  = self._field_combo.currentData()  or ALL
        letter = self._letter_combo.currentData() or ALL
        self._stop_keyword_loader()
        self._keyword_refresh_only = refresh_only
        self._keyword_scope_items = None
        initial_filters = self._pending_initial_filters or {}
        self._pending_keyword_previous = (
            initial_filters.get("keyword")
            if initial_filters.get("keyword") is not None
            else self._keyword_combo.currentData() or ALL
        )
        self._provisional_keyword = (
            self._pending_keyword_previous
            if self._pending_keyword_previous not in (None, "", ALL)
            else None
        )
        self._pending_initial_filters = None
        self._keyword_combo.blockSignals(True)
        self._keyword_combo.clear()
        self._keyword_combo.addItem("<All Keywords>", userData=ALL)
        if self._provisional_keyword is not None:
            self._keyword_combo.addItem(
                self._provisional_keyword, userData=self._provisional_keyword,
            )
            self._keyword_combo.setCurrentIndex(1)
        else:
            self._keyword_combo.setCurrentIndex(0)
        self._keyword_combo.blockSignals(False)
        self._keyword_combo.setEnabled(False)
        self._loading_bar.start()
        self._loading_timer.start()
        self._keyword_loader = _KeywordLoader(
            self._source, scope, field, letter,
            timing_start=self._timing_start, parent=self,
        )
        self._keyword_loader.loaded.connect(self._on_keywords_loaded)
        self._keyword_loader.finished.connect(self._keyword_loader.deleteLater)
        self._keyword_loader.start()
        _timing_print(
            self._timing_start,
            "GUI",
            "Keyword worker started "
            f"scope={scope or '<all>'} field={field} letter={letter}",
        )

    def _on_keywords_loaded(self) -> None:
        loader = self._keyword_loader
        if loader is None:
            return
        sender = self.sender()
        if sender is not None and sender is not loader:
            return
        phase_start = time.perf_counter()
        self._keyword_scope_items = None
        self._pending_keyword_labels = loader.result_labels
        self._pending_keyword_counts = loader.result_counts
        self._pending_keyword_index = 0
        self._pending_keyword_cascade = self._cascade_id
        self._keyword_loader = None
        self._keyword_population_timer.start(0)
        _timing_print(
            self._timing_start,
            "GUI",
            f"Keyword worker result received labels={len(self._pending_keyword_labels)} "
            "from indexed facets",
            phase_start,
        )

    def _append_keyword_batch(self, batch_size: int = 100) -> None:
        phase_start = time.perf_counter()
        if not self._keyword_refresh_only and self._pending_keyword_cascade != self._cascade_id:
            return
        stop = min(
            self._pending_keyword_index + batch_size,
            len(self._pending_keyword_labels),
        )
        for index in range(self._pending_keyword_index, stop):
            label = self._pending_keyword_labels[index]
            if label == self._provisional_keyword:
                provisional_index = self._keyword_combo.findData(label)
                if provisional_index >= 0:
                    self._keyword_combo.setItemText(
                        provisional_index,
                        f"{label}  ({self._pending_keyword_counts[label]})",
                    )
                    continue
            self._keyword_combo.addItem(
                f"{label}  ({self._pending_keyword_counts[label]})", userData=label
            )
        self._pending_keyword_index = stop
        if stop < len(self._pending_keyword_labels):
            if self._pending_keyword_index == batch_size:
                _timing_print(
                    self._timing_start,
                    "GUI",
                    f"Keyword combo first batch rows={stop}",
                    phase_start,
                )
            self._keyword_population_timer.start(0)
            return

        if (
            self._provisional_keyword is not None
            and self._provisional_keyword not in self._pending_keyword_counts
        ):
            provisional_index = self._keyword_combo.findData(self._provisional_keyword)
            if provisional_index >= 0:
                if self._keyword_refresh_only:
                    self._keyword_combo.setItemText(
                        provisional_index, f"{self._provisional_keyword}  (0)",
                    )
                else:
                    self._keyword_combo.removeItem(provisional_index)
        index = self._keyword_combo.findData(self._pending_keyword_previous)
        self._keyword_combo.blockSignals(True)
        self._keyword_combo.setCurrentIndex(max(0, index))
        self._keyword_combo.blockSignals(False)
        self._keyword_combo.setEnabled(True)
        self._provisional_keyword = None
        self._pending_keyword_labels = []
        self._pending_keyword_counts = {}
        if self._keyword_refresh_only:
            if not self._grid_population_timer.isActive():
                self._loading_timer.stop()
                self._loading_bar.stop()
        else:
            self._keyword_combo.currentIndexChanged.emit(self._keyword_combo.currentIndex())
        _timing_print(
            self._timing_start,
            "GUI",
            f"Keyword combo populated labels={self._keyword_combo.count() - 1}",
            phase_start,
        )

    def _apply_filters(self) -> None:
        """Apply all five filter levels and rebuild the grid."""
        phase_start = time.perf_counter()
        _cid = self._cascade_id   # capture — don't increment here
        scope   = self._item_combo.currentData()
        field   = self._field_combo.currentData()  or ALL
        letter  = self._letter_combo.currentData() or ALL
        keyword = self._keyword_combo.currentData() or ALL

        result = self._query_current_page()
        records = result["records"]
        _timing_print(
            self._timing_start,
            "GUI",
            f"default filters applied records={len(records)} keyword={keyword}",
            phase_start,
        )
        # Emit the active keyword so the Filter section title stays current.
        kw_data = self._keyword_combo.currentData()
        self.keywordChanged.emit(kw_data if (kw_data and kw_data != ALL) else "")
        # Defer the grid rebuild one final tick so the UI reflects the updated
        # combo state and status bar before the (potentially slow) cell creation.
        defer_callback(self, lambda: self._rebuild_grid() if self._cascade_id == _cid else None)

    # ------------------------------------------------------------------ grid

    def _cols(self) -> int:
        """Compute number of grid columns from the current viewport width."""
        vw = self._scroll.viewport().width()
        if vw <= 0:
            vw = 200
        size = self._thumb_size
        if self._zoom_manager is not None:
            size = round(size * self._zoom_manager.zoom())
        return max(1, (vw - _THUMB_GAP) // (size + _THUMB_GAP))

    def request_reflow(self) -> None:
        if self._zoom_manager is None:
            return
        self._grid_cols = self._cols()
        for index, cell in enumerate(self._cells):
            cell.set_zoom(self._zoom_manager.zoom())
            self._grid_layout.addWidget(
                cell, index // self._grid_cols, index % self._grid_cols
            )
        self._grid_layout.activate()
        defer_callback(self, self._ensure_selection_visible)

    def _ensure_selection_visible(self) -> None:
        local = self._selected_index - self._page_index * self._page_size
        if 0 <= local < len(self._cells):
            self._scroll.ensureWidgetVisible(self._cells[local])

    @property
    def _page_size(self) -> int:
        """Page capacity at the unzoomed thumbnail size.

        Zoom reflows the loaded page without changing its offsets or querying
        another page. Window resizing still adjusts the bounded page capacity.
        """
        vw = self._scroll.viewport().width()
        cols = max(1, ((vw if vw > 0 else 200) - _THUMB_GAP)
                   // (self._thumb_size + _THUMB_GAP))
        vh   = self._scroll.viewport().height()
        if vh <= 0:
            return max(1, cols * 3)
        rows = max(1, (vh - _THUMB_GAP) // (self._thumb_size + _THUMB_GAP))
        return max(1, cols * rows)

    def _current_page_records(self) -> list[dict]:
        return list(self._filtered_items)

    def _query_current_page(self, label: Optional[str] = None) -> dict:
        result = self._source.page(
            title=self._item_combo.currentData(),
            field=self._field_combo.currentData() or ALL,
            letter=self._letter_combo.currentData() or ALL,
            label=label or self._keyword_combo.currentData() or ALL,
            offset=self._page_index * self._page_size,
            limit=self._page_size,
        )
        self._filtered_items = list(result.get("records", []))
        self._total_items = int(result.get("total", 0))
        self._index_status.update({key: result[key] for key in ("status", "usable") if key in result})
        self._index_status.pop("error", None)
        if result.get("error"):
            self._index_status["error"] = result["error"]
        return result

    def set_selection_filter(self, value: bool | None) -> None:
        if value == self._source._selection_filter:
            return
        self._source.set_selection_filter(value)
        self.selectionFilterChanged.emit(value)
        self._apply_selection_filters()

    def set_engraving_filter(self, value: bool | None) -> None:
        if value == self._source._engraving_filter:
            return
        self._source.set_engraving_filter(value)
        self.engravingFilterChanged.emit(value)
        self._apply_selection_filters()

    def _apply_selection_filters(self) -> None:
        self.interrupt_navigation()
        self.navigationStarted.emit()
        if not self._has_completed_catalog_load:
            self.reload()
            return
        self._page_index = 0
        self._selected_index = -1
        self._rebuild_keyword_combo(refresh_only=True)
        self._query_current_page()
        self._rebuild_grid(query=False)

    def refresh_selection(self, *, force: bool = False) -> None:
        """Reconcile a curated item with the indexed page, retaining existing cells."""
        record = self.currentItem()
        predicate = self._source._selection_filter
        if not force and (record is None or predicate is None or bool(record.get("human_best")) == predicate):
            self.refresh_highlights()
            return
        selected = self._selected_index
        old_cells = {
            (str(rec.get("path")), rec.get("location_revision")): cell
            for rec, cell in zip(self._filtered_items, self._cells)
        }
        self._stop_loader()
        self._grid_population_timer.stop()
        self._pending_page_records = []
        self._query_current_page()
        last_page = max(0, (self._total_items - 1) // self._page_size)
        if self._page_index > last_page:
            self._page_index = last_page
            self._query_current_page()
        self._selected_index = -1
        self._cells = []
        self._pending_abs_start = self._page_index * self._page_size
        self._grid_cols = self._cols()
        self._grid_page_size = self._page_size
        missing_images = []
        for index, rec in enumerate(self._filtered_items):
            cell = old_cells.pop((str(rec.get("path")), rec.get("location_revision")), None)
            if cell is None:
                self._append_cell(index, rec)
                cell = self._cells[-1]
            else:
                cell._index = index
                cell.set_selected(False)
                cell.set_highlighted(bool(rec.get("human_best")))
                self._grid_layout.addWidget(cell, index // self._grid_cols, index % self._grid_cols)
                self._cells.append(cell)
            if cell.pixmap() is None or cell.pixmap().isNull():
                missing_images.append(index)
        for cell in old_cells.values():
            self._grid_layout.removeWidget(cell)
            cell.hide()
            cell.deleteLater()
        self._update_status()
        self._update_pagination()
        if self._filtered_items:
            if selected >= 0:
                target = min(selected, self._total_items - 1) - self._pending_abs_start
                self._on_cell_clicked(target)
            if missing_images:
                self._start_loader(missing_images)
        else:
            self.navigationStarted.emit()
        self._rebuild_keyword_combo(refresh_only=True)
        self.pageReady.emit()

    def _rebuild_grid(self, query: bool = True) -> None:
        """Clear the grid and populate it with ThumbnailCell widgets for the
        current page of filtered items in bounded event-loop batches."""
        phase_start = time.perf_counter()
        self._stop_loader()
        self._grid_population_timer.stop()
        self._pending_page_records = []
        self._pending_cell_index = 0
        self._grid_layout.setEnabled(True)
        self._grid_widget.setUpdatesEnabled(True)
        self._grid_widget.setVisible(True)
        if query and (self._index_status.get("status") == "ready" or self._index_status.get("usable")):
            self._query_current_page()

        # Remove all existing cells from the layout and destroy them.
        destroy_start = time.perf_counter()
        destroyed = self._grid_layout.count()
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self._cells = []
        _timing_print(
            self._timing_start,
            "GUI",
            f"old thumbnail cells destroyed cells={destroyed}",
            destroy_start,
        )

        page_start = time.perf_counter()
        self._pending_page_records = self._current_page_records()
        self._grid_page_size = self._page_size
        self._grid_cols = self._cols()
        self._pending_abs_start = self._page_index * self._page_size
        self._update_status()
        self._update_pagination()
        _timing_print(
            self._timing_start,
            "GUI",
            f"pagination resolved total_records={self._total_items} "
            f"page_items={len(self._pending_page_records)} page_size={self._page_size} "
            f"columns={self._grid_cols}",
            page_start,
        )

        if not self._pending_page_records:
            if self._catalog_loader is None or not self._catalog_loader.isRunning():
                self._loading_timer.stop()
                self._loading_bar.stop()
                if self._index_status.get("status") != "loading":
                    self._timing_mark_ready("no visible thumbnails")
            self.pageReady.emit()
            return

        self._loading_bar.start()
        self._loading_timer.start()
        self._grid_widget.setUpdatesEnabled(False)
        self._grid_widget.setVisible(False)
        self._grid_layout.setEnabled(False)
        self._grid_population_timer.start(0)
        _timing_print(
            self._timing_start,
            "GUI",
            f"thumbnail cell population started page_items={len(self._pending_page_records)}",
            phase_start,
        )

    def _append_cell_batch(self, batch_size: int = 20) -> None:
        """Append one bounded batch of current-page cells on the GUI thread."""
        phase_start = time.perf_counter()
        start = self._pending_cell_index
        stop = min(
            self._pending_cell_index + batch_size,
            len(self._pending_page_records),
        )
        for index in range(self._pending_cell_index, stop):
            rec = self._pending_page_records[index]
            self._append_cell(index, rec)
        self._pending_cell_index = stop
        if start == 0:
            _timing_print(
                self._timing_start,
                "GUI",
                f"first thumbnail cell batch created cells={stop - start}",
                phase_start,
            )
        if stop < len(self._pending_page_records):
            self._grid_population_timer.start(0)
            return

        self._pending_page_records = []
        self._grid_layout.setEnabled(True)
        self._grid_widget.setVisible(True)
        self._grid_widget.setUpdatesEnabled(True)
        self._grid_widget.updateGeometry()
        self._grid_widget.update()
        _timing_print(
            self._timing_start,
            "GUI",
            f"visible thumbnail cells complete cells={len(self._cells)}",
            phase_start,
        )
        QTimer.singleShot(0, self._timing_layout_repaint_complete)
        self._loading_timer.stop()
        self._loading_bar.stop()
        target = getattr(self, "_navigation_selection", None)
        if target is not None:
            self._navigation_selection = None
            if not self.select_current_page_record("path", target):
                self.navigationFinished.emit("Destination removed during navigation")
            else:
                self.navigationFinished.emit("")
        self._start_loader()
        self.pageReady.emit()

    def _timing_layout_repaint_complete(self) -> None:
        _timing_print(self._timing_start, "GUI", "post-cell layout/repaint tick")

    def _timing_mark_ready(self, detail: str) -> None:
        if self._timing_start is None or self._timing_ready:
            return
        self._timing_ready = True
        self._timing_heartbeat.stop()
        _timing_print(
            self._timing_start,
            "GUI",
            f"SILHOUETTES READY {detail}",
        )

    def _append_cell(self, index: int, rec: dict) -> None:
        """Create and attach one cell from the pending current page."""
        label       = rec.get("label", "")
        stem        = rec.get("filename_stem", "")
        frame       = rec.get("frame", "")
        is_best     = bool(rec.get("human_best"))
        abs_idx     = self._pending_abs_start + index
        is_selected = abs_idx == self._selected_index

        tip = f"{label}  {_clean_stem(stem)}"
        if frame:
            tip += f"  f:{frame}"

        cell = ThumbnailCell(index=index, size=self._thumb_size, tooltip=tip)
        if self._zoom_manager is not None:
            cell.set_zoom(self._zoom_manager.zoom())
            cell.installEventFilter(self)
        cell.set_light_bg(self._light_bg)
        cell.set_selected(is_selected)
        cell.set_highlighted(is_best)
        cell.clicked.connect(self._on_cell_clicked)
        cell.doubleClicked.connect(self._on_cell_double_clicked)

        # Build drag-and-drop payload via source thumbnail resolution so
        # non-JSON-backed sources (e.g. engraving output paths) can drag
        # their actual image file instead of a derived sidecar path.
        drag_path = self._source.thumbnail_path(rec)
        if drag_path is None:
            path_raw = rec.get("path")
            if path_raw:
                drag_path = Path(str(path_raw)).with_suffix(".png")
        if drag_path is not None:
            cell.drag_path = str(drag_path)
            cell.drag_meta = {
                k: str(v) if isinstance(v, Path) else v
                for k, v in rec.items()
                if not isinstance(v, (dict, list))
            }

        self._grid_layout.addWidget(
            cell, index // self._grid_cols, index % self._grid_cols
        )
        self._cells.append(cell)

    def _start_loader(self, indices: Optional[list[int]] = None) -> None:
        """Start a ThumbnailLoader for the current page records."""
        page_records = self._current_page_records()
        if not page_records:
            return
        if indices is not None:
            page_records = [page_records[index] for index in indices]
        load_size = self._thumb_size
        if self._zoom_manager is not None:
            load_size = round(load_size * self._zoom_manager._max)
        self._loader = ThumbnailLoader(
            page_records, load_size,
            path_for=self._source.thumbnail_path,
            timing_start=self._timing_start,
        )
        self._loader.page_indices = indices
        self._loader.thumbReady.connect(self._on_thumb_ready)
        self._loader.loadFinished.connect(self._on_thumb_load_finished)
        self._loader.start()
        _timing_print(
            self._timing_start,
            "GUI",
            f"thumbnail decode worker started requested={len(page_records)}",
        )

    def _stop_loader(self, wait_ms: int = 0) -> None:
        """Cancel any running loader and wait for it to stop."""
        if self._loader:
            # Disconnect before cancelling so stale thumbReady signals
            # queued in the event loop do not update the (already rebuilt) cells.
            try:
                self._loader.thumbReady.disconnect(self._on_thumb_ready)
            except (TypeError, RuntimeError):
                pass
            try:
                self._loader.loadFinished.disconnect(self._on_thumb_load_finished)
            except (TypeError, RuntimeError):
                pass
            if self._loader.isRunning():
                self._loader.cancel()
                if wait_ms:
                    self._loader.wait(wait_ms)
                self._loader.finished.connect(self._loader.deleteLater)
                self._loader.setParent(self)
        self._loader = None

    def _on_thumb_ready(self, idx: int, qimg: QImage) -> None:
        if self.sender() is not None and self.sender() is not self._loader:
            return
        indices = getattr(self._loader, "page_indices", None)
        if indices is not None:
            idx = indices[idx]
        if 0 <= idx < len(self._cells):
            phase_start = time.perf_counter()
            self._cells[idx].set_image(qimg)
            if not self._timing_first_thumbnail:
                self._timing_first_thumbnail = True
                _timing_print(
                    self._timing_start,
                    "GUI",
                    f"first thumbnail delivered and painted record_index={idx}",
                    phase_start,
                )

    def _on_thumb_load_finished(self, loaded: int) -> None:
        if self.sender() is not None and self.sender() is not self._loader:
            return
        _timing_print(
            self._timing_start,
            "GUI",
            f"visible thumbnail completion received loaded={loaded} cells={len(self._cells)}",
        )
        self._timing_mark_ready(
            f"visible_thumbnails={loaded} cells={len(self._cells)}"
        )

    def _update_status(self) -> None:
        pass  # 'No items' is now shown in the pagination bar via _update_pagination

    def _update_pagination(self) -> None:
        total      = self._total_items
        page_count = max(1, math.ceil(total / self._page_size))
        status = self._index_status.get("status")
        self._page_lbl.setToolTip(self._index_status.get("error", ""))
        if total == 0 or status == "error":
            messages = {
                "loading": "Loading",
                "missing": "Index missing",
                "stale": "Index stale",
                "error": "Index error",
            }
            self._page_lbl.setText(messages.get(status, "No items"))
            self._prev_btn.setEnabled(False)
            self._next_btn.setEnabled(False)
        else:
            prefix = "Stale · " if self._index_status.get("status") == "stale" else ""
            self._page_lbl.setText(
                f"{prefix}{self._page_index + 1} / {page_count} ({total})"
            )
            self._prev_btn.setEnabled(self._page_index > 0)
            self._next_btn.setEnabled(self._page_index < page_count - 1)

    # ------------------------------------------------------------------ selection

    def _on_cell_clicked(self, idx: int) -> None:
        if getattr(self, "_navigation_selection", None) is not None:
            self.interrupt_navigation()
        abs_idx = self._page_index * self._page_size + idx

        # Deselect the previously selected cell (if it is on this page)
        prev_page_idx = self._selected_index - self._page_index * self._page_size
        if 0 <= prev_page_idx < len(self._cells):
            self._cells[prev_page_idx].set_selected(False)

        self._selected_index = abs_idx

        if 0 <= idx < len(self._cells):
            self._cells[idx].set_selected(True)

        item = self.currentItem()
        if item is not None:
            self.selectionChanged.emit(item)

    def _on_cell_double_clicked(self, idx: int) -> None:
        if self._selected_index != self._page_index * self._page_size + idx:
            self._on_cell_clicked(idx)
        item = self.currentItem()
        if item is not None:
            self.itemActivated.emit(item)

    # ------------------------------------------------------------------ pagination

    def _on_prev_page(self) -> None:
        self.interrupt_navigation()
        if self._page_index > 0:
            self._page_index -= 1
            self._selected_index = self._page_index * self._page_size  # jump to first cell
            self._rebuild_grid()

    def _on_next_page(self) -> None:
        self.interrupt_navigation()
        page_count = max(
            1, math.ceil(self._total_items / self._page_size)
        )
        if self._page_index < page_count - 1:
            self._page_index += 1
            self._selected_index = self._page_index * self._page_size  # jump to first cell
            self._rebuild_grid()

    # ------------------------------------------------------------------ keyboard navigation

    @staticmethod
    def _step_combo(combo: QComboBox, delta: int) -> None:
        """Advance *combo* by *delta* steps, wrapping at the ends."""
        n = combo.count()
        if n == 0:
            return
        combo.setCurrentIndex((combo.currentIndex() + delta) % n)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self.handle_zoom_key(event):
            return
        key = event.key()
        mod = event.modifiers()
        shift = bool(mod & Qt.ShiftModifier) and not (
            mod & (Qt.ControlModifier | Qt.MetaModifier | Qt.AltModifier)
        )
        if key == Qt.Key_Home:
            self._step_combo(self._item_combo, -1)
        elif key == Qt.Key_End:
            self._step_combo(self._item_combo, 1)
        elif key == Qt.Key_PageUp:
            self._step_combo(self._field_combo, -1)
        elif key == Qt.Key_PageDown:
            self._step_combo(self._field_combo, 1)
        elif key == Qt.Key_Up:
            if shift:
                self._step_combo(self._keyword_combo, -1)
            else:
                self.navigate_grid(0, -1)
        elif key == Qt.Key_Down:
            if shift:
                self._step_combo(self._keyword_combo, 1)
            else:
                self.navigate_grid(0, 1)
        elif key == Qt.Key_Left:
            if shift:
                self._on_prev_page()
            else:
                self.navigate_grid(-1, 0)
        elif key == Qt.Key_Right:
            if shift:
                self._on_next_page()
            else:
                self.navigate_grid(1, 0)
        else:
            super().keyPressEvent(event)

    def handle_zoom_key(self, event) -> bool:
        if (self._zoom_manager is not None and self.isVisible()
                and self._zoom_manager.handle_key_event(event, 1.0)):
            event.accept()
            return True
        return False

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """Redirect navigation keys from combo dropdowns to the browser."""
        if (event.type() == QEvent.Wheel
                and (obj in (self._scroll.viewport(), self._grid_widget)
                     or isinstance(obj, ThumbnailCell))
                and self._zoom_manager is not None and self.isVisible()
                and self._zoom_manager.handle_wheel_event(event)):
            return True
        if event.type() == QEvent.KeyPress:
            nav_keys = {
                Qt.Key_Home, Qt.Key_End,
                Qt.Key_PageUp, Qt.Key_PageDown,
                Qt.Key_Up, Qt.Key_Down,
                Qt.Key_Left, Qt.Key_Right,
            }
            if event.key() in nav_keys:
                self.keyPressEvent(event)
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------ resize

    def resizeEvent(self, event) -> None:  # noqa: N802
        """Re-layout the grid when the browser is resized."""
        super().resizeEvent(event)
        if self._cells:
            cols = self._cols()
            self._grid_cols = cols   # keep in sync with the new layout
            for i, cell in enumerate(self._cells):
                self._grid_layout.addWidget(cell, i // cols, i % cols)
        # Rebuild after the user stops dragging the window edge.
        self._resize_timer.start(120)

    def _on_resize_settled(self) -> None:
        """Called ~120 ms after the last resize event.

        Rebuilds the grid if the viewport now fits a different number of
        thumbnails than are currently shown.
        """
        if not self._total_items:
            return
        if getattr(self, "_navigation_selection", None) is not None:
            self.navigate_to_record(self._exact_destination_identity)
            return
        new_size = self._page_size
        if new_size != getattr(self, "_grid_page_size", new_size):
            if self.currentItem() is not None and getattr(self, "_exact_destination_identity", None):
                from visualizers.components.illustration_source import record_identity, EngravingSource
                kind = "engravings" if isinstance(self._source, EngravingSource) else "silhouettes"
                self.navigate_to_record(record_identity(self.currentItem(), kind))
                return
            self._page_index = 0
            self._rebuild_grid()

