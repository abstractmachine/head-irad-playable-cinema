# Illustration

![Illustration Visualizer screenshot](./images/visualizers/visualizer-illustration.png)

The `Illustration` visualizer browses extracted object silhouettes and generated engravings. It reads compact browse indexes so large catalogs open without scanning every metadata sidecar.

Open it with:

```
crossing visualizer illustration
```

Explicitly refresh only a changed family with
`crossing index illustration --media movie --kind silhouettes` (or
`--kind engravings`). Omitting `--kind` rebuilds both; `--media both` selects
both movie and gameplay scopes. Browsing never rebuilds these indexes.

## Layout

### Left — Thumbnail Grid

Displays a viewport-sized page of silhouettes or engravings. Page cells are populated incrementally so large catalogs do not block the window.

Click any thumbnail to select it and view its metadata in the Object panel.

### Right — Control Panel

The Silhouettes tab orders its existing sections as **Selection**, **Engraving**
(engraving state), **Filter**, **Sort**, **Tools**, **Info**, **Annotation**.
The Engravings tab uses **Selection**, **Filter**, **Mode**, **Tools**, **Info**;
sections not applicable to that tab are not added. Tools precedes the
variable-height details so its buttons do not move as Info or Annotation changes
during navigation. Existing expansion preferences and controls are unchanged.

#### Selection

The dropdown at the top of each inspector defaults to **<All Silhouettes>**
or **<All Engravings>**. Choose **Marked** / **Unmarked** for silhouettes, or
**Selected** / **Unselected** for engravings.

Selection filters the complete indexed collection within the current media scope,
not just the loaded page. It combines with title, field, letter, vocabulary and
engraving mode filters; use their unrestricted values to browse marked items
across every title and category. Pagination and keyword counts reflect the
selection filter. A chosen vocabulary label with no matches stays selected with
a zero count rather than silently widening the query.
Title, field and letter choices remain available across marker states, including
after a media change, so switching Selection does not hide reachable scopes.

In a filtered collection, **Enter** or the existing marking/selection button removes
an item when its new marker no longer matches. Selection moves to the following
item, or the preceding item at the end; an exhausted final page moves back.
The current page is reconciled through the existing index query, retaining
unchanged cells and thumbnails and filling its vacant place when another item
is available. No index rebuild or full browser reload occurs. Negative filters
behave symmetrically when marking an item. Ordinary arrow/mouse navigation keeps
the fast loaded-record path.

#### Engraving state (silhouettes)

The independent **<All States>** / **Engraved** / **Not Engraved** dropdown
checks linked engravings in `frame` mode, matching Illustration's default
generation mode. It combines with Marked/Unmarked and all existing browse
filters. **Marked + Not Engraved** is the pending engraving collection.

Availability comes from indexed canonical resource relationships, not silhouette
JSON scans or retained generation runs. A failed attempt or an unlinked experiment
remains pending. Generation and removal completion refresh the bounded page
without rebuilding the silhouette index. Exact navigation resets both Selection
and engraving state so an explicitly requested destination cannot be hidden.

#### Scope

Filter by **All films** or a specific film title.

#### Field

The annotation field the silhouettes were extracted from (e.g. `objects`, `animals`, `humans`).

#### Label

The vocabulary term to browse. The count of matching objects is shown in parentheses (e.g. `American flag (327)`).

Changing a filter clears every control below it to its generic value and removes
the current thumbnail page before fresh facets are loaded. The dependent controls
remain disabled until their replacement values are ready, so stale filter choices
and thumbnails are never displayed during a refresh.

#### Quality Filters

Sliders to refine which silhouettes are shown:

| Filter | Description |
|---|---|
| Min usefulness | Minimum usefulness score (CLIP confidence that the cutout matches the label) |
| Min fullness | Minimum coverage of the silhouette's bounding box |
| Min size | Minimum size of the object relative to the frame |
| Max overlap (%) | Maximum allowed overlap with other objects in the same shot |
| Min semantic label | Minimum semantic similarity to the label word |
| Min semantic field | Minimum semantic similarity within the annotation field |

#### Sort by

Sort the grid by `usefulness`, `size`, `fullness`, or other quality metrics.

#### Object (detail panel)

When a thumbnail is selected, shows its metadata:

- `label`, `film`, `shot`, `frame`
- `confidence`, `usefulness`, `fullness`, `size`, `overlap`
- `semantic_label`, `semantic_field`
- `model`

Historical Valid / Questionable / Unverifiable controls and evidence panels are
retired. Ordinary source media, shot, frame, annotation and model information,
engraving generation details and active/inactive assignment semantics remain.
Old classification-section preferences are no longer read or written.

**Open in Shotlist →** — jump to the source shot in the Shotlist Visualizer.

## Local engraving workflow

In **Silhouettes**, select an object and click **Mark** / **Unmark**, or press
**Enter**, to toggle its marking. Marked expresses an intention to generate an
engraving, not a judgement that the silhouette is objectively best. Multiple
objects per category may be marked. This commits only
`human_best` through canonical publication: identity, image pixels and assignment
are unchanged. Unmarking does not delete or deactivate the silhouette.
In **Engravings**, use **Select** / **Deselect** for Selected / Unselected state;
it uses the same persisted field and is independent of publication and human review.

**Review bot proposals** opens a proposal created by the MCP tool
`propose_engraving_sources`. Select each row to view its cut-out and, when
available, its stored frame image. Uncheck unsuitable entries and choose
**Apply** to mark the remaining sources using the same canonical operation as
**Mark**. Unchecked entries do not remove any existing marks. The stored frame
preview may not be the exact extraction frame: cancel and inspect the shot in
Shotlist when necessary, then reopen the proposal. A changed source invalidates
its proposal; ask the agent to propose it again. Applying the review does not
generate or publish an engraving.

**Engrave** generates the current silhouette with local Qwen and explicitly
links a successful derived result. Its state becomes **Linked** once generated;
**Derived** opens the linked engraving(s). **Generate Marked** uses local Qwen for the active
marked silhouettes without linked `frame` engravings in the selected media scope.
Both its pending count and generation cover all titles and categories in that
scope, independently of browse filters; All Media generates across both movie
and gameplay. Already-linked engravings in the requested mode are skipped.
During generation, the countdown retains the batch's original media scope.
Explicit single-item regeneration remains available through the existing CLI.
The existing subprocess, progress and cancellation controls are reused. Single
and batch controls show real repair/engrave step counts, stage transitions and
model-loading status from the verbose CLI stream, rather than animated dots
alone. Full stage messages remain available as button tooltips. No percentage
or ETA is invented for model loading.

Qwen retains its existing default configuration: structural repair, engraving,
exterior-background alpha processing and automatic gates. Its repair evidence is
the silhouette plus the exact registered source frame from the original shot
video. The canonical path does not add other same-shot context frames.
Engrave dispatches `crossing engraving generate`; Generate Marked dispatches
`crossing engraving batch`. Both default to local processing, with no remote
fallback. Both generation controls explicitly request `--evidence contextual`, preserving
the `frame`-identity production baseline. Both evidence configurations produce
isolated catalogue objects; `frame` describes source-frame support, not a
full-frame engraving. The final engraving stage receives the repaired object,
not the original cinematic frame separately. Testing a direct frame reference
at that final stage is future artistic research; current routing is unchanged.
Ordinary CLI generation, linking and reprocessing no longer need an additional
approval flag; the explicit actions authorize the existing canonical writers
internally. Validation, revisions, locking, publication and recovery remain.
Source silhouettes are never rewritten by artistic preparation. New publications
remain `needs_review`; **Selected** does not mean accepted.

Silhouette marking changes maintain only the affected instance in its existing
silhouette family/media index using the same scoped updater as engravings.
A ready index stays ready: Marked filtering and indexed markers update without a
rebuild or a silhouette collection scan. Existing stale evidence is not cleared;
a missing/incompatible silhouette index is only invalidated, never automatically
rebuilt. When the marked count is unavailable, **Generate Marked** remains usable:
its CLI retains current canonical marker discovery when the browse index is not
ready, rather than trusting an unavailable count. With a ready index, count and
batch selection reuse the same indexed pending predicate; counts do not load or
authenticate silhouette payloads or read engraving sidecars.

Engraving publication, replacement, review, Selected edits and canonical removal
update the affected instance's rows and count in the existing engraving index.
A missing/incompatible index is constructed at that write boundary from engraving
resources only. A previously stale index is not falsely marked clean by updating
one relationship. Ordinary browsing never reconstructs indexes.
Generation completion reloads the engraving browser and relationship lookup.
**Delete** uses the canonical reference-aware removal transaction, not directory
deletion; it retains source silhouettes, sibling modes and immutable runs, and
reports blockers.

**Rebuild Index** refreshes only the active tab's family and selected media scope.
An engraving rebuild authenticates registered engravings, their exact source
silhouettes and the associated media's annotation JSON for shot types; it never
enumerates the silhouette collection or unrelated annotation collections.
An integrity failure is reported rather than silently showing an empty successful
page; the pagination label's tooltip identifies the failing path. Rebuild failures
also show the actual error. Repair of an invalid canonical resource is separate
from refreshing its derived index.

For retained-run linking, human review and configurable local CLI generation,
see [Engravings](commands.md#engravings). OpenAI remains a separate CLI reference
provider; Illustration's existing generation buttons now use local Qwen.

## Navigation

| Key | Action |
|---|---|
| `↑` / `↓` | Previous / next label |
| `←` / `→` | Previous / next thumbnail in the grid |
| `Home` / `End` | Previous / next film |
| `PgUp` / `PgDn` | Previous / next annotation field |
| `Enter` | Mark / Unmark (silhouette), Select / Deselect (engraving) |
| `Ctrl+Plus` / `Ctrl+Equals` | Zoom in the active source tab |
| `Ctrl+Minus` | Zoom out the active source tab |
| `Ctrl+0` | Reset the active source tab's zoom |
| `Escape` / `Ctrl+Q` / `Ctrl+W` | Close |

### Thumbnail zoom

Both tabs provide **Zoom +** and **Zoom -** in Tools and **Ctrl+wheel**
over the grid. Keyboard zoom also works with window, browser or thumbnail
focus. The shared `ZoomManager` uses Catalog's 0.4 increments and 0.6-7.0
limits (default 1.0); Silhouettes and Engravings remember zoom separately
through `illustration_browser_zoom_silhouettes` and
`illustration_browser_zoom_engravings`.

Zoom reflows existing cells and rescales their loaded images, preserving
selection, filters, marking/selection state, page number and page capacity.
Capacity still follows window size at the default thumbnail size, not zoom:
larger thumbnails scroll within the same bounded page. Ordinary scrolling
and arrow navigation remain available, and the selected cell is brought
into view. Existing scrollbar footprints are unchanged.

As in Catalog, the existing thumbnail worker loads each page's images up to
the maximum display size once. Zoom does not restart loading, resolve
resources, query indexes, recount generation targets or refresh the Inspector.
Other users of the shared browser retain their existing non-zoom behavior.

### Exact Record Navigation

**Silhouette** on an engraving selects its exact active source. **Derived** on
a silhouette selects an existing linked engraving; it stays disabled while
the indexed relationship is being checked or when none exists. Multiple matches
open a small mode/provenance menu rather than choosing an arbitrary engraving.
Neither action generates assets or rebuilds indexes.

Internally, callers use `IllustrationPane.navigate_to_record(kind, identity)`,
where kind is `silhouettes` or `engravings`. `record_identity(record, kind)`
constructs the current catalog identity: media type, full filename stem, label,
object ID, optional field, and engraving mode. Display titles and labels alone
are not identities. The forward button supplies an `origin` engraving record;
the source reads its authoritative JSON reference, verifies lifecycle access,
then resolves the indexed catalog identity through shared canonical resource
resolution. Unregistered archive references are not followed.

The destination tab activates and the old Inspector clears immediately. Known
filters are presented immediately without emitting dropdown-change signals.
The existing catalog QThread resolves the destination and its sorted page using
`services.illustration_index.resolve_record_destination`; database work stays off
the GUI thread. A read-only snapshot uses the same ordering as ordinary pages:
one record-resolution SELECT, one rank/total SELECT, one destination-page SELECT,
and four facet SELECTs (seven total, plus the index-status metadata SELECT).
No preceding pages or intermediate filter queries are loaded. The separate
published-relationship check uses the existing bounded index query.

On completion, Media/Film/Field/A-Z/Keyword are applied together with signals
blocked, and existing bounded cell population selects the exact record and
updates the Inspector. Selection resets to its unrestricted value so a Marked or
Selected filter cannot hide an explicitly requested destination.
Catalog-worker identity and the browser cascade generation
discard superseded results. Another navigation, a manual filter/page/selection
change, or a tab switch interrupts the request without waiting for its I/O.
Retired workers cannot change the current filters, selection or loading state.
The existing Filter CollapsibleSection SweepBar remains active through resolution
and cell population and stops on completion, failure or interruption; no new
progress UI is used. Resize-driven page-capacity changes re-resolve the current
exact destination rather than resetting it to page one.

## SAM-3 Explorer

The **SAM-3 Explorer →** button at the bottom-right opens an interactive shot inspection panel. Browse movies → scenes → shots, enter a concept word, and click **Run SAM-3** to see segmentation masks overlaid on the best frame for that shot.

## Browse Index

Use **Rebuild Index** in either source tab after catalog changes. The action rebuilds both source indexes for the selected media type. The equivalent CLI command is:

```bash
crossing index illustration --media movie
crossing index illustration --media both  # movie and gameplay
```

Missing or stale indexes are reported in the pagination area; the visualizer does not silently scan canonical catalog directories.

### Item selection cost

Arrow keys and mouse clicks reuse the current page records and thumbnail cells.
Info and marking/selection controls read that loaded record directly; selection
does not query another page, reconstruct thumbnails or recount the marked set.
Double-click activates the item without repeating the preceding selection callback.

The existing bounded background relationship lookup supplies both Derived and
Engrave/Linked availability. Engrave stays disabled while that lookup is pending;
superseded results cannot change the current item's tools. Selecting an engraving
does not check silhouette-generation availability.

A collapsed Annotation section performs no source-annotation I/O. Expanding it
loads the current selection, not the item selected when it was collapsed.
While expanded, selecting a silhouette still authenticates and parses its actual
source annotation once; no new annotation cache or integrity bypass is introduced.
Batch totals refresh on catalogue reloads, silhouette marking edits and generation/
removal completion, not item selection or engraving Selected edits. Existing
explicit generation actions retain their authoritative checks.

Indexes use SQLite with precomputed filter values so opening filter menus remains responsive while large catalogs load. Only the visible source loads at startup; the other source loads when its tab is first selected.

Existing schema-v7 indexes remain consumable without rebuilding when they contain
unused historical classification columns or payload fields. New indexes omit those
classification columns, their SQLite index and historical `search_provenance`
payloads. Required schema, freshness and canonical assignment checks are unchanged;
incompatible older schemas still report stale. No rebuild or persisted-resource
rewrite is triggered by classification-interface retirement.
