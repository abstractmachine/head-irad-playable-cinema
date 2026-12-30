# Crossing — Engineering guide

Reorganized 2026-12-05 from the original August–September 2026 `agents.md` (857 lines), the supplied documentation and reported post-migration results. [AGENTS.md](../AGENTS.md) is the normative working policy; [roadmap](development-roadmap.md) records current tasks. This handbook retains detailed prior art; it is not a fresh source audit. Module names, counts, test coverage, schemas and older CLI examples require targeted confirmation when relevant. Do not run a corpus audit to confirm this guide.

## Post-migration architecture and precedence

Dead Crossing is released and operational under `media-first-v1`. Canonical media types are `movie` and `gameplay`. Resource resolution uses committed registry/context and ordinary project admission; use existing helpers rather than reconstructing paths. The legacy silhouette and engraving `catalog/` roots have been removed. Exact current leaf paths and signatures are not certified here.

Registered identities, location/publication revisions, controlled collection publication, lifecycle state and immutable provider runs supersede old ordinal/path-based assumptions. The supplied `commands.md` describes controlled edits, exact instance IDs, explicit run selection and deferred physical retirement; its fixture-only and production-disabled statements are historical deployment descriptions, not current operational status. Confirm supported operations in source before changing them. Preserve registered safeguards, including effective assignment from registered resolution rather than raw historical JSON alone. Historical questionable imports may be inactive without rewriting frozen provenance. Normal discovery excludes inactive/superseded objects; explicit history access is separate.

Engraving backends (OpenAI and local Qwen) remain independent implementations sharing one publication contract. Mode (`isolated`/`frame`) is distinct from provider provenance. A completed generation run is not automatically a selected publication. Human review remains distinct from generation status; automated quality gates do not substitute for human acceptance. Historical local-run layouts and benchmark details in §11 explain earlier design decisions, not current registered path construction.

Local computation is the ordinary default for Crossing's AI-assisted artistic
production. Remote processing is an explicit operator-selected alternative, never
an automatic fallback. Operation, processing provider, model and visual evidence
are independent concepts. Engraving `generate` and `batch` default to local Qwen;
`--provider openai` selects their existing remote implementations. This convention
does not require a project-wide CLI rewrite.

Local generation's CLI evidence vocabulary is `contextual` (canonical `frame`)
or `silhouette` (canonical `isolated`), mapped only through the existing
`evidence.use_source_frame` setting. Both yield isolated catalogue objects.
Explicit evidence overrides config; omission preserves config, whose default is
contextual. Ordinary local generation, reprocessing and run-link commands
authorize the existing writers internally; they do not require a separate public
approval flag. Destructive safeguards and all canonical integrity/CAS contracts
remain. See [engraving commands](commands.md#local-qwen-operator-commands).

`.scanned` markers are disposable processing optimizations, not lifecycle or allocation state. Registered vocabulary expansion and marker publication were documented as disabled; verify current source if modifying generation. Do not restore old markers or catalog roots. Preserve identity reservations and recovery records, which are different kinds of state.

## Reading map

- Visualizer framework, navigation and shared components: §§3–6; `inspector-grid.md`, `visualizers.md`, `shortcuts.md`.
- Project and Mosaic performance: `visualizer-project.md`, `visualizer-mosaic.md`; Illustration reference: `visualizer-illustration.md` (indexed facets, visible pages, lazy tabs, worker cancellation). Cached statistics and vocabulary are read-only on browsing; no hidden rebuilds. Preserve canonical/derived vocabulary distinction and shot-type-conditioned Illustration facets.
- Data and CLI/MCP: §§7–9, `commands.md`, `project.md`, `mcp.md`. These documents mix historical and current descriptions; `source.md` is known stale.
- Historical reference only: [retirement inventory](archive/migration-retirement-plan.md), [completed R2a record](archive/canonical-admission-normalization.md), [completed R2b record](archive/index-freshness-refresh.md) and [remediation retirement record](archive/historical-remediation-retirement-plan.md). These are archived records, not active engineering instructions. Consult only when explicitly investigating historical implementation decisions; do not revisit, revalidate or execute archived procedures during ordinary development. AGENTS.md, this guide and the roadmap remain authoritative for current development.
- Tests and prior engineering decisions: §§10–15. Old mandatory full-suite rules are superseded by AGENTS.md. Historical audit and backup procedures are not ordinary development prerequisites.

---


## 1. Philosophy

Crossing is a film/gameplay-footage analysis tool with four layers, each a genuinely
separate interface over the *same* underlying capability — none of them should ever
contain business logic the others don't share:

```
CLI (cli.py)  ──┐
Visualizers   ──┼──►  services/  +  generators/  ──►  data/  ──►  <project>/ on disk
MCP server    ──┘         (algorithms,              (canonical
                            rendering)                state I/O)
```

- **CLI is canonical.** `cli.py` is the reference implementation of every capability.
  If a feature doesn't exist as a CLI command, it generally shouldn't be invented
  fresh inside a visualizer or the MCP server.
- **Visualizers are inspectors/editors over CLI functionality**, not a parallel
  implementation. A visualizer button click should call the same `data.*`/`services.*`
  function a CLI command calls — never a reimplementation of that logic in Qt code.
- **MCP exposes a curated, safety-limited subset of the same capabilities** to LLM
  clients (Claude Desktop, etc.) — read-only tools plus a handful of generation tools
  that only ever write to `outputs/`. It must never contain business logic of its own;
  it calls `data.*`/`services.*` exactly like the CLI does.
- **`data/` is canonical state I/O.** It owns the on-disk schema and read/write
  functions for project state (metadata, shotlists, annotations, motifs, palettes,
  books). Everything else treats these functions as the single source of truth.
- **`services/` implements algorithms/workflows** that read canonical data (via lazy,
  function-local imports of `data.*`, almost never top-level imports) and write derived
  caches or trigger heavier pipelines (CLIP/SAM3/TransNetV2/FLUX/OpenAI).
- **`generators/` are pure renderers.** They consume already-computed data (annotations,
  motifs, palettes, search results) and produce PDFs/images. They never write back to
  `data/` — only to `outputs/`. They may call into `data.*`/`services.*` to *read*, but
  are themselves only ever called from `cli.py`, `visualizers/`, or `mcp_server/`.
- **No ORM, almost no dataclasses/schemas.** Nearly all cross-module data is plain
  dicts with implicit, docstring-documented schemas. The only real dataclasses are
  `data/subtitles.py::Cue`, `services/sync_frame_match.py::FrameCatalog`, and
  `generators/mosaic.py::MosaicItem`. Don't expect (or invent) a canonical `Shot`/
  `Frame`/`Silhouette` class — read the relevant module's docstring for the dict shape.
- **Staged, incremental change is the house style.** Every major migration in this
  repo's history (visualizer framework adoption, atomic-write rollout, duplication
  cleanups) was done as a series of small, verified, one-group-at-a-time passes with
  focused verification appropriate to each step — never a single big-bang rewrite.

### Reuse before invention

Before implementing a new interaction mechanism, locate an existing visualizer
where the equivalent interaction already works. Reuse or repair that mechanism
rather than introducing a parallel implementation.

Apply the same principle to shared services, resource retrieval, indexing,
caching, rendering, CLI dispatch and worker management. Follow the working
implementation through its actual callers, registration, focus/event delivery,
resource scope and lifecycle. When equivalent functionality behaves differently
across visualizers or interfaces, first investigate inconsistent integration
with existing components rather than assuming a new component is needed.

Prefer existing implementations, removal of duplicated logic, corrected
integration, consolidation of genuinely equivalent mechanisms and retirement
of obsolete implementations within the agreed scope. Do not introduce new
managers, controllers, adapters, caches, dispatchers or abstractions when the
existing architecture provides the required functionality. Deliberately
different contracts or backends are not accidental duplication.

Catalog keyboard zoom is a successful example: it reused
[`ZoomManager.handle_key_event()`](../visualizers/components/zoom_manager.py)
and [Palette's window-level integration](../visualizers/palette_visualizer.py).
Catalog's window now delegates to the active page's existing zoom manager;
duplicated page-level key handling was removed. No new interaction mechanism
was introduced. Implementation changes were 7 lines added and 11 deleted
(net -4), excluding tests and documentation; the operator verified the result.

### Execution-path simplification

The objective is a simpler execution path, not merely faster retrieval.
Prioritize, in order:

1. Eliminate repeated calls within a logical operation.
2. Eliminate redundant authentication within that operation.
3. Reuse already-loaded and validated data within its valid identity, revision
   and operation scope.
4. Remove redundant parsing and sorting.
5. Consolidate duplicated implementations only where their semantics are
   genuinely equivalent.

Do not introduce caching infrastructure to compensate for redundant execution
paths. Preserve required admission, freshness, locking, publication and integrity
checks; an independently required check is not redundant merely because it has
a similar name. Reuse must not extend validation beyond its valid scope.

The completed migration engine and conversions are retired. Do not recreate
them through additional abstraction. Retained historical remediation dependencies
belong to R3/R4; distinguish them from permanent resource correctness contracts
and do not retire them implicitly during performance work.

Report before/after operation counts per logical operation, mechanisms
consolidated or removed, and implementation lines added and deleted separately
from tests and documentation. State whether counts follow directly from source
or were measured, and distinguish cold startup from later activation where
relevant. A successful correction should make the application more coherent
and, wherever possible, simpler.

### Index consumption and dependency-scoped invalidation

Persisted indexes, revisions and dirty flags eliminate unnecessary computation.
CLI, Visualizers and MCP consume them through shared canonical services; browsing
must not implicitly construct indexes or authenticate unrelated resource families.
Freshness follows actual dependencies, using existing committed revisions,
publication evidence and dirty state rather than another invalidation system or
cache. Expensive computation and integrity validation belong at publication,
explicit construction, actual consumption of the particular resource, or audit.

**Content revision is not count revision.** Rebuilding an index does not
necessarily change its contents. Changing resource contents does not necessarily
change statistical quantities. Ordinary visualizers consume the relevant
persisted indexes and follow actual data dependencies rather than reject valid
data because unrelated aggregate freshness conditions fail. Reuse existing
revision tracking and index mechanisms; do not introduce parallel invalidation
infrastructure.

Consuming a vocabulary index is not consuming all of its source annotation JSON.
R2b replaces ordinary corpus hashing with relevant committed source/dependency
evidence and dirty-state checks, without annotation or embedding authentication.
Actual annotation/embedding retrieval validates those
resources; explicit audits may validate entire collections. The operator accepts
that arbitrary out-of-band source corruption need not be detected by an unrelated
index consumer. Preserve integrity of the index actually consumed.

R2b's explicit freshness-metadata conversion is completed and its APIs are retired.
Do not silently accept stale evidence or introduce permanent old-token compatibility.
Media-first-v1 is the permanent layout for existing and new projects; no
new legacy compatibility mechanisms. Historical migration verification is not a
permanent ordinary browsing requirement.

| Operation | Vocabulary index state |
|---|---|
| Open Mosaic | Unchanged |
| Sort vocabulary alphabetically | Unchanged |
| Filter existing vocabulary | Unchanged |
| Regenerate CLIP embeddings | Unchanged |
| Modify an annotation's vocabulary | Dirty |
| Add a newly annotated film | Dirty |
| Remove an annotated film | Dirty |
| Change vocabulary normalization rules | Dirty |
| Rebuild the vocabulary index | Clean, after successful publication |

Reads never invalidate these indexes. Publication invalidates actual dependencies
and successful construction publishes current freshness evidence atomically.
Normalization changes must update the existing algorithm-version marker.

### Structured concepts versus text and semantic retrieval

`services.search.search_shots(exact_concept=True)` selects complete labels through
the existing field-aware `canonicalize_vocabulary_value()`: whitespace and case
normalize, supported single-word noun aliases apply, and compound phrases remain
whole. `fur hat` does not match separate `fur`/`hat` entries or `large fur hat`.
Annotation list entries are never joined to invent a concept.

Silhouette candidate search, registered extraction preflight and source/publication
classification validation use exact concepts. Engraving selects active registered
silhouettes by complete stored label and immutable identity; its source validation
uses the same exact classification gate.

Mosaic clicks in structured fields request exact concepts. Typed queries and
derived `description`/`text` vocabulary stay lexical. All Fields is a mixed browser:
structured labels match exactly on a vocabulary click, while free-text fields keep
lexical matching. Editing the query or changing its field does not carry an old
structured selection into another query. PDF/video exports consume those selected
results; they do not reinterpret labels.

Ordinary lexical search retains case-insensitive substring/phrase scoring within
each source expression. Derived vocabulary remains tokenized free text. Cloud
generates word frequencies from annotation text, including structured-field words;
it neither selects nor generates silhouette concepts. CLIP/embedding ranking and
frame localization remain semantic operations, not exact-label predicates.

Prepared lexical candidate anchors are not exact-concept evidence: exact searches
reuse loaded sources but skip that lexical prefilter, which could exclude aliases.

### V3.1/R2b vocabulary and cached-summary reads

`services.search.vocabulary_from_index()` loads canonical and derived artifacts
once per requested media scope. Existing loaders receive the same request-local
source hash; freshness helpers reuse the parsed indexes. Pure selection helpers
also back the existing single-field APIs. All Fields aggregates unsorted field
entries and sorts only the final result, retaining count-sort tie ordering,
legacy flat counts and derived provenance/source-field filtering.

Registered vocabulary freshness uses active media identity/filename/layout and
the existing per-artifact `.annotations.json` commitments. It excludes the
collection revision used for publication CAS, embeddings and logs. Adding/removing
annotated media changes source membership; an unrelated collection update does not.
The existing canonical/derived normalization markers remain required. JSON
commitment granularity is conservative: any committed annotation-JSON edit can
stale both vocabulary families, not only the edited field.

Registered corpus-statistics freshness uses committed annotation JSON and
annotation/frame arrays, validity masks and manifests because the full statistics
artifact contains embedding inventory. It also follows movie vocabulary,
catalogue metadata and silhouette browse-index/dirty-revision evidence. These are
metadata and persisted-index checks, not source-payload authentication. Embedding
publication can therefore stale full statistics while leaving vocabulary clean.
Asset-only counters (shotlists, subtitles, palettes and flipbooks) retain their
existing explicit statistics-refresh contract; R2b adds no asset-directory scan
or parallel revision system.

Film text/embedding freshness compares annotation-json publication revisions
with complete text/array/manifest publications in the same journal. Dirty-only
updates select by committed film identity and publish each bundle by revision/hash
CAS. Shotlist keeps the stable shot ID and the explicitly edited field names in
the annotation entry. Illustration reads its persisted index revision under
canonical registry read admission, so an annotation publication awaiting
recovery cannot advertise an old index as ready.

New annotation publications record whether ordered shot IDs or selected BEST
frames changed. A text-only edit leaves the existing frame embedding rows
usable; earlier journal entries without that evidence still use conservative
freshness checks. Neither manual edits nor text-index updates recalculate frame
extractions or segmentation masks.

Canonical vocabulary and derived vocabulary (including description candidates)
are currently corpus snapshots, not incrementally replaceable film
contributions. A possible next step is to bootstrap contributions in one
explicit rebuild, using stable media IDs and the existing normalization and
dependency evidence. Canonical contributions need token counts and reverse
associations. Derived contributions need pre-threshold document frequencies,
aliases and source-field counts so removing a term in one film can change
whether it qualifies corpus-wide. An aggregate should use those contributions
and recheck exact source commitments at atomic publication. This proposal does
not change the persisted formats or existing rebuild commands.

Project gates cached Shots and shot types on committed annotation JSON, including
annotated-media membership, not embedding inventory or Illustration revisions.
Vocabulary reads its own independently validated canonical index, including its
count and field distribution, even when aggregate statistics are stale or absent.
Neither path gathers authenticated annotation paths.
Statistics publication retains named dependency evidence alongside the existing
aggregate fingerprint. The same comparison supplies verbose/JSON CLI diagnostics
and Project's stale-label tooltip. Older snapshots remain readable; without saved
component evidence, aggregate mismatches explicitly report unavailable historical
values. Older Shots snapshots conservatively retain their saved broader annotation
token until the next explicitly requested statistics refresh.
V3.1's parsed-index reuse, ordering, counts and provenance remain unchanged.
No freshness TTL is introduced. R2c removes the unregistered filesystem-token and
TTL branches; canonical consumers use committed dependency evidence.

Annotation publication invalidates Illustration and marks media resources dirty
only when annotation JSON changes. Full collection validation, revision CAS,
atomic installation, ordinary journals and interrupted-publication recovery remain.
Builders recheck dependencies before index publication. Ordinary loaders neither
refresh freshness metadata nor rebuild contents.

Old tokens are stale, not a second accepted token scheme.
The [one-time metadata conversion](archive/index-freshness-refresh.md) is operator-confirmed
completed and its implementation retired. Actual dependency changes require an
explicit existing rebuild command, not historical token reconstruction.

The request entry points use `project_operation` and propagate its resolved
registry into nested reads. No parallel admission or global context cache is
introduced. R2a removes maintenance release receipts, journal acceptance and
installed-index graph evidence from `tool.project_access.canonical_registry()`.
No browsing path rebuilds missing or stale indexes.

Historical V3.1 source-established counts for a ready, explicitly registered All
Fields request, before R2b removed source authentication:

| Operation | Before | After |
|---|---:|---:|
| Canonical loader | F + 3 | 1 |
| Derived loader / derived JSON parses | 3 | 1 |
| Source enumeration / scoped context-token reads | F + 8 | 1 |
| Committed-artifact digests | (F + 8) × (A + N) | A |
| Vocabulary sorting passes | F + 3 | 1 |

F is the number of indexed canonical fields; A is the number of committed
artifacts across the selected collections; N is the number of annotation JSON
files previously authenticated a second time during resolution. Canonical JSON
parsing remains one cold / zero warm via the existing parsed-index cache;
derived JSON parsing is now one per request. Registry manifest parsing and
admission evidence reads are not included in these vocabulary JSON counts.
Explicit-registry requests require no implicit canonical-registry resolution;
implicit request entry now resolves once and propagates that context. The table
describes V3.1, not the current digest path. R2b preserves its single scoped
dependency-token read and removes all annotation/embedding payload digests from
ready vocabulary consumption. R2c retains zero historical release/graph checks.

### Permanent canonical admission

[`canonical_registry()`](../tool/project_access.py) consumes permanent
`canonical-context.json`: version, project/device/inode, canonical registry path,
media-first layout and registry device/inode. It uses existing project admission,
safe paths, registry locks and schema/project metadata checks. Missing/inconsistent
bindings are errors. It does not read release receipts, migration authorization,
graph/rename journals, plan hashes, stage names or index-output counts; the
migration-era registry-hash cache is removed.

Project enrollment, substitution protection, shared/exclusive locking and
execution-local lease reuse remain. The registry is mutable through ordinary
publication: location/collection revisions, allocation and immutable identities,
atomic writes and publication recovery are unchanged. Its installation identity
is bound, not its migration-era contents hash.

Existing enrollment initializes an empty canonical registry using the shared
immutable allocator and resource-storage schema. Initialization owns the existing
exclusive root lock, atomically installs the registry/context and writes open
state last. Selecting a new project through `crossing tool path` uses this same
enrollment path; it does not inspect corpus contents or historical migration
artifacts. Visualizer initialization is unchanged.

First annotation publication uses expected revision `0` and hashes `{}` through
the existing collection journal. Installed bytes are validated before committing
revision `1`; subsequent edits retain revision/hash CAS, atomic writes,
before-images and ordinary interrupted-publication recovery. Reads require a
committed source; an absent optional destination is not permission to consume
uncommitted payloads.

The [R2a conversion](archive/canonical-admission-normalization.md) and
[R2b conversion](archive/index-freshness-refresh.md) are operator-confirmed completed.
Their functions, reserved scope and historical freshness reconstruction are
retired. No replacement conversion layer exists. Current registered producers
and discovery use media-first destinations and exact current publication paths;
old catalog/source-path and local-run layout fallback is removed.

Historical assignment overlays and exclusions affect ordinary active-resource
semantics even though their original writer was migration-specific. Preserve
those commitments during engine deletion. Permanent compound-label correctness
is R3; invalid-resource cleanup and historical-remediation retirement are R4.
Neither the completed R2a conversion nor R2 engine retirement authorizes production cleanup or
reopening the completed migration.

---

## 2. Repository map

| Directory | Responsibility |
|---|---|
| `cli.py` | Canonical CLI — argparse dispatch + orchestration only, ~10k lines, no business logic of its own (see §8). |
| `data/` | Canonical project-state I/O: metadata, shotlists, annotations, motifs, film titles, palettes, books, media IDs, subtitle parsing (see §7). |
| `services/` | Processing pipelines/algorithms operating on `data/` state: search, CLIP/SAM3 pipelines (frame matching, silhouette extraction/curation/scoring), engraving generation (FLUX + OpenAI backends, plus the fully local `engraving_local_*` Qwen-Image-Edit converter), transcode/audio, vocabulary indexing, scene detection, notifications, model management. |
| `generators/` | Pure renderers producing PDFs/images from already-computed data: `cloud.py` (word clouds), `mosaic.py` (contact sheets), `flipbook.py` (per-shot motif/palette book), `composition.py` (single-frame tableau), `palette.py` (color swatch sheet), `_common.py` (shared font-loading helper). |
| `visualizers/` | PyQt5 desktop apps — one `<name>_visualizer.py` per subcommand (book, cloud, flipbook, illustration, catalog, mosaic, palette, project, segmentation, shot, sync). All subclass `WindowVisualizer` (see §3). `launcher.py`/`_window_helpers.py` own cross-window launch/raise/singleton logic. |
| `visualizers/components/` | The shared framework toolkit (Inspector, TabbedPanel, MetadataBlock, ZoomManager, etc. — full inventory in §6). |
| `styles/` | `theme.py` (colors/fonts/spacing tokens + `apply_theme()`, `GripSplitter`, `JumpScrollBar` — see §5), `fonts/` (bundled Hanken Grotesk / Libre Clarendon / Geist / Roboto families), `icons/`. |
| `mcp_server/` | `mcp_server.py` — FastMCP tool definitions exposing a curated subset of `data`/`services`/`generators` to LLM clients (see §9). |
| `tool/` | `prefs.py` (JSON prefs store, user- vs project-scoped, atomic writes), `shortcuts.py` (central keyboard-shortcut constants + `KeyboardManager` + `VisualizerWindow`), `helpers.py` (shared argparse flag builders). |
| `documentation/` | User-facing docs (commands, MCP tool reference, per-visualizer guides, project folder layout). **`source.md` is stale — do not trust it.** |
| `tests/` | ~36 files, mixed `unittest.TestCase` and plain pytest-function style (see §10). |
| `scripts/` | One-time migrations that already ran, plus throwaway debug probes — candidates for archival, not part of the running app. |
| `preferences/styles/` | User-created Cloud word-cloud style presets (JSON), managed by `generators/cloud.py`'s `create_style`/`rename_style`/`delete_style`. |
| `build/`, `crossing.egg-info/` | Packaging artifacts. **Never edit anything under `build/`** — it contains stale, deeply-nested duplicate copies of `visualizers/`/`styles/` from old packaging runs; grepping it produces false hits. Always scope searches to the real top-level directories. |

---

## 3. Canonical architecture (visualizer framework)

Current media-browser naming is **Catalog**: `visualizers/catalog_visualizer.py`
contains `CatalogVisualizer` and `_CatalogBrowserPage`. CLI commands are
`crossing catalog` and `crossing visualizer catalog`; the obsolete metadata CLI
commands are rejected. `data.metadata` still owns resource metadata and retrieval.
Persisted `window_metadata`/`metadata_*` preferences and the historical singleton
socket identity remain unchanged.

Catalog close/hide stops its thumbnail managers before shared worker shutdown.
Each page retains delivered-image indices and natural completion state; show
resumes only undelivered records through `ThumbnailManager`. Completed pages do
not restart. Manager delivery and completion both reject superseded senders.
Missing images in a naturally completed pass do not trigger repeated reloads.

Shotlist F3/header navigation uses `open_shotlist`: in-process reuse or a
selector-free IPC `raise`, followed by normal startup only when unowned.
Standalone `--all` startup tries canonical-registry-aware raising before resolving
filenames. Explicit `open_at_shot`/IPC `load` remains separate. Do not convert a
raise into a load with the first/default resource or restore selection after a reload.

Every visualizer in the app (all of book/cloud/flipbook/illustration/catalog/mosaic/
palette/project/segmentation/shot/sync) is a `WindowVisualizer` subclass — this
migration is **complete**, not in progress. The shell hierarchy is:

```
WindowVisualizer (visualizers/window_visualizer.py)
  └─ Inspector (components/inspector.py)
       └─ TabbedPanel / Tab (components/tabbed_panel.py)
            └─ TabPanel (components/tab_panel.py)
                 └─ CollapsibleSection (components/collapsible_section.py)
                      └─ MetadataBlock (components/metadata_block.py)
                           └─ InspectorValue (components/inspector_value.py)
```

- **`WindowVisualizer`** — the shared window shell. Provides a `GripSplitter` of
  `[Browser | optional side panel(s) | Inspector]`, geometry/fullscreen/panel-visibility
  persistence keyed by a `pref_key` string, and Tab/Shift+Tab/Escape/Ctrl+Q/Ctrl+W
  handling. A subclass implements `create_browser()`, `create_inspector()`, optionally
  `create_side_panels() -> list` (or the older singular `create_side_panel()`), and
  optionally `focus_target()`.
- **`Inspector`** — always owns a `TabbedPanel` (even a single-tab inspector uses one,
  for stylesheet consistency). Participates in scrollbar-gutter width reservation.
- **`TabbedPanel`/`Tab`** — only the *active* tab's content is ever parented; hidden
  tabs are fully unparented (not just `.hide()`n) so their content can never inflate
  `sizeHint()`/leak into the visible tab's layout. Note the one caveat documented in
  repo history: a tab's *first-ever* mount reflects whatever size its content happens
  to be at that moment — if a background load finishes for a not-yet-visited tab
  before it's ever shown, its first switch-to can cause a one-time size jump.
- **`TabPanel`** — the actual scrollable content host for one tab; wraps children in a
  `QScrollArea` that does **not** propagate embedded content's `sizeHint()` upward
  (by design — this is what keeps Filter/Sort/Info/Tools sections from ever being able
  to widen the Inspector pane).
- **`CollapsibleSection`** — arrow-header collapsible box, `add_widget()`, persists
  expanded/collapsed state via its own `pref_key`. Attach a `SweepBar` to a section's
  header via `set_subbar()` to show a loading indicator even while collapsed.
- **`MetadataBlock`** — fixed key/value grid for "Info"-style sections; also exposes
  `InspectorTable` for interactive row tables. Value cells are always `InspectorValue`,
  never a raw `QLabel`.
- **`InspectorValue`** — the canonical "a value inside an Inspector" widget: word wrap,
  character-level wrap via zero-width-space interleaving (so even unbroken strings like
  raw filenames wrap instead of forcing width), selectable text. Do **not** add
  domain-specific formatting (clipping/ellipsis) to this class — callers format the
  string themselves before calling `.setText()`.

**Other load-bearing shared pieces** (see full inventory in §6): `KeyboardManager`
(`tool/shortcuts.py`) installs a single app-level Tab/Shift+Tab/Escape/F1–F12 event
filter — do not write a second one. `ZoomManager` is the shared zoom-state holder used
by every visualizer with Ctrl+wheel/Ctrl+Plus/Minus zoom. `SelectionManager`,
`ThumbnailManager`/`ThumbnailLoader`, `AspectGridWidget`, `ThumbnailCell` back the
grid/browser surfaces. `singleton_guard.py` + `ipc_server.py` handle cross-*process*
single-instance enforcement and navigation (most visualizers are cross-process
guarded via `singleton_guard`; Illustration and Shotlist are self-managed via their
own Unix-socket IPC server and are excluded from the generic guard —
`SELF_MANAGED_SUBCOMMANDS` in `singleton_guard.py`).

**One deliberate architectural exception**: `sync_visualizer.py`'s Inspector is a
**floating overlay**, not a splitter pane — the Sync canvas must visually extend
underneath it. This required Sync-local code (`_make_inspector_overlay()`,
`_InspectorGripHandle`, a duck-typed `_InspectorWidthBridge` for the scrollbar gutter)
because `WindowVisualizer` is deliberately kept generic. Don't treat this as a second
canonical pattern — it's a one-off, documented exception for one visualizer's specific
visual requirement.

### Responsive browsing and activation

Opening Project, Mosaic, Cloud, Illustration, Palette or Flipbook is browsing:
never implicitly generate resources, initialize unrelated models, compute BEST
frames or rebuild indexes. Show the responsive shell before potentially expensive
browser population; load only resources required by the current selection and
operation. Locate the working equivalent in Illustration/Book before introducing
loading or interaction code; repair/reuse its workers, thumbnail loading, lazy
tabs, request guards and bounded population rather than adding a parallel framework.

Treat index I/O/JSON/sorting, image decoding/scaling, GUI widget construction/layout
and Qt/compositor rendering as separate costs. A background service does not make
its GUI result slot asynchronous. For Mosaic's size-to-content Inspector table,
yield between bounded construction batches with the table hidden and its layout/
updates disabled, then reveal it once. Keep navigation and the section SweepBar
visible. V7's progressively visible batches repeatedly relaid out the growing
scroll area; V7.2 restores the earlier efficient mechanism. Use existing paginated
or virtualized views for equivalent browsers, not a new loading framework.

Palette and Flipbook reuse `AspectGridWidget.set_item_factory`: descriptor count
preserves the original best-fit geometry, but only exposed widgets are constructed.
Inactive Palette content stays unconstructed. Exposed cells are created in hidden
40-cell batches and revealed together; scrolling recycles offscreen widgets without
reflowing the entire descriptor set. Default fit-all zoom legitimately exposes all
cells. Batching alone is not lazy loading. Reuse shared `ThumbnailManager` for
exposed image decoding; its loader accepts size zero for a native-resolution
selected image (needed by Palette's pipette), not for grid thumbnails.

Raise is not reload. Retained closed windows must resume interrupted work without
discarding completed content or selection (Book and Catalog illustrate this).
Project's first show starts its column worker; later show/activation/focus events
preserve the populated display. Explicit indexing completions and project-path
changes retain their existing refresh paths, not activation-driven index checks.
Mosaic's four Inspector scope/title/type/field controls are an explicit exception
on close: reopen uses movie/All Titles/All Shot Types/None unless navigated with
arguments. An ordinary F4 raise still preserves its live working state.
Hidden Project launcher hubs must not start dashboard data workers. Stop loading
indicators on completion/error/cancellation and pause window-owned animation timers
while hidden. Shared `SweepBar.tick()` ignores invisible bars; its painting is
confined to its two-pixel strip, not a request to repaint the entire window.
External owner timers may still wake while hidden unless explicitly paused.

Project indexing scopes remain explicit: Statistics dispatches only
`index stats --force`; Vocabulary and Illustrations rebuild their own indexes;
Thumbnails computes only image-derived display colours; Index All names the
intentional sequence and runs Statistics last. Reuse the existing subprocess
queue, polling, error reporting and dashboard worker, not a new indexing manager.
Cached statistics can become stale from Illustration revisions without the text
vocabulary index itself becoming dirty.

Metadata/Catalog thumbnails are not annotated cinematic BEST frames. Their display
colours use Pillow/NumPy and existing perceptual colour helpers without shotlists
or models. Semantic shot palettes retain annotation/segmentation requirements.
Explicit semantic thumbnail diagnostics do not publish display caches. Project's
movie and gameplay rectangles both use the established neutral grey rendering.
Their media-item payloads do not include thumbnail foreground RGB, and dashboard
loading does not retrieve thumbnail palettes. Preserve existing palette artifacts;
no palette extraction, regeneration or deletion is required for Project styling.

**When NOT to use this hierarchy**: a genuinely non-inspector splitter pane (e.g. a
video/table side panel with no scrollable-tab structure) is a plain widget added via
`create_side_panels()`, not forced into a `TabPanel`. An editable table
(`QTableWidgetItem`-based, needs in-place double-click editing) is correctly left as a
raw `QTableWidget`, not converted to the read-only `MetadataBlock`/`InspectorValue`.

---

## 4. Creating a new visualizer

Canonical recipe (every visualizer in the repo follows this shape now):

1. `class MyVisualizerWindow(WindowVisualizer):` — construct with
   `super().__init__(pref_key="window_my_thing")`. The `pref_key` alone gives you
   geometry, fullscreen, and panel-visibility persistence — do not hand-roll
   `save_window_geometry()`/`restore_window_geometry()` calls yourself, and do not
   invent a new prefs-key naming scheme (`window_<name>` is the convention).
2. Implement `create_browser()` — return the primary content widget/canvas.
3. Implement `create_inspector()` — build one or more `TabPanel()`s, add
   `CollapsibleSection`s via `panel.add_section(title, widget, pref_key=...)` (or
   `add_widget()` if you already have a full `CollapsibleSection`), wrap in
   `Inspector()` via `inspector.add_tab(panel, "Title")`.
4. Reuse `MetadataBlock` for any key/value "Info" section — don't build a `QGroupBox`
   full of manually-placed `QLabel`s.
5. Reuse `theme.action_button_stylesheet()` for every Inspector action button, and
   `combo_popup.style_canonical_combo(combo)` for every `QComboBox` (sets
   `AdjustToMinimumContentsLength` so long item text can't inflate the Inspector's
   width, plus the themed bold popup `QListView`).
6. `KeyboardManager` is installed automatically — you get Tab (toggle inspector),
   Shift+Tab (toggle fullscreen), Escape/Ctrl+Q/Ctrl+W (close), and F1–F12
   (switch visualizer) for free. Do not write your own `keyPressEvent`/`eventFilter`
   branches for these; only add visualizer-specific bindings on top.
7. Register a cross-process singleton guard if the visualizer is normally launched
   both in-process (via `switch_to_visualizer()`/Project hub) and standalone
   (`crossing visualizer <name>`) — call `claim_or_ping_and_bind()` from
   `singleton_guard.py` inside your `run_visualizer()`, unless the visualizer already
   has its own IPC server (then add it to `SELF_MANAGED_SUBCOMMANDS` instead).
8. Use `launcher.run_visualizer_window(subcommand, build_window, ...)` as your
   `run_visualizer()` body — it already handles "reuse existing `QApplication`",
   `apply_theme()`, `.show()`, `sys.exit(app.exec_())`, in one shared helper.
9. Add the visualizer to `visualizers/_window_helpers.py`'s title map and
   `project_visualizer.py`'s `_create_in_process_window()` dispatch table so F-key
   switching and the Project hub's launcher buttons can find it.

**Avoid**: a bespoke `QMainWindow` shell, a hand-rolled `QTabWidget`+`QScrollArea`
inspector, a private copy of combo-popup styling, a private `keyPressEvent`
reimplementing Tab/Shift+Tab/Escape, or a new geometry-persistence pref key scheme.
Every one of these has been built once already and later migrated back onto the
shared framework at real cost — check `visualizers/components/` and `styles/theme.py`
before writing anything that "feels shared."

---

## 5. Shared UI principles

### Preserve established visual design

The visual appearance and interaction design of Crossing are intentional design decisions made by the operator.

Performance optimization, refactoring, bug fixes and architectural simplification must preserve existing visual and interaction behavior unless a design change is explicitly requested.

Do not opportunistically redesign interfaces, change colours, spacing, typography, layouts, rendering conventions or interaction patterns.

Before correcting a visual regression, establish the intended behavior from existing implementations, shared styles, documentation and Git history.

Distinguish rendering defects from incorrect source or derived data.

Reuse established visual components and styles rather than introducing local alternatives.

When the intended design is ambiguous, report the ambiguity instead of making an unsolicited design decision.

- **Tab** — hide/show the Inspector (and any side panels, if the visualizer has them).
- **Shift+Tab** — toggle real OS fullscreen (`showFullScreen()`/`showNormal()`).
- **Escape** — close the window (respect any existing "discard a dirty edit first"
  widget-level special case only if it already existed before your change — the
  app-level `KeyboardManager` intercepts Escape first, so a widget-level Escape
  handler generally cannot run before it).
- **F1–F12** — switch between visualizers (`tool/shortcuts.py`'s
  `FUNCTION_KEY_BINDINGS`).
- **Inspector organization**: `CollapsibleSection`s, most-used-first, each with its own
  `pref_key` for expand/collapse persistence. A section that's loading in the
  background gets a `SweepBar` on its title (`section.set_subbar(bar)`), started/
  stopped around the async operation — in **every** completion path (success AND
  error), not just success.
- **Inspectors hold controls and state, never documentation.** Do not put a
  paragraph of usage instructions in an Inspector section — it breaks the visual
  language every other visualizer shares and eats the pane's limited height.
  Interaction help belongs in a tooltip on the relevant control (and/or its
  section header) via `setToolTip()`, or in `documentation/`. Persistent text is
  justified only when it reports *current state* (a count, a status, an error),
  and such a label should hide itself when it has nothing to say rather than
  leaving a blank row. `QToolTip` is already themed globally — do not build a
  bespoke help popup.
- **Large widget-list population**: a worker can make data retrieval cheap while the
  GUI still freezes constructing thousands of row widgets. Use Mosaic's
  `VocabularyTable` pattern for size-to-content Inspector lists: fetch and prepare
  data in a worker; create rows in bounded `QTimer` batches so the event loop keeps
  running; while batching, hide only the table and disable its updates/layout; then
  re-enable layout and reveal the completed table exactly once. Keep navigation and
  the section-header `SweepBar` visible throughout. This avoids an outer `TabPanel`
  scroll-area relayout/repaint after every batch — the reason collapsing a section
  can otherwise make the same population appear dramatically faster. Do not apply
  this blindly to virtualized item views (`QListView`/`QTableView`), which should use
  their model APIs instead of constructing one QWidget per row.
- **Metadata tables** use `MetadataBlock`, not ad-hoc `QLabel` grids.
- **Colors/spacing/typography are always tokens from `styles/theme.py`**, never
  hardcoded hex/pixel literals: `BG`/`PANEL_BG`/`TAB_BG`/`CELL_BG`/`CANVAS_BG`
  (backgrounds), `TEXT`/`TEXT_DIM`/`ACCENT`/`ACCENT_TEXT` (text/selection),
  `BTN_BG`/`BTN_HOVER`/`BTN_PRESSED`/`BTN_H` (buttons), `SECTION_GAP`/`INSPECTOR_GAP`
  (spacing — these are aliases of each other), `font_ui()`/`font_mono()`/
  `font_subtitle()` (Geist for UI chrome, Geist Mono for data/info fields).
- **`ACCENT` and `ACCENT_TEXT` are a pair.** Anything painted on the highlight
  colour takes its foreground from `ACCENT_TEXT`, never from `TEXT` — white on
  yellow is illegible. They back `QPalette.Highlight`/`HighlightedText` in
  `apply_theme()`, so prefer those roles over inventing a new token. A rule that
  sets `background-color: {ACCENT}` and forgets the paired foreground is a bug.
- **Tooltips are chrome, not a selection.** They use their own pair,
  `TOOLTIP_BG`/`TOOLTIP_TEXT` (canvas grey + muted text, backed by
  `QPalette.ToolTipBase`/`ToolTipText`) — never `ACCENT`. The app-wide
  `QToolTip` rule stops reaching a widget as soon as *any* ancestor sets its own
  stylesheet, and the Inspector chain is full of bare `background: transparent;`
  rules which match `QToolTip` too and render it black. Append
  `theme.tooltip_stylesheet()` to any per-widget stylesheet whose widget or
  descendants show a tooltip; `action_button_stylesheet()` already does.
- **A plain `QWidget` subclass does not paint an ancestor's stylesheet
  background.** Without `setAttribute(Qt.WA_StyledBackground, True)` it falls
  back to the palette's window colour, which on a dark canvas reads as a foreign
  light-grey panel. Set the attribute (and a background) on any bare container
  placed inside a themed browser area.
- **Scrollbars — read the developer-note comments in `theme.py` before touching
  anything scrollbar-related.** `SCROLLBAR_W` is the container's fixed footprint and
  must **never** change between idle/hover/active/pressed states (a real regression
  was shipped and reverted for exactly this reason) — only the *handle*'s color/border
  may change on hover. Idle handle color is `SCROLLBAR_IDLE_COLOR` (aliased to
  `TAB_BG`, so it always matches tab/panel chrome automatically).
- **Combo boxes never wrap** (no Qt API for it) — always call
  `combo_popup.style_canonical_combo(combo)` rather than trying to make a combo itself
  show full wrapped text; if the full value must be visible, show it in a separate
  `QLabel` with `setWordWrap(True)` next to the combo.

---

## 6. Existing reusable components (`visualizers/components/`)

| Component | Purpose | Reuse when… |
|---|---|---|
| `inspector.py` (`Inspector`) | Owns a `TabbedPanel`; scrollbar-gutter participant | Any visualizer's Inspector pane |
| `tabbed_panel.py` (`TabbedPanel`/`Tab`) | Tab strip + single-active-page host | Any tabbed inspector or browser |
| `tab_panel.py` (`TabPanel`) | Scrollable content host for one tab | Content of one Inspector tab |
| `collapsible_section.py` (`CollapsibleSection`) | Arrow-header collapsible box | Any Inspector section |
| `metadata_block.py` (`MetadataBlock`, `InspectorTable`) | Key/value grid / interactive row table | Any "Info"/attribute display |
| `inspector_value.py` (`InspectorValue`) | Canonical wrapping value `QLabel` | Any `MetadataBlock` value cell (automatic) |
| `combo_popup.py` (`attach_combo_popup`, `style_canonical_combo`) | Themed popup `QListView` + width-safe sizing | Every `QComboBox` |
| `zoom_manager.py` (`ZoomManager`) | Clamped zoom-level state + persistence + wheel/key handling | Any Ctrl+wheel/Ctrl+±/0 zoom feature |
| `selection_manager.py` (`SelectionManager`) | Browser selection state/visuals/signals | Any grid/list single-selection browser |
| `thumbnail_manager.py`/`thumbnail_loader.py` | Background thumbnail loading off the GUI thread | Any thumbnail grid |
| `thumbnail_cell.py` (`ThumbnailCell`) | Grid item widget with click/double-click/selection border/drag-drop | Any thumbnail grid item |
| `aspect_grid.py` (`AspectGridWidget`) | Uniform-aspect-ratio grid layout | Any same-size-cell grid |
| `sweep_bar.py` (`SweepBar`) | 2px sweeping accent-color loading indicator | Any section-header loading state |
| `scrollbar_gutter.py` (`ScrollbarGutter`) | Reserves `SCROLLBAR_W` when a tab's scrollbar appears | Automatic via `Inspector`; don't invoke directly unless building a non-standard host |
| `hover_icon_button.py` (`HoverIconButton`) | Icon-swap-on-hover/checked button | Any icon toggle button |
| `flow_widget.py` (`FlowWidget`) | Deterministic flow (wrap) layout | Any browser needing a flowing grid, not a fixed grid |
| `side_panel.py` (`SidePanel`) | Independent, non-Inspector splitter pane | A second fixed-width pane beside Browser/Inspector (e.g. Book's Engravings catalog) |
| `singleton_guard.py` | Cross-process single-instance claim-or-ping | Any standalone-launchable visualizer without its own IPC server |
| `ipc_server.py` (`IpcServer`) | Reusable Unix-socket server base | Cross-process navigation (Illustration, Shotlist; subclass, override `_handle_message`) |
| `illustration_browser.py`/`illustration_source.py`/`illustration_inspector.py` | Generic collection browser/source/inspector abstractions | Used by both Book and Illustration despite the name (misleading name, known debt — see §12). `illustration_inspector.py`'s `IllustrationInspector` class is **dead code**, never instantiated — do not build on it. |

**When to create a new component instead of reusing**: only when the interaction
pattern is genuinely novel (e.g. Sync's node-graph canvas, drag/resize/cable-connect —
nothing else in the app does this) — and even then, check whether an existing
primitive (e.g. `GripSplitter`'s grip-dot paint routine, reused as a *lookalike*
standalone widget for Sync's floating-overlay grip handle) can be copied at the
paint/behavior level without forcing a structurally incompatible base class.

---

## 7. Data architecture and retained historical semantics

Media-first-v1 is the permanent resource layout. Resolve registered resources
through the shared services; do not construct old catalog paths or substitute
filesystem discovery. Historical assignment/provenance details below remain R3/R4
context; consult current controlled APIs before using a historical mutation example.

- **Canonical data** (source of truth, owned by `data/` and shared workflows):
  - `data/metadata.py` → `data/metadata/{movie,gameplay}.json` (title/year/tmdb/etc.)
  - `data/shotlist.py` → `data/shotlists/<type>/<file>.csv` (shot boundaries/timing)
  - `data/annotate.py` → canonical
    `data/annotations/shots/<type>/<film-stem-or-game-id>/<file-stem>.annotations.json`.
    Annotation, BEST and grouped embedding changes use the existing collection
    publication journal and revision/hash CAS, not direct registered payload writes.
  - `data/book.py` + `visualizers/book_visualizer.py`'s 3 sidecars → `outputs/books/<slug>/`
    (`book.json`, `layers.json`, `selections.json`, `mask.json`)
  - `data/film_motif.py` → `data/film_titles/<type>/<file>.json` (per-film semantic title)
- **Derived outputs and indexes**:
  `data/palette.py` (`data/palettes/`, SAM3 via the canonical
  `    `segment_palette(image_pil)` adapter), `services/silhouette*.py` (registered
  silhouettes and processing bookkeeping), `services/illustration_index.py` (browse index),
  `services/vocabulary_index.py`, `services/frame_embeddings.py`
  (`.npy` + manifest), `services/engraving_*` (immutable registered runs and
  mode-specific published pairs). Preserve curated selections, provenance and
  recovery evidence; reconstructible indexes are rebuilt only by explicit request.
- **Silhouette lifecycle metadata** lives additively in each canonical catalog object
  JSON, independent from retained historical `search_provenance` evidence.
  Historical Valid / Questionable / Unverifiable classification is no longer a
  browsing/filtering/presentation feature; `assignment` answers
  whether that particular extracted object is the current representation. Missing
  `assignment` is backward-compatible `active`; explicit states are `active`,
  `inactive`, and `superseded`. `human_best` remains an independent artistic
  selection marker. Historical audit/import, recheck/replacement and archive
  executors are retired; recorded assignments, provenance and journals are not
  rewritten. Ordinary generation and publication use permanent exact-concept
  validation; ordinary removal uses the shared generated-resource lifecycle.
- **Classification retirement does not require index rebuilding.** Required
  Illustration schema remains v7. Reads ignore old classification columns; new
  indexes omit them and omit historical `search_provenance` payloads. Ordinary
  source/generation provenance is retained. Existing assignment overlays,
  exclusion guards and canonical read integrity remain independent and enforced.
- **Shot type is derived index metadata, not catalog lifecycle state.**
  `data.annotate.canonical_shot_type()` is the only canonical conversion of
  `shot.annotation.type`: missing/blank/null values become `<untyped>`, while
  literal `"untyped"` remains distinct. `crossing index illustration` builds one
  `(media_id, shot_id) -> shot_type` lookup per media type and writes the result
  only to the v7 Illustration SQLite indexes for silhouettes and engravings; it
  never bulk-writes historical catalog JSON. `shot_type` and `field` are
  independent indexed query dimensions. Mosaic uses this index for Shot Type,
  type-conditioned Field, and type-conditioned silhouette-label vocabulary facets;
  refresh it through the normal Illustration index rebuild after annotation types
  change. Do not reintroduce a raw-annotation type scan in Mosaic runtime code.
- **`.scanned` is not lifecycle state.**
  The former `data/silhouettes/catalog/<media>/.scanned/<field>/<label>` was only a completed
  corpus `(field, label)` processing optimization. It is neither per-shot nor
  per-object, and must never be used for curator rejection or assignment state.
- **Writes must be atomic.** `data/annotate.py::atomic_write_text(path, text)` is the
  shared, public helper (temp file in the same directory + `os.replace()`, cleanup on
  failure) — reuse it (lazy-import `from data.annotate import atomic_write_text`) for
  any new canonical JSON/text write. It already covers: `tool/prefs.py`, all
  annotation writers, the silhouette object catalog + manifest, shotlist CSV, book +
  its 3 sidecars, metadata JSON, motif/film-title writers, `data/index.py`'s
  fields.yaml, vocabulary index, and the frame-embeddings manifest. The old implementation used direct binary writes. Registered publication now governs committed binary and text artifacts; do not bypass its staging or transaction contracts. `atomic_write_text()` is a text helper, not a replacement for publication.
  Regenerable exports (CSV/Markdown reports) and debug logs are also correctly left
  non-atomic.
- **Relationship**: `services/` and `generators/` read canonical `data/` state (via
  lazy, function-local `from data.X import Y` — this is the dominant import style, not
  a stylistic accident: it avoids circular imports and defers heavy/optional model
  loading) and write to caches or `outputs/`. `generators/` almost never import from
  `data/`/`services/` at all besides the reads they need to render — the one confirmed
  exception is `services/frame_retrieval.py` importing `generators.mosaic` for frame
  extraction, a justified, narrow reuse.

---

## 8. CLI philosophy

`cli.py` (~10k lines) is the canonical implementation and **pure orchestration** —
argparse dispatch (`cmd_<group>(args)` functions, each further dispatching to
`_subcmd_*`-style helpers for its own sub-subcommands) that resolves arguments/prefs,
calls exactly one `data.*`/`services.*`/`generators.*` function to do the real work,
and prints/exits. Business logic belongs in `data/`/`services/`/`generators/`, never
in `cli.py` itself. Imports of those modules are almost always **local to the handler
function**, not top-level — follow this convention for new commands.

Representative top-level command groups (not exhaustive — grep `add_parser(` if you
need the full current list): `import`, `media`, `catalog`, `remove`, `shotlist`,
`shot`, `annotate`, `search`, `index`, `generate`, `engraving`, `subtitle`, `api_key`,
`backup`, `book`, `sync`, `notify`, `visualizer`, `tool`.

Visualizers and the MCP server must call the *same* `data.*`/`services.*` functions a
CLI command would — never re-derive the same result a different way. When a
CLI-vs-MCP resolution helper looks similar but has a different failure convention
(CLI: print + `sys.exit(1)`; MCP: return a JSON error string), extract **one helper per
file matching that file's own idiom** — do not force a single cross-file shared
signature (this was tried and explicitly rejected; see `cli.py`'s
`_resolve_single_normalize_match_or_exit` vs. `mcp_server.py`'s `_resolve_single_film`).

### Invocation-validation contract

Use `_HelpfulParser.add_subparsers(required=True)` for every group that requires
a subcommand, at any depth. The shared parser reports
`✗ crossing <complete command path>: specify a subcommand.`, followed by that
parser's complete argparse help, on stderr with exit status 2. An invalid
subcommand reports `✗ crossing <complete command path>: unknown subcommand '<value>'.`
with the same parent parser help and exit status. `_HelpfulParser._check_value`
distinguishes registered subparser choices from ordinary argument choices; do not
infer the error type by matching argparse destination names or error-message text.
Do not add local subcommand checks or duplicate command paths/help in handlers.
All invocation errors use `_HelpfulParser.error(message)`: a concise
`✗ crossing <complete command path>: <problem>.` message, followed by the
selected parser's complete argparse help on stderr, with exit status 2.
Required arguments, invalid values, incompatible arguments and unknown options
remain semantically distinct from missing/unknown subcommands.

Express unconditional requirements, choices, types and mutually exclusive
arguments in argparse. Register conditional argument-only checks with
`parser.add_validation(validator)` (return a message or `None`), or use
`parser.require_any(..., message=...)` for alternative selectors. Checks run
against the complete namespace after search scope-word repair and before
project admission. The actual selected parser is available as `args._parser`;
application-level invocation validation can call `args._parser.error(message)`
without duplicating paths or help. Register constraints on the parser that owns
the invocation; optional parent default actions and their children may have
different requirements.

Operational failures (missing resources, corrupt stored data, permissions,
dependencies, processing errors) retain their existing messages and exit status
without automatic help. Never catch arbitrary execution exceptions and turn
them into invocation errors. Resource-dependent checks remain in their existing
canonical resolution/admission workflows.

Declare `required=False` only for intentional default actions. Groups supporting
a flag-only visualizer shortcut use `required=True, optional_with="visualizer"`.
Root `crossing` prints help; `crossing visualizer` opens Project. Explicit `-h`
and `--help` exit successfully.

CLI entry-point syntax validation uses `build_parser(read_preferences=False)`
before project admission. Invocation errors and help never access project
resources or dispatch commands. Conditional validators must therefore be pure
argument checks, not resource lookups. Valid invocations are parsed again with current
preference defaults under the existing admission lease before dispatch; explicit
arguments and operational validation retain their existing semantics.

### Permanent canonical-operation rule

**One canonical implementation; many interfaces.** Before adding an MCP tool, classify
it explicitly:

1. **Canonical Crossing operation** — changes project state, defines data/catalog/
  lifecycle semantics, resolves sources, searches/indexes, extracts, computes reusable
  statistics, or performs reusable analysis. Implement it first in `data.*`/`services.*`;
  expose it through the CLI when local scripts, batch workflows, or human operators can
  use it; make MCP a thin wrapper over that service.
2. **MCP-specific presentation/access operation** — protocol content blocks, structured
  MCP errors, response serialization, cursor presentation, compact agent-oriented
  shaping, or multimodal composition of already-canonical results. It may stay MCP-only,
  but it must not redefine the domain inputs, candidate population, resolution rules, or
  analysis semantics it packages.

Do not require every MCP convenience composition to shell out to `crossing ...`; a
shared Python service called directly by CLI and MCP is preferable. Conversely, do not
put a reusable domain operation exclusively in `mcp_server/` merely because an agent is
its first caller. **MCP augments the CLI/service ecosystem; it does not supersede it.**

---

## 9. MCP philosophy

`mcp_server/mcp_server.py` (FastMCP-based, `from mcp.server.fastmcp import FastMCP`) is
**another interface over the same project data — not a place to independently implement
canonical domain behavior.** Every tool calls straight into
`data.*`/`services.*`/`generators.*`, using the
same shared `_ctx()` (resolve/validate project path), `_ok(**payload)`/`_err(message,
detail)` response-JSON helpers, and a film-resolution helper
(`_resolve_single_film(project_path, film, media_type) -> tuple[dict, str] | str`)
mirroring `_ctx()`'s own "tuple on success, JSON error string on failure" convention.

**Access policy** (by convention + a shared `_output_dir()` helper, not sandboxed):
tools read freely from `data/`, `media/`, `preferences/`; generation tools write
**only** under `outputs/<subdir>/` (flipbooks, mosaics, clouds, compositions, catalogs).
The generic derived-workspace conventions are `outputs/agent/` for scratch or working
artifacts and `outputs/review/` for reviewable or provisional artifacts; test and audit
artifacts belong under `outputs/tests/` (never `outputs/test/`); do not add a
default path, fallback, or example that resurrects the singular `output/test`
form; these names do
not imply a queue or promotion workflow. No tool ever writes to
`data/annotations/`, `data/shotlists/`, `data/metadata/`, or `preferences/` — anything
destructive or expensive (annotation, motif generation, palette building, shotlist
editing, metadata editing, subtitle download, model management, vocabulary rebuild,
silhouette extraction, embedding index) is **intentionally CLI-only** and must stay
that way unless the user explicitly asks to add it. Historical silhouette
provenance import and classification interfaces are retired; MCP has no equivalent
classification filter. Ordinary resource provenance is not historical classification.

MCP-specific code is appropriate for FastMCP registration, content-block construction,
image encoding, JSON/error serialization, cursor tokens, and compact agent-facing
aggregation. It is not appropriate for a second catalog traversal, active/inactive
lifecycle interpretation, media/shot resolution, decoding/extraction, index semantics,
ranking, clustering, provenance mutation, or archive-statistics definition. If an MCP
tool would need any of those, find or create the canonical service first.

**Silhouette example:** normal MCP silhouette listing, candidate paging, summary,
ranking, clustering, best-candidate selection, and booklet candidate discovery use
`services.silhouette_discovery`, backed by the ready Illustration index with
`assignment_state=active`. Physical catalog JSON/PNG assets with inactive or superseded
assignment remain historical evidence, never normal MCP candidates. The MCP-only
`get_silhouette_reference_packet` may package image content blocks, but it first asks
the same active-index service to authorize the exact candidate.

Tools are organized in tiers (see `documentation/mcp.md` for the maintained reference,
though it currently under-documents ~16 of the ~30 real tools — Tier 3 analysis tools
like `compare_motifs`/`search_cooccurrence`/`get_shot_context` and Tier 4 meta tools are
real and callable but missing from the written docs; if you add a new tool, document it
there too instead of letting the gap grow further).

---

## 10. Testing philosophy

Use the current AGENTS.md verification policy. The full-suite command below is a reference for explicitly warranted broad testing, not the default. Fixture structure and test inventory may have changed.

- **Run command**: `QT_QPA_PLATFORM=offscreen uv run pytest tests/ -q` (or `python3
  -m py_compile <file>` for a fast syntax check first). `QT_QPA_PLATFORM=offscreen` is
  **not** auto-configured anywhere (no `conftest.py`, no `pytest.ini`/
  `pyproject.toml` setting) — you must export/prefix it manually for any test that
  touches Qt.
- **No `conftest.py` exists.** Fixtures are inline per-file: either plain
  pytest-style `@pytest.fixture` functions (common in visualizer tests — `app`,
  `fake_prefs`, `fake_movie`) or plain leading-underscore helper functions
  (`_make_mask_dict()`, `_make_catalog_entry()`, `_stub_model()`) that build fixture
  data directly, especially in `unittest.TestCase`-style files.
- **Both `unittest.TestCase` classes and plain pytest functions are established,
  accepted conventions** — pick whichever matches the file you're extending, don't
  force a rewrite to "unify" style.
- **Small, focused tests** — one `test_<feature_or_module>.py` file per feature area
  (not strictly 1:1 with source files), one `TestXxx` class per function/behavior
  under test when using `unittest.TestCase`.
- **CRITICAL**: any offscreen test that constructs a *real* visualizer window must
  monkeypatch **both** `tool.prefs.get` **and** `tool.prefs.set` (not just `get`) to an
  in-memory store before construction. A real incident: a throwaway probe script that
  only patched `.get` still called a real `.set()` deep in a `CollapsibleSection`
  toggle and silently corrupted a real project's `preferences/preferences.json` on
  disk. Always sandbox both.
- **Integration-style construction of real Qt windows is normal and encouraged** for
  verifying the shared framework (splitter panes, tab switching, keyboard shortcuts) —
  it is not mocked away. What *is* always monkeypatched: heavy ML pipeline pieces
  (CLIP/SAM3/FLUX/OpenAI/TransNetV2), and always at the **imported name inside the
  module under test** (e.g. `services.frame_embeddings.load_frame_embedding_model`),
  not the underlying model class — most of this repo's modules already do lazy,
  function-local imports specifically to make this monkeypatch point reachable.
- **A pre-existing, known-flaky segfault** can occur roughly 1-in-4 full-suite runs at
  interpreter shutdown inside a background `IpcServer`/`QThread` accept-loop teardown
  race. It is unrelated to most feature work — if a run fails with a bare segfault and
  no test-level traceback, record the failure; use a bounded retry only if relevant and justified. Do not assume a native abort is harmless.
- After changes, run available diagnostics, syntax checks and focused tests appropriate to the affected behavior. Broaden coverage for shared contracts or explicit qualification; full-suite pass-count reconciliation is not a routine requirement.

---

## 11. Architectural decisions recorded in August–September 2026

- **Visualizer framework migration — complete.** Every visualizer (book, cloud,
  flipbook, illustration, metadata, mosaic, palette, project, segmentation, shot,
  sync) is now a `WindowVisualizer` subclass using `Inspector`/`TabbedPanel`/
  `TabPanel`/`CollapsibleSection`. Shotlist (`shot_visualizer.py`, ~3500 lines) was the
  last plain-`QMainWindow` holdout and required generalizing `WindowVisualizer` itself
  with a `create_side_panels() -> list` hook (plural; the old singular
  `create_side_panel()` is a backward-compatible wrapper) to support its two
  independent fixed-width side panes (Scene + Shot tables) alongside Browser+Inspector.
- **`KeyboardManager` centralization** — every visualizer-specific Tab/Shift+Tab/
  Escape event-filter reimplementation has been deleted in favor of one app-level
  filter (`tool/shortcuts.py`).
- **Atomic-write rollout — staged, tiered, complete for all canonical text/JSON
  writes** identified so far (prefs → annotations → silhouette catalog → shotlist/book
  → metadata → motif/film-title/vocabulary-fields → cache-tier vocabulary
  index/frame-embeddings manifest). All reuse the single `data.annotate
  .atomic_write_text()` helper. Binary writes and regenerable exports were
  deliberately left as direct writes (see §7).
- **Shared font-loading helper** (`generators/_common.py`) — `cloud.py`/`flipbook.py`/
  `mosaic.py` each used to redefine an identical font-fallback search chain and
  near-identical `_load_font()`; now all three delegate to
  `load_font_with_fallback(size, preferred_paths=...)`.
- **Engraving prompt-variable parity** — the FLUX backend
  (`services/engraving_generate.py`) was missing the `$motif` canonical placeholder
  that the OpenAI backend (`services/engraving_generate_openai.py`) already supported;
  fixed to match the documented canonical set in `services/engraving_prompt.py`
  (`label`, `field`, `movie`, `shot_id`, `description`, `motif`). Note: FLUX's
  `generate_engraving()` is **not** part of the production batch pipeline
  (`batch_generate_engravings` hardcodes the OpenAI backend) — FLUX is reachable only
  via the manual `crossing engraving smoke-test` CLI command.
- **Cross-process singleton guard** (`singleton_guard.py`) — added after a real
  duplicate-window bug report; `raise_existing_window()` only ever prevented
  duplicates *within one process*, but every visualizer can also be launched as an
  independent OS process. Illustration and Shotlist already had their own bespoke IPC
  and are excluded from the generic guard (`SELF_MANAGED_SUBCOMMANDS`).
- **Composition visualizer removed entirely** (had a pre-existing, never-fixed
  `IndentationError` — could never actually run). The headless `crossing generate
  composition` CLI command and the MCP `generate_composition` tool were **kept** —
  they call `generators/composition.py` directly and are independent of the deleted
  GUI. When asked to "remove visualizer X," always check whether a same-named headless
  CLI/MCP path shares the same generator module before deleting anything underneath it.
- **Sync visualizer's Inspector-as-floating-overlay** — a deliberate, one-off exception
  to the splitter-pane Inspector pattern (see §3); the generic `WindowVisualizer` was
  kept unchanged, all the special-casing lives in `sync_visualizer.py`.
- **Local offline engraving converter** (`services/engraving_local_*.py`, 2026-09) —
  a from-scratch replacement for the paid OpenAI engraving path, built on
  **Qwen-Image-Edit-2511** (20B, Apache 2.0) rather than FLUX. Chosen over FLUX.2
  dev/klein-9B because those carry a non-commercial licence *and* oblige the deployer
  to run content filters or manual review; Qwen also takes 1–3 reference images
  natively, which maps directly onto the evidence hierarchy (silhouette → exact frame
  → same-shot context view). Exposed as `crossing engraving local-download` /
  `generate` / `batch`; generation defaults to local, with existing OpenAI
  operations selected explicitly through `--provider openai`. Hard-won operational
  facts, do not rediscover them:
    * Weights live at `<project>/models/Qwen-Image-Edit-2511/` — pipeline components
      plus a single `qwen-image-edit-2511-Q8_0.gguf` (36 GB total, vs 58 GB for bf16).
    * `pipe.to("cuda")` **OOMs on a 32 GB card**: Q8 transformer (21.8 GB) plus the
      bf16 Qwen2.5-VL text encoder (~15 GB) does not fit resident.
      `enable_model_cpu_offload()` is mandatory; measured peak is then 21.8 GB.
    * `model.edit()` must always pass explicit `height`/`width`. With multiple
      reference images the pipeline otherwise takes its output shape from a
      reference, and a 1920x816 source frame silently produced a wide result.
    * The model **will not reconstruct** unless the prompt asserts the input is
      incomplete, says "Redraw it as one complete `$label`", *and* names the parts
      that must be visible (`$parts`, conditioned on the catalog `field`). Telling it
      to "complete" the cut-out while "preserving the pose exactly" returns the input
      unchanged — 2511's "mitigate image drift" training works against repair.
    * Both stages' negative prompts must keep `perch, stand, base, mount, pedestal,
      support, ground plane, cast shadow`. Without them the model reproduces the
      documented `012-bird` failure and invents a log perch. There is a test asserting
      this; do not trim those terms.
- **Engraving lifecycle tooling** (`services/engraving_lifecycle.py`,
  `services/engraving_local_publish.py`, 2026-09) — `crossing engraving
  list/inspect/review/remove/doctor`. Facts worth not rediscovering:
    * The indexed `title` column is a **display title with the `{tmdb-…}` suffix
      stripped**, so it never equals the catalog directory name. Match index rows by
      `record_path` (the project-relative `engraving.json` path) instead. A test pins
      this.
    * Illustration indexes consume registered publications. `generation_service`
      and `review_state` remain scalar fields for indexed queries; no catalog
      directory scan or legacy sidecar fallback is used.
    * Books are **self-contained**: they copy every image into
      `outputs/books/<slug>/illustrations/` and store a *relative* path in
      `layers.json["source"]`. Both real books have zero absolute references, so
      retiring source engravings cannot dangle them. The Book visualizer *can* write
      an absolute `output_png`, which `plan_removal` treats as a blocking dependency.
    * `engraving_lifecycle.plan_resource_removal()` plans exact identity/kind/mode
      selections. Existing `plan_removal()` adapts engraving selections to this
      shared path; `apply_removal()` rechecks dependencies and revisions under
      registry ownership. Silhouette removal requires explicit inclusion of its
      dependent engraving publications. Direct Book references block deletion;
      only Book layer manifests are read, not unrelated images.
    * Removal uses `publication_operations` with kind `resource-removal` and existing
      prepared/installing/committed/finished states. At the approved write boundary,
      the existing location-deletion trigger gains exact journal/revision/hash
      authorization; unrelated raw deletion stays forbidden. No new table, journal
      architecture, archive or historical classification is involved.
    * Selected JSON/image files and current location rows are removed; identities,
      allocation and run reservations remain. Silhouette identities retire.
      Removal is terminal for selected publication pairs, enforced at publication
      and next-run reservation. Existing publication recovery resumes interrupted
      deletion forward; only a prepared removal can cancel. Readers fail closed
      during installation and pending invalidation. Batches commit per identity.
    * Invalidate only touched Illustration source/media scopes. Existing silhouette
      revision evidence stales dependent corpus statistics; annotation vocabulary
      stays unchanged. Rebuilding remains explicit through existing index commands.
    * Provider attempts are retained under `runs/<provider>/run-NNN/` with
      mode-specific publication. Completed local-provenance conversion and the
      unregistered `prepare` provider are retired. Generation defaults to local;
      only explicit `--provider openai` starts the existing remote operation.
    * `doctor` audits stored source paths for **every** status, not just
      `generated`. A `pending` record's missing output is expected and never
      reported, but its unresolvable inputs are — that is how engravings carrying
      another machine's absolute paths surface. Report facts, never guess a
      replacement path, and never hardcode a developer home directory.

---

## 12. Historical technical debt inventory (verify before acting)

**Debt reported in the original guide (current status not independently verified):**
- `cli.py` (~10k lines) and `mcp_server/mcp_server.py` (~2.5k lines) have **zero test
  coverage of their own orchestration layer** — the `data.*`/`services.*` functions
  they call are tested, but the `cmd_*`/tool-decorated functions themselves mostly
  aren't. Biggest test-coverage gap in the repo.
- Bare `except Exception: pass`/`continue` silent-failure pattern is widespread
  (~90+ sites across `data/`+`services/`) — the single most common recurring smell in
  every past audit.
- `documentation/source.md` is stale (references a flat pre-reorganization
  `services/`/`data/` layout and root-level files that no longer exist) — don't trust
  it; this guide + direct inspection are more current.
- `documentation/mcp.md` under-documents roughly half the real MCP tools (Tier 3
  analysis tools and Tier 4 meta tools exist and work but aren't written up).
- A handful of hardcoded hex colors remain in `shot_visualizer.py` (best-frame
  highlight colors) that should be `theme.py` tokens but aren't yet — not urgent, but a
  legitimate small cleanup target if you're already touching that area.
- `visualizers/components/illustration_browser.py`/`illustration_source.py`/
  `illustration_inspector.py` are misleadingly named (generic collection-browser/
  inspector abstractions shared by Book and Illustration, not Illustration-only) —
  `IllustrationInspector` itself is confirmed dead code (zero instantiation sites).
- `scripts/*.py` (one-time migrations that already ran + throwaway debug probes) are
  candidates for archival — not part of the running app, kept for historical reference.
- A pre-existing, intermittent (~1-in-4-runs) interpreter-shutdown segfault in
  background `IpcServer`/`QThread` teardown — not root-caused/fixed, unrelated to most
  feature work (see §10).

**Intentional decisions — do not "fix" these into agreement:**
- `services/silhouette.py` vs `services/silhouette_catalog.py`'s mask-quality area
  fraction thresholds (`_MIN_MASK_AREA_FRACTION`/`_MAX_MASK_AREA_FRACTION`) are
  deliberately different (the catalog pipeline is tuned looser/tighter on purpose,
  documented in-code) — `_BORDER_CHECK_PX`/`_MAX_ASPECT_RATIO` *were* accidental
  duplicates and were deduplicated (catalog now imports them from `silhouette.py`).
- Sync's floating-overlay Inspector is a one-off, not a pattern to generalize into
  `WindowVisualizer`.
- FLUX engraving backend intentionally not wired into the production batch pipeline.
- The read-only silhouette number-ambiguity audit is a separate forensic pass from
  the historical semantic provenance migration. The current CLI-backed morphology
  audit lives in `services/silhouette_number_morphology_audit.py` and runs via
  `crossing index silhouette morphology-audit`; it consumes the completed
  `outputs/tests/silhouette-number-audit/` report and writes only to
  `outputs/tests/silhouette-number-morphology-audit/` without mutating
  `search_provenance` or reindexing the archive. The older
  `services/silhouette_number_audit.py` / `scripts/archive/audit_silhouette_number.py`
  path is historical.
- The follow-on read-only direction audit lives in
  `services/silhouette_number_direction_audit.py` and runs via
  `crossing index silhouette number-direction-audit`; it consumes the completed
  morphology audit, writes only to `outputs/tests/silhouette-number-direction-audit/`,
  and uses exact normalized label matching for same-shot/same-frame sibling checks
  so inflected variants do not overmatch.
**Future opportunities (no action needed unless asked):**
- Renaming `illustration_browser.py`/`illustration_inspector.py` to something
  media-agnostic (e.g. `collection_browser.py`).
- Writing up the missing Tier 3/4 MCP tool docs.
- Adding CLI/MCP orchestration-layer tests.

---

## 13. Future coding guidelines

- Grep `visualizers/components/` **and** `styles/theme.py` **and**
  `combo_popup.py`-style likely-named files before writing any new "shared-looking"
  helper — a canonical implementation may already exist outside `theme.py` (combo
  popup styling was accidentally reinvented three times before this was learned).
- Never resize a canonical fixed-size UI token (e.g. `SCROLLBAR_W`) for a new visual
  state — express new states via color/border changes to what's drawn *inside* the
  existing footprint.
- No new window shells (always a `WindowVisualizer` subclass) and no new
  geometry-persistence mechanisms (always `pref_key`).
- No hardcoded hex colors — use `styles/theme.py` tokens.
- Reuse `data.annotate.atomic_write_text()` for any new canonical JSON/text write;
  only skip it for binary or genuinely regenerable/cache artifacts, and say why.
- Keep changes incremental and staged — this repo's established working style is a
  series of small, verified passes (one file-group at a time), not a single rewrite.
- Before changing any constant/behavior, search relevant tracked source and tests (not just the file
  you're editing) for other assumed-fixed usages — several past regressions came from
  changing a "local-looking" constant that 2-3 other files already depended on staying
  fixed.
- When you find duplication, classify it explicitly: **accidental** (same value, same
  intent, drifted apart by copy-paste — extract/reuse a canonical source) vs.
  **intentional** (documented, deliberately different — leave alone, and say why in
  your own summary/comment). Never silently merge intentionally-different values.
- Prefer many small, verified edits over one large edit — verify coherent increments
  (available diagnostics, syntax checks, focused tests) rather than batching several risky changes
  before checking anything.
- For every proposed MCP tool, state whether it is a canonical Crossing operation or an
  MCP-specific presentation/access operation. For canonical work, identify the owning
  `data.*`/`services.*` function and whether a local CLI surface is useful before
  writing the wrapper. Tests must prove the MCP result changes with that service rather
  than surviving as a parallel implementation.

---

## 14. Anti-patterns (mistakes already made and fixed once — don't repeat them)

- **Duplicating prompt-variable expansion** across the two engraving backends instead
  of matching the documented canonical variable set in `services/engraving_prompt.py`.
- **Duplicating font-loading fallback chains** across `generators/*.py` instead of a
  shared `generators/_common.py` helper.
- **Duplicating quality-filter thresholds** across the two silhouette pipelines when
  they should be one source of truth (vs. correctly leaving genuinely different
  thresholds alone, with a comment explaining why) — know the difference.
- **Creating a second keyboard event filter/handler** instead of reusing the single
  app-level `KeyboardManager`.
- **Adding another bespoke `QMainWindow` shell** instead of subclassing
  `WindowVisualizer` — every visualizer that once did this was later migrated back at
  real cost.
- **Writing JSON/text directly** (`Path.write_text(json.dumps(...))`) instead of going
  through `atomic_write_text()` for canonical state.
- **Hardcoding a new color** instead of adding/using a `styles/theme.py` token.
- **Duplicating film/media resolution logic** instead of reusing (or, when
  conventions genuinely differ, matching) the existing per-file resolver idiom.
- **Reinventing combo-popup styling** — always check `combo_popup.py` first.
- **Resizing a "canonical, fine-tuned" widget footprint** (e.g. a scrollbar's own
  container width) to express a new hover/active state, instead of only changing what's
  painted inside the unchanged footprint — this shipped as a real, user-reported
  regression once already.
- **Assuming a "hand-rolled duplicate of shared component X" is live code that needs
  migrating** — always grep for `ClassName(` (the *instantiation*, not the `class
  ClassName` definition) repo-wide first; it might be entirely dead code that should be
  deleted outright instead (this has happened more than once, e.g. Book's
  ~420-line `_IllustrationsDrawer` subsystem, which had zero real callers).
- **Deleting a visualizer's GUI without checking for a same-named headless CLI/MCP
  command sharing its generator module** (Composition's headless CLI/MCP path was
  correctly kept when its GUI was removed).
- **Implementing catalog, lifecycle, source-resolution, ranking, clustering, or
  statistics semantics directly in `mcp_server/`** instead of calling a canonical
  Crossing service. MCP may shape a result for transport, but it must not establish a
  second data model that disagrees with CLI/Python/Illustration behavior.

---

## 15. Development checklist

Before considering a change complete:

- [ ] Read applicable `AGENTS.md` and relevant guide sections; consult prior memory only if useful and consistent with current instructions.
- [ ] Grepped for an existing shared implementation (`visualizers/components/`,
      `styles/theme.py`, `data/`, `services/`) before writing a new helper.
- [ ] Preserved existing behavior exactly, except where a change was explicitly
      requested.
- [ ] Classified any duplication found as accidental (extracted/reused a canonical
      source) or intentional (left alone, documented why) — never silently merged.
- [ ] Used `atomic_write_text()` for any new canonical JSON/text write (or explained
      why it doesn't apply — binary/regenerable/cache).
- [ ] Used `styles/theme.py` tokens instead of hardcoded colors/spacing/fonts.
- [ ] Added small, focused tests matching the touched file's existing test style
      (`unittest.TestCase` or plain pytest functions, whichever the file/area uses).
- [ ] Ran `get_errors` on every touched file.
- [ ] Ran `python3 -m py_compile` on every touched file.
- [ ] Ran relevant focused tests and reported results and limitations; broader suites only when warranted.
- [ ] If a test constructs a real visualizer window, monkeypatched **both**
      `tool.prefs.get` and `tool.prefs.set`.
- [ ] Kept the change incremental/scoped rather than a big-bang rewrite.
- [ ] Classified each new MCP tool as canonical Crossing work or MCP-specific
  presentation/access; canonical work has one shared service and a CLI surface when
  local workflows would benefit from it.
- [ ] Verified that MCP wrappers agree with their canonical service results and do not
  recreate catalog/lifecycle/source/index semantics or fall back to raw data.
