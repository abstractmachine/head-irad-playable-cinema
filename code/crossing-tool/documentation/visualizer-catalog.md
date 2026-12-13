# Catalog

![Catalog Visualizer screenshot (previously named Metadata)](./images/visualizers/visualizer-metadata.png)

The `Catalog` visualizer (previously named Metadata) is a canonical two-pane browser:

- left: tabbed thumbnail browser
- right: single `Info` inspector

The browser has two tabs: **Movies** and **Gameplay**. Selecting a thumbnail updates the inspector.

Open it with:

```
crossing visualizer catalog
```

The former `crossing metadata` and `crossing visualizer metadata` commands
are no longer accepted. Use `crossing catalog` for catalog management and
`crossing visualizer catalog` for this browser. Existing preferences are retained.
The Catalog name describes the media browser, not a storage directory or a
change to metadata semantics.

## Layout

The browser shows a grid of thumbnails using the canonical Crossing thumbnail cell styling. Movies use poster images; gameplay uses first-frame or existing gameplay thumbnails.

Displaying these images requires neither a palette nor shot annotations or a
shotlist. Project's movie and gameplay rectangles use neutral grey styling,
independent of palette caches. Explicit thumbnail-colour indexing remains
separate from browsing. See [Project Tools](visualizer-project.md#tools).

The inspector contains one collapsible section, `Info`, using the shared inspector table contract.

## Navigation

Use the `Movies` and `Gameplay` tabs to switch between datasets. Arrow keys move selection within the active grid, and the window keeps the canonical `TAB` / `SHIFT+TAB` shortcuts used by the other visualizers.

On launch, Catalog requests foreground activation and focuses the active browser
after the window is shown; no initial mouse click is needed. It uses the
[shared window geometry preferences](visualizers.md#window-focus-and-geometry),
retaining the existing `window_metadata` preference key.

`Ctrl+Plus` or `Ctrl+Equals` enlarges thumbnails; `Ctrl+Minus` reduces them,
and `Ctrl+0` resets zoom. These shortcuts work with window, browser or thumbnail
focus and affect only the active tab. Inspector Zoom buttons and `Ctrl+wheel`
use the same zoom state, limits and saved preferences.

Press `F2` from any visualizer to open or raise Catalog. The Project dashboard's
Movies and Gameplay headers open Catalog on the corresponding tab.

Closing Catalog cancels unfinished thumbnail work. Reopening the retained window
resumes only unfinished thumbnails in both tabs, preserving loaded images and
selection. A completed grid is reused without restarting its thumbnail worker.

## Requirements

Thumbnails are read from `media/thumbnails/<media_type>/`. Metadata is read from `data/metadata/`.
