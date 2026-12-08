# Mosaic

![Mosaic Visualizer screenshot](./images/visualizers/visualizer-mosaic.png)

The `Mosaic` visualizer is a live visual search browser. Enter a query and it displays a scrollable grid of matching shot frames extracted directly from the video files.

Open it with:

```
crossing visualizer mosaic
```

## Layout

### Left — Image Grid

A scrollable, zoomable mosaic of video frame thumbnails. Each tile is captioned with the film title and year. Tiles reflow automatically when the window is resized.

- **Zoom**: `Ctrl` + scroll wheel
- **Pan**: scroll wheel or scrollbars

### Right — Control Panel

#### Scope

Select **<All Media>** to search both `movie` and `gameplay`, or select one media
type and optionally restrict results to a single title. Use **<All Titles>** to search
all titles in the selected media scope.

#### Shot Type

Restrict eligible shots by their exact annotation `type`, such as `diegetic` or
`graphics`. **<All Shot Types>** leaves this unrestricted; **<untyped>** selects
shots whose type is absent or blank. This filter is independent of **Field**: Shot
Type chooses *which shots* are eligible, while Field chooses *which annotation
property* the search term matches. Type values come from the derived Illustration
index, which denormalizes the source annotation type during `crossing index
illustration`; rebuild that index after changing annotation types.

#### Field

The annotation field to search against (e.g. `objects`, `wearing`, `action`, `humans`),
or **<All Fields>** to search across every field.

With a concrete Shot Type selected, Field contains only indexed silhouette fields
present for that type. Returning to **<All Shot Types>** restores Mosaic's normal
annotation field list.

#### Search

Type a search term and click one of the search mode buttons:

| Button | Description |
|---|---|
| **Search** | Full-text search across the selected field |
| **Clear** | Remove current browser results; available only when results are shown |
| **Best** | Return only the single best-matching shot per film |
| **Shots** | Search at shot granularity (default) |
| **Scenes** | Group results by scene |
| **PDF** | Generate and save a mosaic PDF |
| **Video** | Export a video montage of matched shots |

#### Options

| Option | Description |
|---|---|
| Limit | Maximum number of results (default 50) |
| Limit per movie | Cap results to this many shots per film |
| FPS | Frame rate for video export |
| Dur (s) | Duration per shot in video export |

#### Vocabulary

A worker-loaded list of indexed terms. The selected annotation field determines the
source automatically: structured fields use canonical vocabulary, while
`description` and `text` use derived free-text vocabulary. Selecting **<All Fields>**
merges both indexed families. Derived terms retain their free-text
provenance and never enter the canonical artifact. The list defaults to **<All Fields>**
when Mosaic opens and whenever the selected browse field changes. Use the Vocabulary
sort dropdown to order terms by count, alphabetically, or by count with alphabetical
ordering inside each equal-count group. Use the following dropdown to show **<A-Z>**
terms or jump to one initial letter. Click any term to place it in the Search
field.

When a concrete Shot Type is selected, the Vocabulary panel instead uses
type-conditioned silhouette-label counts from the Illustration index. This keeps
Shot Type, Field, and Vocabulary facets aligned without reopening annotation JSON
files at runtime.

Changing Media, Shot Type, or Field immediately clears dependent controls and the
Vocabulary table before the next index query starts. Fresh Field choices and the
**<A-Z>** menu appear only with the replacement vocabulary result, so stale terms
and filter choices never remain visible during a refresh.

Large **<A-Z>** lists are populated in 40-row GUI-thread batches, with layout and
painting enabled between batches. The list grows progressively while the
Vocabulary indicator remains active; it is not hidden until a final full-table
layout. Index retrieval runs in a worker, not widget construction. If the index is
missing or stale, Mosaic shows that state instead of scanning annotations; use
**Rebuild Vocabulary** to rebuild it explicitly through the canonical CLI.

Canonical and derived browse vocabulary are distinct from the typed free-text
**Search** workflow and from semantic retrieval. Searching a selected term still uses
the normal Mosaic annotation search; choosing an annotation field does not trigger
embedding retrieval.

## Activation and loading lifecycle

- Standalone startup uses `run_visualizer_window`; F4 uses the shared
  `KeyboardManager` and `switch_to_visualizer`. Both construct the same
  `MosaicVisualizer` and start vocabulary work from its first show.
- F4 from Project uses its existing launcher. From another visualizer it may
  create a hidden Project launcher hub, but that hub no longer starts dashboard
  statistics/vocabulary loading until Project itself is shown.
- Raising an existing Mosaic does not reload or reset its controls. Closing
  invalidates pending requests and joins owned workers. Reopening retains
  completed content and selection, or restarts interrupted vocabulary/facet work.
- Window geometry, Inspector sections, zoom and vocabulary sort use existing
  preferences. Media/title/type/field/query and result selection are retained
  on the live window; they are not separately restored from persisted browse
  filters on every activation. Explicit Project field/type navigation still
  requests its destination scope.
- Title metadata/combo construction still runs synchronously. Shot-type queries,
  vocabulary index reads/merge/sort and conditioned facets use existing workers;
  results are guarded by request IDs. Result delivery builds the navigation combo
  and vocabulary widgets on the GUI thread. Batches yield between row groups.
- Hiding Mosaic stops its sweep timer; showing resumes it only if loading.
  Success, error and close stop the loading indicator. Ordinary opening does not
  invoke search, query-BEST frame inference, exports or vocabulary rebuilding.

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `Home` | Previous title in scope |
| `End` | Next title in scope |
| `PgUp` / `PgDn` | Previous / next annotation field |
| `Escape` / `Ctrl+Q` / `Ctrl+W` | Close |

## Requirements

Video files must be present under `media/videos/<media_type>/`. Annotation data is read from `data/annotations/`.
