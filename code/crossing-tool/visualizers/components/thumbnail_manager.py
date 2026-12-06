"""ThumbnailManager — small owner for progressive thumbnail loading.

This helper centralizes the lifecycle and signal wiring for
``ThumbnailLoader`` without embedding any metadata-specific logic.

It receives the records list, a `path_for(record)` resolver, and an
`apply_callback(index, QImage)` that it will call on every delivered
thumbnail. The manager owns creating / stopping the loader and forwards
thumbReady events to the provided callback.
"""

from __future__ import annotations

from typing import Callable, Optional, Any

from PyQt5.QtCore import QObject
from PyQt5.QtGui import QImage

from visualizers.components.thumbnail_loader import ThumbnailLoader


class ThumbnailManager(QObject):
    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._parent = parent
        self._loader: Optional[ThumbnailLoader] = None
        self._apply_cb: Optional[Callable[[int, QImage], None]] = None
        self._finished_cb: Optional[Callable[[], None]] = None

    def start(
        self,
        records: list[dict],
        size: int,
        path_for: Callable[[dict], Optional[Any]],
        apply_callback: Callable[[int, QImage], None],
        finished_callback: Optional[Callable[[], None]] = None,
    ) -> None:
        """Start a new ThumbnailLoader for *records*.

        If a previous loader is active it will be stopped first.
        """
        # Stop any existing loader
        self.stop()

        if not records:
            return

        self._apply_cb = apply_callback
        self._finished_cb = finished_callback
        self._loader = ThumbnailLoader(records, size, path_for=path_for, parent=self)
        self._loader.thumbReady.connect(self._on_thumb_ready)
        self._loader.loadFinished.connect(self._on_load_finished)
        self._loader.start()

    def stop(self) -> None:
        """Stop and release the current loader (if any)."""
        if self._loader is None:
            return
        self._apply_cb = None
        self._finished_cb = None
        try:
            self._loader.thumbReady.disconnect(self._on_thumb_ready)
            self._loader.loadFinished.disconnect(self._on_load_finished)
        except (TypeError, RuntimeError):
            pass
        self._loader.cancel()
        self._loader.wait()
        self._loader.deleteLater()
        self._loader = None

    def _on_load_finished(self, loaded: int) -> None:
        if self.sender() is self._loader and not self._loader._cancelled:
            if self._finished_cb is not None:
                self._finished_cb()

    def _on_thumb_ready(self, index: int, qimg: QImage) -> None:
        """Internal slot: forward the delivered QImage to the callback."""
        if self.sender() is not self._loader:
            return
        try:
            if self._apply_cb is not None:
                self._apply_cb(index, qimg)
        except Exception:
            # Ensure loader continues even if the callback misbehaves
            pass
