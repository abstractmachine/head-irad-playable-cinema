# Crossing — Development roadmap

Status baseline: 2026-12-06, supplemented by operator-confirmed R2a/R2b deployment and GUI observations. R2c is source/fixture work, not a new production audit.

## Completed work

- Stage 2B.3d media-first migration (`media-first-stage-2b3d`): status reported maintenance `open`, phase/status `released`, approval `completed`, workflow `Completed and reopened`. All 669,634 moves, 668,681 transforms and 15 index outputs completed; 668,004 silhouette identities published, 46 excluded. Historical BEST failure text persisted in status; it was previously authenticated as retained historical text, not current graph rejection.
- December 2 functional smoke test: 15 representative service checks passed, including canonical admission, movie/gameplay discovery, annotations, BEST retrieval, silhouettes, engraving, vocabulary, cached statistics, embeddings and scoped search. Not exhaustive certification or an MCP transport/Qt test.
- H1: operator renamed and manually deleted both obsolete `data/silhouettes/catalog/` and `data/engravings/catalog/` trees. Residual markers and pairs were intentionally expendable. No further reconciliation needed. Preventing recreation remains separate work.
- CLI1: canonical CLI invocation validation is committed, as reported by the operator. Missing/invalid subcommands, required arguments and conditional invocation errors use complete contextual help and exit status 2; operational failures remain distinct.
- V2.1: Catalog keyboard zoom is operator-verified; the broader V1/V2 GUI confirmations remain separate.
- V3.1: vocabulary/cached-summary execution-path simplification is implemented and focused-fixture tested (258 passing tests); no later operator confirmation is recorded.
- R1: [migration-retirement dependency and deletion plan](migration-retirement-plan.md) completed from source and existing reports. No removal implementation or production qualification.
- R2a: permanent admission detached from completed migration evidence; explicit control-metadata normalization implemented. Focused admission, real publication recovery and unchanged vocabulary tests: 332 passed. Operator reports successful production normalization (`normalized: true`); no additional GUI verification is inferred.
- R2b: dependency-scoped vocabulary/statistics consumption and publication invalidation implemented; 295 focused tests passed. Production freshness-metadata refresh and ordinary Project/Mosaic operation are operator-confirmed.

## Active development sequence

IDs below follow the latest agreed roadmap; earlier conversations grouped navigation/naming together as V1 and used different performance IDs. Use task names as well as IDs.

| ID | Assignment | State |
|---|---|---|
| D1 | Persistent engineering documentation | Installed in AGENTS.md and engineering guide; operator review not recorded |
| V1 | Restore F3 Shotlist navigation | Implemented; awaiting operator GUI confirmation |
| V2 | Complete Catalog terminology and lifecycle | Implemented; awaiting operator GUI confirmation |
| V2.1 | Restore Catalog zoom keyboard shortcuts | Operator-verified |
| V3.1 | Simplify vocabulary retrieval execution paths | Implemented; awaiting operator confirmation |
| R1 | Migration retirement dependency/removal plan | Completed; source-only plan |
| R2 | Remove completed migration infrastructure | R2a/R2b deployed; R2c source retirement verified |
| R2a | Detach permanent admission and normalize control metadata | Implemented; production normalization operator-confirmed |
| R2b | Consume persisted indexes with dependency-scoped freshness | Production metadata refresh and GUI operation operator-confirmed |
| R2c | Delete migration engine/CLI and obsolete legacy support | Complete; 967 focused tests passed |
| R3 | Permanent compound-label correctness across Silhouette, Engraving, Mosaic and Cloud | Complete; 27 focused tests passed |
| R4 | Invalid-resource cleanup and historical-remediation retirement | R4a–R4c complete; R4d/e removes seven remediation modules and exclusive workflows; assignment/exclusion guards retained |
| V3 | Restore fast Mosaic cold startup | Deferred until architectural simplification effects are assessed |
| V4 | Restore fast Project summary loading | Deferred until architectural simplification effects are assessed |
| V5 | Palette and Flipbook lazy loading | Deferred until architectural simplification effects are assessed |
| H2 | Prevent recreation of obsolete catalog roots | Folded into R2 canonical-path cleanup; no production reconciliation |
| D2 | Incremental documentation modernization | Alongside affected changes |
| T1 | Misleading retained migration errors in status | Superseded by R2 command-family retirement |
| T2 | Excessive repeated migration finalization verification | Superseded by R2 engine retirement |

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

Deferred. The source execution-path audit is complete; do not repeat it. Assess
the effects of V3.1 and R2 before undertaking further startup/UI performance work.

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
runtime measurements. Implemented: canonical and derived artifacts each load
once per media-scope request; field selection reuses parsed data and only final
aggregation is sorted. V3.1 retained one registered source-authentication pass;
R2b subsequently removes that pass entirely. Both families share a committed
JSON dependency token. Project's cached columns consume persisted statistics
and one parsed vocabulary index without gathering source paths.
Legacy freshness TTL remains separate from registered metadata checks.
Focused temporary-fixture tests verify loader/parse/enumeration/authentication
counts, final ordering and provenance, source/registry changes, missing/stale
indexes and project/media isolation. No timing thresholds or production
measurements are used.

Awaiting operator confirmation; no confirmation is inferred from the R1 assignment.
R2a has removed maintenance receipt and release/graph dependencies from ordinary
admission. R2b has removed collection-wide source authentication from index reads
under the [index-consumption convention](engineering-guide.md#index-consumption-and-dependency-scoped-invalidation).
No GUI population/lifecycle, loading-animation
or Palette rendering work is included. These priorities do not authorize
production profiling or migration operations.

### R1–R4 — Architectural retirement and correctness

[R1](migration-retirement-plan.md) separates completed migration execution from
permanent project identity/locking, registry publication/allocation, atomic writes
and interrupted ordinary publication recovery. It inventories whole modules,
embedded branches, CLI/tests and legacy paths with source line estimates.
Historical assignment/exclusion evidence and silhouette remediation are separate.

R2 follows three independently fixture-verifiable steps: detach admission from
receipts/graph journals using existing context/state; narrow vocabulary/summary
freshness to relevant committed source evidence; remove the migration command
family/engine and disentangle legacy callers. R2a is implemented, including explicit
normalization using existing exclusive ownership and atomic control-state writes;
the operator reports the [production procedure](canonical-admission-normalization.md)
completed successfully.
Existing publication journals/recovery and historical assignment/exclusion state
remain intact.

R2b's operator-approved contract consumes the persisted index, not its entire
source corpus. Use relevant committed revisions, dependency evidence and dirty
state without annotation/embedding-wide hashing during browsing. Preserve
integrity at actual resource consumption, publication, explicit construction and
audit boundaries. Arbitrary out-of-band source corruption need not be detected by
unrelated index readers. Prefer explicit freshness-metadata refresh where valid
over obsolete-token compatibility or needless content rebuilding. Preserve
explicit collection auditing and permanent write/recovery contracts. Resolve
affected freshness metadata explicitly; no
silent rebuild, new cache, new index format or replacement registry architecture.
Implemented: registered vocabulary checks only committed JSON dependencies;
statistics consult their relevant commitments and persisted-index/dirty evidence.
Embedding-only publication no longer invalidates Illustration or marks text-derived
media resources dirty. Full statistics still depend on embedding inventory.
The [freshness-metadata conversion](index-freshness-refresh.md) is operator-confirmed
completed. R2c removes the temporary conversion APIs and historical token/stamp
reconstruction. No obsolete-token fallback is retained in ordinary reads.

### R2b — Operator GUI confirmation

Following R2b, the Project visualizer opens instantaneously. The previously
observed delays in Shots and Vocabulary population are no longer a significant
operator concern. Mosaic startup is substantially faster.

Two Mosaic loading behaviors remain observable:

- Responsive visualizer with Vocabulary loading animation for approximately
  2–3 seconds.
- Occasional interface blocking for approximately two seconds, followed by
  complete population without a visible loading animation.

A fresh application process launched through `crossing visualizer` consistently
exhibits the first behavior. Movie and gameplay browsing exhibit comparable
loading performance. Production index freshness-metadata refresh is
operator-confirmed.

These are qualitative operator observations, not instrumented performance
measurements. The remaining Mosaic issue concerns inconsistent activation/loading,
not the previously identified corpus-wide source authentication. Defer further
visualizer performance work until migration and historical-remediation retirement
are complete. Trace existing execution paths and reuse working mechanisms before
considering additional workers, caches or loading abstractions.

### R2c — Physical migration retirement

The seven R1 whole-module candidates (4,801 implementation lines) and the obsolete
resource-layout module are removed. The migration CLI family, annotation-name,
annotation-field, shotlist-field and local-provenance conversion commands are
retired, without aliases. Completed R2a/R2b conversion infrastructure is removed.
Ordinary consumers/producers use canonical paths and existing registry publication.
New-project enrollment shares the existing allocator/storage schema, and first
annotation publication uses the ordinary journal at revision zero.
The separately approved legacy `prepare` provider and status conversion are also
retired. Generation requires an explicit provider, never a new inference default.

Focused canonical regression selection: **967 passed in 24.56 seconds**.
Changed Python files compile and permanent CLI/services import without retired
modules. This is fixture verification, not a full regression suite or R2c GUI
confirmation. No production access or index refresh is required or performed.

See the [retirement inventory](migration-retirement-plan.md) for retained permanent
contracts and precise R3/R4 historical dependencies. No production resource or
historical evidence deletion, index rebuild or visualizer lifecycle change is
included.

R3 has established permanent compound-label correctness across Silhouette,
Engraving, Mosaic and Cloud. R4 then handles separately authorized invalid-resource cleanup
and historical-remediation retirement, preserving curated selections, provenance,
reservations and effective lifecycle state. Completed migration and obsolete-root
removal are not reopened. R1 itself implements none of these removals.

### R3 — Permanent compound-label correctness

R2c source retirement is complete (967 focused tests passed); production was not
requalified. R3 found remaining substring acceptance in structured source
classification and lexical routing of Mosaic vocabulary clicks. Shared search now
offers exact, existing-normalization concept selection; Silhouette preflight and
candidate search use it. Engraving's stored-label/identity selection was already
exact. Typed/derived Mosaic queries, Cloud word frequencies and semantic ranking
retain their distinct semantics. No rendering/loading changes are included.
Focused verification: **27 passed in 0.97 seconds**; changed Python compiles.
No inference, corpus processing, index rebuilding or production access.

R4 can reuse recorded `silhouette_provenance.csv` classifications
(`QUESTIONABLE_SPLIT`, `QUESTIONABLE_PARTIAL`, `QUESTIONABLE_UNSUPPORTED`), source
values/exact-match evidence and persisted `search_provenance.audit_classification`.
These are candidate evidence, not blanket deletion authority. Effective assignment,
exclusion, correction and replacement commitments must be checked by stable
registered identity before separately authorized cleanup. Registry
`classification_corrections` records preserve correction details.

Historical provenance import/audit, curation/recheck/replacement, archive/reference
and correction evidence remain for R4; they are not the permanent matching engine.
No production evidence was read, reconciled or deleted in R3.

### R4a — Bounded cleanup planning

Source-only [cleanup and code-removal plan](historical-remediation-retirement-plan.md)
completed. Recorded audit categories are questionable/unverifiable, not automatic
confirmed-invalid deletion authority; exact populations await an operator-approved
narrow evidence query. Canonical physical retirement is not implemented: location
deletion is trigger-blocked and engraving removal explicitly refuses execution.
Do not substitute historical archival or raw deletion. Preserve identities,
reservations, valid replacements, independent Book assets and legitimate inactive
states. About 5,498 gross implementation lines are conditional retirement
candidates, not a guaranteed net deletion. R3 is complete; R4 execution remains
blocked on approved candidates and a permanent lifecycle operation. No production
access, cleanup, rebuild or historical infrastructure deletion occurred in R4a.

### R4b — Recorded evidence consultation complete

Operator-confirmed complete: existing historical audit summaries have been
consulted. The operator accepts the current canonical population as authoritative;
previous canonical validity and correction work must not be repeated. No new
classification, semantic investigation or historical reconciliation is required.
No additional counts or validity conclusions are inferred here.

### R4c — Permanent generated-resource removal

Existing engraving removal planning/execution now shares exact-resource lifecycle
functionality with `crossing silhouette remove`. Both require explicit immutable
instance IDs; execution requires `--apply --approved-resource-edit`. Silhouette
dependencies require explicit `--include-engravings`; Book references block deletion.
Selected JSON/image payloads and live location rows disappear, immutable identities,
reservations, runs and independent Book assets remain. Removal is terminal for the
selected identity/publication pair. Interrupted operations reuse existing publication
recovery; no new journal, archive, historical deletion service or implicit rebuild.

Only touched browse-index scopes and dependent statistics stale. Current canonical
metadata exposes labels, assignments and persisted provenance for operator-selected
cohorts, but no dedicated confirmed-disposable flag exists. Do not infer such a flag
from inactive/superseded state or reconstruct old audits. Historical assignment
overlays/exclusions and supported correction/curation dependencies remain until
separately retired; approximately 5,498 conditional historical lines are not deleted
in this capability-only assignment. No production deletion or modification occurred.
Focused removal/publication/reservation/CLI selection: **346 passed in 9.00 seconds**,
including actual CLI recovery of interrupted silhouette and engraving removal.
Changed Python compiles; no full suite, source classification, inference, index
rebuild or corpus traversal was performed for removal verification.

### R4d/e — Historical remediation implementation retired

Removed all seven whole-module candidates from the
[retirement inventory](historical-remediation-retirement-plan.md): semantic
provenance import, canonical-search audit/import, recheck, archive planner/executor
and archive-reference compatibility. Their exclusive CLI registrations/handlers,
tests and current documentation are removed. Silhouette curation retains ordinary
human-best selection; historical deassign/recheck/replacement and source-job commit
machinery are gone. Illustration no longer exposes the recheck-coupled De-assign
action or archive-reference fallback. No rendering/loading redesign was performed.
Removed unreachable extraction recheck/cache-bypass branches, historical cohort
execution and preparation-only correction registration.

Current canonical decisions are not reconstructed or rewritten. Permanent exact
concept validation, ordinary provenance/review, inactive/superseded assignments,
immutable allocation, publication/CAS/recovery, generated-resource removal and Book
assets remain. Focused fixtures cover accepted journal-backed assignment overlays
and excluded-identity publication refusal without historical investigation.

Precise retained dependencies:
- `resource_locations.current_location()` still applies recorded graph-key
  assignments at their committed revision; deleting that read branch could expose
  frozen active JSON instead of an accepted inactive/superseded assignment.
- Historical-exclusion checks and their registry index prevent republication where
  a prior exclusion is not represented by terminal ordinary removal.
- `resource_corrections` retains missing-field proposal/application/status because
  existing prepared correction records use that recovery path; permanent registered
  reclassification planning also remains. The exclusive six-case cohort executor
  and unpublished-registry registration path are removed.
- Identity research/census and legacy reservations remain outside the defect-specific
  inventory. No evidence, persisted journal, identity or reservation is deleted.

No production access, historical CSV processing, semantic investigation, migration
reconciliation, resource deletion, regeneration, inference or production index
rebuild occurred. No full regression suite or automatic commit.

Verification: **361 focused tests passed in 8.93 seconds**; changed Python syntax
and added-line whitespace checks pass. A broader canonical selection had
634 passes and one pre-existing terminal-identity-reuse expectation failure.
Broader GUI/curation checks also encountered legacy fixture failures (missing
canonical metadata/registry or a removed scanner mock); seven retained
failure/error cases were reproduced with committed implementations, not hidden
by changing permanent behavior. Those unrelated fixtures remain unchanged.

Source-established removal: seven whole modules (4,510 lines) become zero;
implementation **+12 / -6,150** (net -6,138), separately from tests/documentation.

### R4f — Historical classification interface retired

Removed Illustration's historical Provenance filter/evidence sections, presentation
helpers, source filter/reset integration and obsolete section preference consumers.
The obsolete recheck-state Info row is also gone; assignment state remains.
Historical classification query parameters, SQLite columns and facet index are
removed. New derived payloads omit `search_provenance`; canonical resource metadata
is not rewritten. Existing schema-v7 indexes with extra historical columns/payloads
remain consumable without rebuilding, upgrading or invalidating them.
No corresponding CLI/MCP classification selector remains; resource-free CLI
tests reject obsolete options. Ordinary source/model/generation provenance,
annotations, assignment overlays, exclusion guards and publication/removal recovery
are preserved.

Requested bounded production read, 2026-12-07: the ready persisted movie index has
601,442 active silhouettes (569,624 classified valid, 31,812 without historical
classification, six unverifiable, zero questionable). Gameplay has 5,246 active,
all historically valid, with zero questionable/unverifiable candidates. The six
displayed movie identities were selected from that index, not reclassified.
The existing ordinary removal planner found six selected publications, no dependent
engravings, direct Book references or pending-operation blockers. Exact removal
commands are proposed for operator approval; **no deletion was performed**.
No historical CSV, audit, reconciliation, resource traversal, inference or production
index rebuild occurred.

Verification: **327 focused tests passed in 8.92 seconds**, including v7 indexes
with/without historical columns, ordinary provenance, inactive/superseded visibility,
recorded assignment/exclusion guards, CLI errors, navigation and removal/recovery.

### V4 — Project

Deferred pending assessment of V3.1/R2 effects. Existing findings remain context,
not an instruction to repeat the completed audit.

Operator: Shots and Vocabulary columns load more slowly than before migration. Other navigation works. Trace cached corpus statistics and vocabulary readers and repeated admission/freshness work. No automatic rebuild or annotation traversal. Show unavailable/stale states honestly and keep GUI responsive. Compare with fast Illustration summary columns.

### V5 — Palette and Flipbook

Deferred pending assessment of architectural simplification. No Palette rendering
or visualizer loading changes are included in R1/R2.

Operator: F8/F9 slow; Palette can hang. Inspect initialization, selected-title loading, grid creation, thumbnails and any eager work. Defer inactive/unselected work; use bounded workers and incremental or virtualized views. Preserve existing palette/motif semantics and exports. No implicit generation.

### H2 — Legacy roots

Canonical-path prevention is included in R2; historical-remediation removal is
reserved for R4. The operator's root removal remains completed.

Inspect current path helpers and `.scanned` call sites only. Registered workflows must not recreate removed catalog roots. Legacy support can remain intentional. Redundant future scanning is acceptable; overwriting or duplicating published resources is not. No historical marker comparison or exclusion reconciliation.

## Reference behavior and verification

Illustration/F7, Book/F10 and Sync/F12 open quickly; preserve them. Catalog via Movies/Gameplay headers and Shotlist via Shots header work. F4/F8/F9 open but have startup issues. Use focused fixture tests, then operator-led representative GUI checks where needed. Record cold vs warm behavior and measured timings rather than inventing performance thresholds. Production profiling requires separate agreement and bounded scope.

## Deferred work

D2: `commands.md`, `project.md`, `mcp.md`, `source.md`, archive and individual visualizer docs contain mixed historical/current descriptions. Update affected sections with verified code, not a wholesale rewrite.

T1/T2 are superseded by R2 deletion of migration status/finalization machinery;
do not optimize or requalify the completed workflow. V3/V4/V5 remain deferred
until architectural simplification effects can be assessed with separately
agreed, bounded verification.
