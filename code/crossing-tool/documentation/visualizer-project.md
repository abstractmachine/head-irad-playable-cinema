# Project

![Project Visualizer screenshot](./images/visualizers/visualizer-project.png)

The `Project` visualizer is the main hub for Crossing Tool. It displays core project settings and provides launch buttons for every other visualizer.

Open it with:

```
crossing visualizer project
crossing visualizer          # default — opens Project
```

## Browser Statistics

The browser columns are, in order: **Movies**, **Gameplay**, **Shots**,
**Vocabulary**, **Silhouettes**, and **Engravings**.

Movie and gameplay items use the shared yellow selection highlight on hover.
Movie and gameplay rectangles share the established alternating neutral grey
theme styling. Project does not read cached thumbnail foreground colours or
include them in its media-item statistics payloads. Existing palette artifacts
are left untouched; no regeneration or deletion is needed for this styling.
Click or double-click an item to open it in the Shotlist visualizer with its
own media type selected. A title appears directly in its cell when its
word-wrapped layout fits the available height. Compact cells instead show the
title in a yellow, black-text popup matching the cell width; it appears on the
open side of the column with the canonical `3px` gap.

Shots reads `data/indexes/corpus_stats.json`; its total covers movie and
gameplay annotations, and its distribution uses the annotation `type` field.
`<untyped>` counts canonical shot annotation records whose `type` value is
missing or empty. Synthetic `<untyped>` cells use the same orange warning
color as `INDEX STALE`. Double-click a synthetic `<untyped>` cell to run the
corresponding `crossing index untyped` audit. The generated Markdown report is
saved under `outputs/audits/` and opened with the operating system's default
application. Each item is written as `shot_id (HH:MM:SS.mmm)`. Vocabulary
reads the canonical vocabulary indexes.

Silhouettes and Engravings read the current SQLite indexes under
`data/indexes/illustration/`; the Project visualizer never traverses either
source catalog. One silhouette is one indexed catalog object and contributes
to its single scalar `field`. One engraving is one indexed, generated
mode-specific record, so isolated and frame engravings from the same object are
counted separately. Each engraving has exactly one source silhouette, and its
authoritative category is the captured `silhouette.field` in engraving
provenance. Silhouettes with missing field provenance contribute to the
synthetic `<untyped>` category; engravings remain unavailable if their source
field provenance is missing.

After manually editing shot annotation JSON, rebuild this cache with:

```bash
crossing index stats --force
```

This is the simple Project-browser statistics refresh command. **Index
Statistics** runs it off the GUI thread through the canonical CLI and refreshes
the columns afterward. It does not rebuild vocabulary, thumbnails, Illustration
indexes or semantic palettes. With no `--force`, `crossing index stats` only reads
the cache and reports missing/stale state.

This command only rebuilds Project corpus statistics. If the edited annotation
text must also be reflected in semantic search, update that media type's search
index separately:

```bash
crossing index process --all --media movie
crossing index process --all --media gameplay
```

For vocabulary changes, use `crossing index vocabulary --all --force`.
The Vocabulary DATAVIS orders its fields by indexed term count, largest first.

Engraving linking/removal maintains the corresponding SQLite rows and count at
the canonical write boundary. Replacing a linked mode, reviewing it or toggling
Selected does not add another engraving; unlinked experimental runs do not count.
Project populates its columns on the first show. Subsequent F1 navigation,
mouse activation, focus changes and hide/show cycles preserve the populated
display without starting another worker or reading statistics/indexes.
Explicit Project indexing completions and project-path changes still refresh
the columns through the existing worker, including current indexed engraving
counts. Illustration runs separately and has no resource-change notification
to Project: returning from it alone does not refresh counts. Use an explicit
Project indexing action when needed. To reread existing indexes without rebuilding
them, reselect the current project through Folder's **Browse** button.
No activation polling or watcher is used.

Silhouette changes still use explicit refresh. To repair an already stale
engraving index, select only that family/media rather than rebuilding silhouettes:

```bash
crossing index illustration --media movie --kind engravings
```

Use `--kind silhouettes` for silhouettes and `--media both` when both movie and
gameplay need that family's refresh. Illustration's Rebuild Index button uses
the active tab's family.

Same-schema stale Illustration indexes keep displaying their last indexed field
values while the count row says `INDEX STALE` on an orange background. Missing, malformed, or
older-schema indexes remain unavailable until rebuilt because their prior data
cannot be queried safely. A valid empty index displays a zero count and the
existing empty canvas.

## Sections

### Project

The path to your active project folder. Click **Browse…** to choose a different folder.

### Backup

**Path** selects the project-scoped backup destination; it does not open its
contents. Canceling the folder picker leaves the setting unchanged. The path stays
visible, elides in the middle when necessary, and has a full-path tooltip.

**Mirror** synchronizes the project through the same guarded service as
`crossing backup mirror`. Its states are Mirror, Preparing, Confirm, Mirroring,
and Mirror again on success (Retry on failure). Preparation runs in the background
and displays copy/update/delete counts, affected bytes, free capacity and blockers.
Click the inline **Confirm** to execute that exact reviewed plan; an ordinary
preview never applies automatically or opens a modal confirmation. Deletions still
need a separate explicit default-No authorization. Canceling before execution
leaves the backup unchanged. Adoption remains a separate advanced CLI operation.

**Verify** runs `crossing backup verify --full` asynchronously against the retained,
digest-pinned mirror plan. It does not synchronize, copy, delete or adopt payload.
Full verification can take several hours. Progress reports checked/expected files,
payload percentage when known, completed SQLite checks and the current phase.
Finishing payload checks is not success: population, source and device checks must
also pass. Unknown-duration phases do not display a made-up percentage. Only one
backup operation can run at a time; the window remains responsive.

**Cancel** requests a cooperative safe-checkpoint stop for Mirror or Verify, never
thread termination. A large file, inventory validation, or evidence hash can delay
stopping. Closing while a worker is active requests stopping and keeps ownership
of the worker/window until it finishes; close again afterward. During interrupted
mirroring, installed files and durable journals remain available for recovery.

**Last mirror** is the last successful synchronization, not the last preview or
attempt. **Last full verify** is independent: mirroring never advances it. The
service reads completed, sealed mirror evidence and persists successful full
verification metadata only after every check finishes. An older verification is
marked **previous mirror** after a newer mirror state. A new complete verification
clears that distinction. Dates survive reopening and refresh when Path changes;
missing/invalid evidence shows Unknown / Not verified. No historical success is
inferred from file dates or partial checksum logs.

Keep a verified pre-migration mirror frozen until the physical media-first
migration succeeds. See [Backup](commands.md#backup) for independent full/offline
verification and advanced reviewed-plan recovery options.

### Defaults

Persistent defaults used by the `annotate` command:

| Setting | Description |
|---|---|
| Frames per shot | Number of frames sampled per shot for annotation |
| Min frame interval | Minimum seconds between sampled frames |
| Max frames per shot | Upper cap on frames sampled for any single shot |

### Models

The AI model names used for each pipeline stage:

| Field | Default | Description |
|---|---|---|
| Annotate | `gemma4-e4b` | Vision-language model for shot annotation |
| Segmentation | `sam3.pt` | SAM model for silhouette extraction |
| Embed | `bge-small-en-v1.5` | Embedding model for semantic search |

Click a field to type a model name, or choose a locally downloaded model from the dropdown.

### Import Media

Set the default **Type** (`movie` or `gameplay`) and click **Import** to run the import pipeline for new media files.

### Tools

The six Tools actions use canonical indexing services and show a loading indicator
on the section header while they work:

| Button | Action |
|---|---|
| Index Thumbnails | Runs `crossing index palette create --thumbnail --all --media movie`, then `--media gameplay`. Extracts bounded image-only display colours from existing Catalog thumbnails; reuses current caches. No shotlists, annotations or models are needed. |
| Index Vocabulary | Rebuilds movie and gameplay vocabulary data with `crossing index vocabulary --all --force`, then refreshes the Project browser. |
| Index Illustrations | Rebuilds the Silhouette and Engraving browse indexes with `crossing index illustration --media both`, then refreshes the Project browser. |
| Index Statistics | Runs only `crossing index stats --force`, then refreshes the Project browser. Use this for `STATS STALE`. |
| Index Stale | Updates only existing, explicitly stale caches, without confirmation. The orange button's tooltip lists stale and blocked scopes. It stays disabled when there is no eligible work. |
| Index All | Explicitly runs Thumbnails (movie, gameplay), Vocabulary, Illustrations, then Statistics, and refreshes the Project browser once. This is not a statistics-only refresh. |

The scoped buttons remain paired: Thumbnails/Vocabulary, then
Illustrations/Statistics, then Index Stale/Index All. Only one Tools action
runs at a time. While it runs, the pressed button reads
**indexing** and the section header animates. CLI failures are written to
`outputs/logs/log-YYYY-MM-DD-HH-MM-SS.txt` and opened with the operating
system's default text viewer, without silently falling back to a GUI-side
annotation traversal.

Index Stale checks freshness in the background on Project open, reactivation
and refresh. It updates stale thumbnail palettes for individual media items,
then canonical and derived vocabulary by media type, then silhouettes and
engravings by media type and family. It rechecks dependencies after each
operation. The shared Shots and corpus-statistics snapshot is refreshed last,
only when stale and its index dependencies are ready. Progress totals can grow
if an operation makes a downstream cache stale.

Missing caches, unreadable indexes, and registries requiring recovery are
reported separately, not rebuilt. Use the existing explicit Tools actions
to initialize missing indexes after resolving any access or recovery issues.
Index Stale never generates thumbnails or source illustrations, runs models,
or updates annotations or human selections.

The full statistics summary depends on Illustration revisions as well as
annotation/index state. Project does not apply that aggregate gate to unrelated
columns: Shots checks committed annotation JSON and annotated-media membership;
Vocabulary reads its independently validated index and its own count. Silhouettes
and Engravings retain their independent index consumption. An Illustration rebuild
or engraving replacement therefore does not suppress valid Shots or Vocabulary.

Hover a stale-state count label for the service's explanation. The same statistics
comparison supplies `crossing index stats --verbose` and `--json` diagnostics.
Older snapshots lack historical component values, so aggregate mismatches say so
without guessing. Their Shots checks conservatively use the existing broader
annotation token until an explicit statistics refresh records JSON-only evidence.

### Thumbnail colours and semantic palettes

Catalog displays existing poster/gameplay images without needing palettes.
Neither movie nor gameplay rectangles in Project consume thumbnail palette
colours. Explicit thumbnail indexing remains available; its cache is
`data/palettes/<media_type>/thumbnail/<media_id>.json`, selected through the
metadata's immutable `media_id`. It does not rewrite the metadata or thumbnail.

Ordinary thumbnail indexing uses Pillow image reduction/quantization and the
existing NumPy perceptual ranking/colour-output helpers. It is not cinematic
figure/ground analysis. Cinematic BEST-frame palettes still require actual shot
annotations and semantic segmentation; those requirements are unchanged.
An incomplete gameplay collection with no shotlist can still be browsed and have
its existing thumbnail indexed. Indexing never creates a shotlist.

Explicit `--thumbnail --visualize` retains semantic diagnostics and their
annotation/model requirements, but writes diagnostic artifacts only, never
display-colour caches. An older semantic thumbnail cache is replaced by the
image-only method only when that thumbnail is explicitly indexed, not on reads.

The final V7.1 design decision supersedes the earlier gameplay palette-colour
mapping and proposed cache correction. The colour dependency is removed, not
masked by a fallback or brightness clamp. Layout, typography, proportions,
selection and yellow hover highlighting are unchanged. Palette methodology is
reserved for separate Palette research.

### Visualizers

Buttons to open each of the other visualizers:

| Button | Opens |
|---|---|
| Catalog | [Catalog Visualizer](visualizer-catalog.md) |
| Shotlist | [Shotlist Visualizer](visualizer-shotlist.md) |
| Mosaic | [Mosaic Visualizer](visualizer-mosaic.md) |
| Cloud | [Cloud Visualizer](visualizer-cloud.md) |
| Book | [Book Visualizer](visualizer-book.md) |
| Illustration | [Illustration Visualizer](visualizer-illustration.md) |
| Palette | [Palette Visualizer](visualizer-palette.md) |
| Flipbook | [Flipbook Visualizer](visualizer-flipbook.md) |

Movies and Gameplay headers open Catalog on the corresponding tab. The Shots
header and `F3` use the same Shotlist navigation helper: raise an existing
Shotlist without changing its selected film, or launch it if none is listening.
