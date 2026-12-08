"""AspectGridWidget — shared best-fit grid layout for uniform-aspect cells.

This is a minimal extraction of the grid-reflow algorithm that used to be
implemented twice, near-identically, as a private ``_GridWidget`` inside
both ``palette_visualizer.py`` and ``flipbook_visualizer.py``. Both browse
a single movie's worth of same-size, fixed-aspect-ratio cells (colour
swatches / page thumbnails) and want the column count that maximizes
on-screen cell area within the available viewport.

`AspectGridWidget` also owns an optional zoom multiplier so it can be
driven by the shared `ZoomManager` the way Metadata's `FlowWidget` is:
at the default zoom (1.0) the layout is byte-for-byte the original
best-fit computation (no scrolling); away from 1.0 the baseline cell
size is scaled and the column count is recomputed so cells never
overflow the viewport width — extra rows (and a wrapping QScrollArea)
absorb the zoom instead, mirroring `FlowWidget`/Metadata's zoom model.
"""

from __future__ import annotations

import math
from typing import Callable, List, Optional

from PyQt5.QtCore import QRect, QTimer, pyqtSignal
from PyQt5.QtWidgets import QWidget, QSizePolicy


class AspectGridWidget(QWidget):
    populationFinished = pyqtSignal()

    def __init__(
        self,
        aspect: float = 16 / 9,
        gap: int = 4,
        margin: int = 10,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cells: List[QWidget] = []
        self._aspect = aspect
        self._gap = gap
        self._margin = margin
        self._zoom = 1.0
        self._columns = 1
        self._item_count = 0
        self._factory: Optional[Callable[[int], QWidget]] = None
        self._indexed_cells: dict[int, QWidget] = {}
        self._pending_indices: list[int] = []
        self._pending_index = 0
        self._cell_rect = (0, 0, 1, 1)
        self._population_timer = QTimer(self)
        self._population_timer.setSingleShot(True)
        self._population_timer.timeout.connect(self._append_cells)
        self._active = True
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    # ------------------------------------------------------------------ cells
    def set_cells(self, cells: List[QWidget]) -> None:
        self.clear_cells()
        self._cells = list(cells)
        for cell in self._cells:
            cell.setParent(self)
            cell.show()
        self.request_reflow()

    def clear_cells(self) -> None:
        cells = self.cells()
        self._population_timer.stop()
        self._pending_indices = []
        self._factory = None
        self._item_count = 0
        self._indexed_cells = {}
        for cell in cells:
            cell.hide()
            cell.deleteLater()
        self._cells = []
        self.request_reflow()

    def set_item_factory(self, count: int, factory: Callable[[int], QWidget]) -> None:
        """Keep the original grid geometry but construct only exposed cells."""
        self.clear_cells()
        self._item_count = count
        self._factory = factory
        self.request_reflow()

    def set_active(self, active: bool) -> None:
        self._active = active
        if active:
            self.request_reflow()
        else:
            self._population_timer.stop()

    def cell(self, index: int) -> Optional[QWidget]:
        return self._indexed_cells.get(index)

    def item_rect(self, index: int) -> QRect:
        x0, y0, width, height = self._cell_rect
        row, col = divmod(index, self.columns())
        return QRect(x0 + col * (width + self._gap),
                     y0 + row * (height + self._gap), width, height)

    def refresh_visible(self) -> None:
        if self._factory is None or not self._active or not self.isVisible():
            return
        viewport = self.parentWidget()
        if viewport is None:
            return
        visible = QRect(-self.x(), -self.y(), viewport.width(), viewport.height())
        _, y0, _, height = self._cell_rect
        first_row = max(0, (visible.top() - y0) // (height + self._gap))
        last_row = max(first_row, (visible.bottom() - y0) // (height + self._gap))
        wanted = {
            index for index in range(
                first_row * self.columns(),
                min(self._item_count, (last_row + 1) * self.columns()),
            )
            if self.item_rect(index).intersects(visible)
        }
        for index in self._indexed_cells.keys() - wanted:
            cell = self._indexed_cells.pop(index)
            cell.hide()
            cell.deleteLater()
        self._cells = [self._indexed_cells[index] for index in sorted(self._indexed_cells)]
        for index, cell in self._indexed_cells.items():
            cell.setGeometry(self.item_rect(index))
        self._pending_indices = sorted(wanted - self._indexed_cells.keys())
        self._pending_index = 0
        if self._pending_indices:
            self._population_timer.start(0)
        else:
            for cell in self._cells:
                cell.show()
            self.populationFinished.emit()

    def _append_cells(self) -> None:
        if not self._active or self._factory is None or not self.isVisible():
            return
        stop = min(self._pending_index + 40, len(self._pending_indices))
        batch = self._pending_indices[self._pending_index:stop]
        for index in batch:
            cell = self._factory(index)
            cell.setParent(self)
            cell.setGeometry(self.item_rect(index))
            self._indexed_cells[index] = cell
        self._pending_index = stop
        if stop < len(self._pending_indices):
            self._population_timer.start(0)
        else:
            # Reveal a completed viewport once, never a growing hierarchy.
            self._cells = self.cells()
            for cell in self._cells:
                cell.show()
            self.populationFinished.emit()

    def cells(self) -> List[QWidget]:
        if self._factory is not None:
            return [self._indexed_cells[index] for index in sorted(self._indexed_cells)]
        return list(self._cells)

    def columns(self) -> int:
        """Columns in the current layout, for row-wise keyboard navigation."""
        return max(1, self._columns)

    # ------------------------------------------------------------------ aspect
    def aspect(self) -> float:
        return self._aspect

    def set_aspect(self, aspect: float) -> None:
        """Set the cell width:height ratio, e.g. a movie's real frame ratio."""
        aspect = float(aspect)
        if aspect > 0 and abs(aspect - self._aspect) > 1e-6:
            self._aspect = aspect
            self.request_reflow()

    # ------------------------------------------------------------------ zoom
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        self.request_reflow()

    # ------------------------------------------------------------------ layout
    def request_reflow(self) -> None:
        self._reflow()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._reflow()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh_visible()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._population_timer.stop()
        super().hideEvent(event)

    def _reflow(self) -> None:
        n = self._item_count if self._factory is not None else len(self._cells)
        if n == 0:
            self.setMinimumHeight(1)
            return

        # Use the scroll-area viewport (our parent once embedded) for the
        # available area, mirroring FlowWidget's technique — this stays the
        # *visible* viewport size even once zoom has made our own height
        # taller than it (and thus scrollable).
        parent = self.parentWidget()
        avail_w = parent.width() if parent is not None else self.width()
        avail_h = parent.height() if parent is not None else self.height()
        W = max(1, avail_w - 2 * self._margin)
        H = max(1, avail_h - 2 * self._margin)

        # Baseline (zoom == 1.0): the column count that maximises cell area
        # while fitting every cell inside W x H at a fixed aspect ratio.
        # This is the original Palette/Flipbook algorithm, unchanged.
        best_area = 0.0
        best_cols = 1
        best_cw = 0.0
        best_ch = 0.0
        for cols in range(1, n + 1):
            rows = math.ceil(n / cols)
            cw = (W - (cols - 1) * self._gap) / cols
            ch = cw / self._aspect
            if rows * ch + (rows - 1) * self._gap > H:
                ch = (H - (rows - 1) * self._gap) / rows
                cw = ch * self._aspect
            if cw <= 0 or ch <= 0:
                continue
            area = cw * ch
            if area > best_area:
                best_area, best_cols, best_cw, best_ch = area, cols, cw, ch

        if best_area <= 0:
            return

        if abs(self._zoom - 1.0) < 1e-6:
            # Identical to the pre-zoom behavior: no scrolling, grid is
            # centered in the available area.
            cols = best_cols
            cell_w = max(1, int(best_cw))
            cell_h = max(1, int(best_ch))
        else:
            # Scale the baseline cell width by zoom, then recompute how
            # many columns of that size fit across W so cells never
            # overflow horizontally — extra rows (and vertical scrolling)
            # absorb zooming in, exactly like FlowWidget/ZoomManager.
            target_cw = max(1.0, best_cw * self._zoom)
            cols = max(1, min(n, int((W + self._gap + 1e-6) // (target_cw + self._gap))))
            cell_w = max(1, int((W - (cols - 1) * self._gap) / cols))
            cell_h = max(1, int(cell_w / self._aspect))

        rows = math.ceil(n / cols)
        self._columns = cols
        grid_w = cols * cell_w + (cols - 1) * self._gap
        grid_h = rows * cell_h + (rows - 1) * self._gap

        x0 = self._margin + max(0, (W - grid_w) // 2)
        # Centre vertically when everything fits; otherwise anchor to the
        # top so a wrapping QScrollArea scrolls down through the overflow.
        y0 = self._margin + max(0, (H - grid_h) // 2) if grid_h <= H else self._margin

        if self._factory is not None:
            self._cell_rect = (int(x0), int(y0), cell_w, cell_h)
            self.setMinimumHeight(max(1, int(grid_h + 2 * self._margin)))
            self.refresh_visible()
            return

        for i, cell in enumerate(self._cells):
            row, col = divmod(i, cols)
            x = x0 + col * (cell_w + self._gap)
            y = y0 + row * (cell_h + self._gap)
            cell.setGeometry(int(x), int(y), cell_w, cell_h)

        self.setMinimumHeight(max(1, int(grid_h + 2 * self._margin)))
