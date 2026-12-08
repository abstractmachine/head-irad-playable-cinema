# Palette

![Palette Visualizer screenshot](./images/visualizers/visualizer-palette.png)

The `Palette` visualizer displays the per-shot color palette for an entire film at a glance — a scrollable grid of color swatches showing the dominant foreground and background colors of every shot in sequence.

Open it with:

```
crossing visualizer palette
crossing visualizer palette --media gameplay
```

## Layout

### Top Bar

- **Movie** dropdown — select the film to browse
- Shot count and coverage summary (e.g. `852/852 shots with palette`)
- Clustering algorithm and date label
- **Dark-scene warnings** checkbox — highlight shots with very low luminance
- **Show palette strip** checkbox — toggle a color strip overlay

### Main — Palette Grid

A scrollable grid of 16:9 swatches, one per shot in chronological order. Each swatch:

- Is **filled** with the shot's dominant **background color**
- Has a **dot** in the center showing the dominant **foreground color**

This makes it easy to see the film's overall color progression at a glance — dark scenes cluster toward black backgrounds, warm scenes show earthy tones, outdoor daylight scenes show blue skies and sandy tones.

The grid reflowing automatically when the window is resized.

## Loading and selection

The window is shown before metadata discovery and selected-title reads start.
The existing worker/admission mechanism reads only the selected media's metadata
and selected title's frame/review data. Other titles are not opened.

The Inspector restores the previous media, title, stable shot selection and
All Frames/Single Frame mode. Explicit `--media` overrides the saved media.
Geometry, panel visibility and zoom keep their existing preferences.

- **Single Frame** does not construct the inactive All Frames grid.
- **All Frames** uses the shared best-fit grid, constructing only exposed cells.
  At the default fit-all zoom every frame is exposed; zooming in bounds widget
  and image work to the viewport. Existing proportions and selection/scrubbing
  behavior are unchanged.
- Exposed cells are built in hidden 40-cell batches and revealed once, without
  relaying out a growing hierarchy after each batch.
- Shared thumbnail workers decode only exposed images and visible Inspector
  previews. Larger zoom requests suitably larger thumbnails. Native-resolution
  image loading is deferred to Single Frame, preserving pipette accuracy.
- Raising a loaded window does not reread its resources. Close interrupts owned
  work; reopening resumes missing work and retains completed selection/content.
  Superseded title results cannot replace the current title. Read failures appear
  explicitly in the Inspector.

Combo insertion, selected-frame display derivation, visible widget construction,
painting/scaling and explicit review/generation actions remain synchronous where
required. Cancellation waits for a currently executing filesystem/image read to
finish; it does not forcibly terminate threads. Ordinary browsing does not generate
palettes or initialize inference models. Palette extraction and focus/ambiance
semantics are unchanged.

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `Home` | Previous film |
| `End` | Next film |
| `Escape` / `Ctrl+Q` / `Ctrl+W` | Close |

## Requirements

Palette data must be built first with `crossing palette build`. Data is read from `data/palettes/`.
