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

In **Silhouettes**, select an object and click **Best**, or press **Enter**, to
mark/unmark it. Multiple objects per category may be Best. This commits only
`human_best` through canonical publication: identity, image pixels and assignment
are unchanged. Unmarking does not delete or deactivate the silhouette.
In **Engravings**, the equivalent artistic marker is labelled **Selected**;
it uses the same persisted field and is independent of publication and human review.

**Engrave** generates the current silhouette with local Qwen and explicitly
links a successful derived result. Its state becomes **Linked** once generated;
**Derived** opens the linked engraving(s). **Generate Marked** uses local Qwen for the active
Best silhouettes in the selected movie/gameplay scope, not just the visible
category. Already-generated publications in the default `frame` mode are skipped.
The existing subprocess, progress and cancellation controls are reused. Single
and batch controls show real repair/engrave step counts, stage transitions and
model-loading status from the verbose CLI stream, rather than animated dots
alone. Full stage messages remain available as button tooltips. No percentage
or ETA is invented for model loading.

Qwen retains its existing default configuration: structural repair, engraving,
exterior-background alpha processing and automatic gates. Its repair evidence is
the silhouette plus the exact registered source frame from the original shot
video. The canonical path does not add other same-shot context frames.
Source silhouettes are never rewritten by artistic preparation. New publications
remain `needs_review`; **Selected** does not mean accepted.

Silhouette Best changes maintain only the affected instance in its existing
silhouette family/media index using the same scoped updater as engravings.
A ready index stays ready: Best filtering and indexed markers update without a
rebuild or a silhouette collection scan. Existing stale evidence is not cleared;
a missing/incompatible silhouette index is only invalidated, never automatically
rebuilt. When the marked count is unavailable, **Generate Marked** remains usable:
its CLI reads current canonical Best selections rather than trusting that count.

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
| `Enter` | Toggle Best (silhouette) / Selected (engraving) |
| `Escape` / `Ctrl+Q` / `Ctrl+W` | Close |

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
updates the Inspector. Catalog-worker identity and the browser cascade generation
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

Indexes use SQLite with precomputed filter values so opening filter menus remains responsive while large catalogs load. Only the visible source loads at startup; the other source loads when its tab is first selected.

Existing schema-v7 indexes remain consumable without rebuilding when they contain
unused historical classification columns or payload fields. New indexes omit those
classification columns, their SQLite index and historical `search_provenance`
payloads. Required schema, freshness and canonical assignment checks are unchanged;
incompatible older schemas still report stale. No rebuild or persisted-resource
rewrite is triggered by classification-interface retirement.
