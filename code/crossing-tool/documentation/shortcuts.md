# Keyboard Shortcuts

All navigation keys are defined centrally in `tool/shortcuts.py`.

## Visualizers (shared)

Function keys open or raise a visualizer from any Crossing window:

| Key | Visualizer |
|-----|------------|
| `F1` | Project |
| `F2` | [Catalog](visualizer-catalog.md) (formerly Metadata) |
| `F3` | [Shotlist](visualizer-shotlist.md) |
| `F4` | Mosaic |
| `F5` | Cloud |
| `F6` | Segmentation |
| `F7` | Illustration |
| `F8` | Flipbook |
| `F9` | Palette |
| `F10` | Book |
| `F12` | Sync |

`F11` is unassigned. `F3` retains the current film/shot when raising an existing
Shotlist; if none is listening, it opens Shotlist. Ctrl/Alt/Meta-modified function
keys are not intercepted.

| Key | Flipbook | Palette | Mosaic | Cloud | All others |
|-----|----------|---------|--------|-------|------------|
| `Home` / `End` | Previous / Next title | Previous / Next title | Previous / Next title | Previous / Next title | — |
| `PgUp` / `PgDn` | — | — | Previous / Next field | Previous / Next field | — |
| `Ctrl+Q` / `Ctrl+W` | Close | Close | Close | Close | Close |

## Catalog thumbnail zoom

`Ctrl+Plus` / `Ctrl+Equals` zoom in, `Ctrl+Minus` zooms out, and `Ctrl+0`
resets the active tab's zoom. `Ctrl+wheel` and the Inspector Zoom buttons use
the same zoom state.

## Illustration thumbnail zoom

In both Silhouettes and Engravings, `Ctrl+Plus` / `Ctrl+Equals` zoom in,
`Ctrl+Minus` zooms out, and `Ctrl+0` resets zoom. `Ctrl+wheel` over the grid
and the Inspector's **Zoom +** / **Zoom -** buttons use the same state.
Only the active tab responds; each tab remembers its own zoom.

## Shotlist Visualizer

| Key | Action |
|-----|--------|
| `Space` | Play / Pause |
| `↑` / `↓` | Previous / Next shot |
| `←` / `→` | Step one frame back / forward |
| `Shift+←` / `Shift+→` | Step one second back / forward |
| `PgUp` / `PgDn` | Previous / Next scene (item) |
| `Home` / `End` | Previous / Next title in list |
| `E` | Jump to end frame of current shot |
| `B` | Jump to best frame of current shot |
| `Shift+B` | Set current frame as best frame |
| `Ctrl+B` | Clear best frame |
| `I` | Toggle Ignore flag on current shot |
| `C` | Toggle Continue (play past shot boundaries) |
| `G` | Toggle gremlins overlay |
| `M` | Merge scene at current shot |
| `Shift+M` | Merge with previous scene |
| `N` | Split scene at current shot |
| `Shift+N` | Split shot at current frame |
| `Ctrl+S` | Save changes |
| `Ctrl+Q` / `Ctrl+W` | Close window |
