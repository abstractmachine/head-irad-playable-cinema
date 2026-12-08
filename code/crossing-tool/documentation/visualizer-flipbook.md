# Flipbook

![Flipbook Visualizer screenshot](./images/visualizers/visualizer-flipbook.png)

The `Flipbook` visualizer displays a cinematic motif flipbook for a film — a compact grid where every shot is represented as a color swatch labeled with its assigned motif word.

Open it with:

```
crossing visualizer flipbook
crossing visualizer flipbook --media gameplay
```

## Layout

### Top Bar

- **Movie** dropdown — select the film to browse
- **Title** field — the motif title for the film (editable)
- Shot / motif / page count summary
- **Export PDF** button — save the current flipbook as a PDF

### Main — Page Grid

A scrollable grid of 16:9 page thumbnails, one per shot. Each thumbnail:

- Is filled with the shot's **palette background color**
- Shows the shot's **motif word** centered in the **palette foreground color**, typeset in Libre Clarendon

The grid reflowing automatically when the window is resized. Front and back cover pages are included as the first and last tiles.

Words shown in **bold** or high-contrast indicate strong motif assignments. Shots without a motif word appear as plain color blocks.

## Loading and selection

The window is shown before metadata/annotation discovery. Discovery and the
selected title's existing annotation/palette/motif/shotlist join run in owned
workers using canonical resource resolution. Only the selected title is joined;
the existing per-title loaded state avoids repeating that work on a revisit.
Opening does not generate missing resources or initialize models.

The previous title and relative scroll position are restored per media scope;
geometry, panel visibility and zoom retain their existing preferences. Page
descriptors retain their original order, cover composition and text/colour
rendering. The shared best-fit grid constructs only viewport-intersecting page
widgets, in hidden 40-cell batches with one completed-viewport reveal. At default
fit-all zoom all pages are exposed; zooming in avoids offscreen widget construction.
Text pages do not invoke thumbnail/image decoding.

Raising an already-loaded window does not rediscover titles, rejoin data or
reconstruct its completed cells. Closing interrupts reads and stops population;
reopening resumes interrupted work. Superseded title results are discarded and
read failures are displayed explicitly. Title editing and PDF export are disabled
while the selected title is loading. Export still uses the entire selected book,
not just visible page widgets.

Font registration, combo insertion, selected-book summary counting, visible page
construction/font metrics/painting and explicit PDF export remain synchronous.
Cancellation cooperates at read boundaries; a currently executing filesystem read
must finish before its worker can stop.

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `Home` | Previous film |
| `End` | Next film |
| `Ctrl+Plus` / `Ctrl+Equals` / `Ctrl+Minus` | Zoom in / in / out, from window or browser focus |
| `Ctrl+P` | Export PDF for the current film |
| `Escape` / `Ctrl+Q` / `Ctrl+W` | Close |

## Requirements

Both motif data (`data/motifs/`) and palette data (`data/palettes/`) must be generated before the flipbook can be displayed. Run `crossing motif build` and `crossing palette build` first.
