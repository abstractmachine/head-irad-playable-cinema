# Crossing — Development roadmap

Status baseline: 2026-12-06. Operator observations and reported execution results, not a new production audit.

## Completed work

- Stage 2B.3d media-first migration (`media-first-stage-2b3d`): status reported maintenance `open`, phase/status `released`, approval `completed`, workflow `Completed and reopened`. All 669,634 moves, 668,681 transforms and 15 index outputs completed; 668,004 silhouette identities published, 46 excluded. Historical BEST failure text persisted in status; it was previously authenticated as retained historical text, not current graph rejection.
- December 2 functional smoke test: 15 representative service checks passed, including canonical admission, movie/gameplay discovery, annotations, BEST retrieval, silhouettes, engraving, vocabulary, cached statistics, embeddings and scoped search. Not exhaustive certification or an MCP transport/Qt test.
- H1: operator renamed and manually deleted both obsolete `data/silhouettes/catalog/` and `data/engravings/catalog/` trees. Residual markers and pairs were intentionally expendable. No further reconciliation needed. Preventing recreation remains separate work.
- CLI1: canonical CLI invocation validation is committed, as reported by the operator. Missing/invalid subcommands, required arguments and conditional invocation errors use complete contextual help and exit status 2; operational failures remain distinct.

## Active development sequence

IDs below follow the latest agreed roadmap; earlier conversations grouped navigation/naming together as V1 and used different performance IDs. Use task names as well as IDs.

| ID | Assignment | State |
|---|---|---|
| D1 | Persistent engineering documentation | Prepared; operator installation/review pending |
| V1 | Restore F3 Shotlist navigation | Implemented; awaiting operator GUI confirmation |
| V2 | Complete Catalog terminology and lifecycle | Implemented; awaiting operator GUI confirmation |
| V2.1 | Restore Catalog zoom keyboard shortcuts | Operator-verified |
| V3 | Restore fast Mosaic cold startup | High |
| V3.1 | Simplify vocabulary retrieval execution paths | Prioritized; implementation pending |
| V4 | Restore fast Project summary loading | High |
| V5 | Palette and Flipbook lazy loading | High |
| H2 | Prevent recreation of obsolete catalog roots | Pending, source-only first |
| D2 | Incremental documentation modernization | Alongside affected changes |
| T1 | Misleading retained migration errors in status | Deferred |
| T2 | Excessive repeated migration finalization verification | Deferred |

### V1 — Shotlist navigation

F3 and the Shots header use raise-only navigation, preserving the running
Shotlist's media, movie, scene, shot and frame without a resource reload.
Shotlist IPC distinguishes `raise` from explicit `load`; the standalone
full-film launcher checks for an existing instance before resolving its playlist.
Focused in-process, real IPC, startup and minimized-window tests cover this.
Awaiting operator GUI confirmation.

### V2 — Catalog naming

`crossing catalog` replaces the complete former metadata command family;
`crossing visualizer catalog` opens the browser. Neither obsolete metadata CLI
invocation is accepted. The media browser module/class and dispatch use Catalog;
resource metadata, storage and persisted preferences retain their appropriate names.
Cancelled thumbnail population resumes on reopen, preserving completed images;
fully loaded grids do not restart. CLI parity and lifecycle regressions are tested.
Awaiting operator GUI confirmation. No V3–V5 performance work is included.

### V2.1 — Catalog keyboard zoom

Operator-verified. Catalog reuses `ZoomManager.handle_key_event()` and Palette's
existing window-level integration, supporting Ctrl+Plus, Ctrl+Equals and
Ctrl+Minus with window, browser or thumbnail focus. Buttons, Ctrl+wheel, limits
and persisted zoom remain intact. Duplicated page key handling was removed;
no new mechanism was introduced. Implementation: 7 lines added, 11 deleted
(net -4), separately from tests and documentation. Seventeen focused Qt tests
passed. This confirmation does not change the broader V1/V2 confirmation state.

### V3 — Mosaic

Operator: F4 cold startup very slow, fans accelerate during default `<All Titles>` / `<All Shot Types>` / `<All Fields>` / `<A-Z>` vocabulary loading; warm F4 works. Actual GPU/model activity unverified. Measure admission/resource reads, vocabulary merge/facets, GUI row creation/layout and any frame/model work separately. Existing docs describe worker-loaded indexed vocabulary, batched rows and no raw annotation fallback. Restore those properties before designing new infrastructure. Illustration is the fast reference. Keep structured/derived vocabulary and shot-type semantics intact.

### V3.1 — Simplification priorities

The objective is not merely faster vocabulary retrieval: it is a simpler
execution path. Prioritize:

1. Eliminating repeated calls.
2. Eliminating repeated authentication within a logical operation.
3. Reusing already-loaded and validated data within its valid scope.
4. Removing redundant parsing and sorting.
5. Removing duplicated implementations where they are genuinely equivalent.

Follow [reuse-before-invention and simplification conventions](engineering-guide.md#reuse-before-invention).
Do not add caching infrastructure to compensate for redundant execution, or
optimize historical migration dependencies through additional abstraction.
Preserve permanent resource correctness and integrity contracts; identify
transitional dependencies for removal when obsolete migration machinery is
retired in the next development phase.

Report before/after operation counts per logical operation, mechanisms
consolidated or removed, and implementation lines added and deleted separately
from tests and documentation. Distinguish source-established counts from
runtime measurements. Implementation remains pending; these priorities do not
authorize production profiling or migration operations.

### V4 — Project

Operator: Shots and Vocabulary columns load more slowly than before migration. Other navigation works. Trace cached corpus statistics and vocabulary readers and repeated admission/freshness work. No automatic rebuild or annotation traversal. Show unavailable/stale states honestly and keep GUI responsive. Compare with fast Illustration summary columns.

### V5 — Palette and Flipbook

Operator: F8/F9 slow; Palette can hang. Inspect initialization, selected-title loading, grid creation, thumbnails and any eager work. Defer inactive/unselected work; use bounded workers and incremental or virtualized views. Preserve existing palette/motif semantics and exports. No implicit generation.

### H2 — Legacy roots

Inspect current path helpers and `.scanned` call sites only. Registered workflows must not recreate removed catalog roots. Legacy support can remain intentional. Redundant future scanning is acceptable; overwriting or duplicating published resources is not. No historical marker comparison or exclusion reconciliation.

## Reference behavior and verification

Illustration/F7, Book/F10 and Sync/F12 open quickly; preserve them. Catalog via Movies/Gameplay headers and Shotlist via Shots header work. F4/F8/F9 open but have startup issues. Use focused fixture tests, then operator-led representative GUI checks where needed. Record cold vs warm behavior and measured timings rather than inventing performance thresholds. Production profiling requires separate agreement and bounded scope.

## Deferred work

D2: `commands.md`, `project.md`, `mcp.md`, `source.md`, archive and individual visualizer docs contain mixed historical/current descriptions. Update affected sections with verified code, not a wholesale rewrite. T1: distinguish historical error text from current blockers. T2: review repeated full verification cost without weakening existing safety contracts. Neither requires reopening the completed migration.
