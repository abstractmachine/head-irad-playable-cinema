# Crossing — Agent instructions

Crossing is the Python CLI, Qt visualizer and MCP application for Playable Cinema (HEAD–Genève). Dead Crossing is its Western-film and gameplay research corpus, not the source repository.

## Start here

- Work from `code/crossing-tool/` in the `head-irad-playable-cinema` repository.
- Read [development roadmap](documentation/development-roadmap.md) for current tasks and [engineering guide](documentation/engineering-guide.md) for relevant subsystem conventions. Read only the sections needed for the assignment.
- This file, the engineering guide and the roadmap are authoritative for current development. Completed transitional documents in `documentation/archive/` are historical records, not active instructions. Consult them only when explicitly investigating historical implementation decisions; do not revisit, revalidate or execute archived procedures during ordinary development.
- On the Crossing workstation the source is `/home/cowpoke/playable/head-irad-playable-cinema/code/crossing-tool/`; production is `/home/cowpoke/playable/dead-crossing/`. Never hardcode these paths into application code.
- Current source and tests establish implementation details. This file establishes working policy. Older documentation may describe legacy or fixture-only behavior; do not treat it as current production authority. Report conflicts rather than guessing.

## Working method

Ordinary development is not migration qualification. Inspect relevant source, implement a small coherent change, run focused tests, report results. Do not automatically commit. Preserve unrelated work.

- Scope searches to actual source and tests; exclude `.venv`, build artifacts, generated data and the research corpus. Prefer tracked-source searches and exact paths.
- Reuse existing evidence and components. Do not perform an expensive operation merely to prove a small diagnostic fact.
- No production access, corpus enumeration, model inference, index rebuilding, backup verification, migration commands or registry-wide authentication for ordinary code tasks unless explicitly requested and necessary.
- Do not invent extra safety gates. Preserve existing canonical admission, publication, locking and integrity contracts. If a normal read is unexpectedly expensive, diagnose its cost rather than bypass its checks.
- Default to foreground commands with bounded scope. For small tasks, use a 60-second command budget; stop and report unexpected long operations. Longer intentional tests or processing require an explicit scope and runtime expectation. Do not leave orphaned background jobs or repeatedly retry failures.
- Keep implementation and verification proportional to risk. A blocked test is a reported limitation, not an invitation to expand the task indefinitely.

## Architecture

One canonical implementation, many interfaces. `cli.py` orchestrates; `data/` owns state I/O; `services/` owns domain workflows; `generators/` renders derived outputs; `visualizers/` and `mcp_server/` call shared capabilities. No duplicate domain logic in Qt or MCP. Prefer local imports for heavy/optional models and existing import conventions. Use existing schemas and identity helpers.

Local computation is the ordinary default for AI-assisted artistic production.
Remote processing is an explicit operator-selected alternative, never an automatic
fallback. Operation, provider, model and visual evidence are independent concepts.

MCP may own transport, serialization, cursors and presentation, not alternative search, ranking, lifecycle or resource resolution. Keep its established access restrictions; ordinary generation outputs belong under `outputs/`, not source data.

## Reuse before invention

Before implementing a new interaction mechanism, locate an existing visualizer where the equivalent interaction already works. Reuse or repair that mechanism rather than introducing a parallel implementation.

Apply the same principle to shared services, resource retrieval, indexing, caching, rendering, CLI dispatch and worker management. When equivalent functionality behaves differently, investigate inconsistent integration with existing components first.

Prefer reuse, removal of duplicated logic, corrected integration, consolidation of genuinely equivalent mechanisms and retirement of obsolete implementations within the requested scope. Do not introduce managers, controllers, adapters, caches, dispatchers or abstractions when the existing architecture already provides the functionality.

For execution-path simplification, eliminate redundant calls and authentication within a logical operation, reuse already-loaded and validated data, and remove redundant parsing and sorting. Do not add caching infrastructure to compensate for redundant execution. Preserve permanent resource correctness and integrity contracts; identify transitional migration dependencies for later retirement rather than optimizing them through new abstraction. See [engineering conventions](documentation/engineering-guide.md#reuse-before-invention).

## Resources and production

Dead Crossing's media-first migration is completed and released. Use canonical registered resource resolution and existing project admission; do not infer layout from directory existence or fall back to legacy paths. Canonical media types are `movie` and `gameplay`; retain supported aliases at interfaces. Use stable media, shot and registered instance identities, not display titles or legacy ordinals.

The obsolete `data/silhouettes/catalog/` and `data/engravings/catalog/` roots were removed by the operator. Their ordinary constructors, discovery and fallback resolution are retired. Do not recreate them. Historical audit/import, recheck/replacement and archive executors are retired. Preserve recorded assignment overlays, exclusion guards and correction recovery while current canonical decisions still depend on them; do not reconstruct their history. `.scanned` is disposable processing bookkeeping, not lifecycle state; do not confuse it with identity allocation or publication records.

Preserve annotations, curated selections, published resources, provenance and recovery evidence. Use existing controlled publication/edit APIs and atomic text helpers where appropriate; do not substitute raw writes for registered transactions. Derived caches should be reconstructible, but rebuilding is explicit. Normal discovery uses active resources and ready indexes; historical access is explicit. Do not silently scan or rebuild when an index is stale or missing.

The migration engine/command family and completed R2a/R2b conversion APIs are retired. Ordinary admission uses permanent canonical context, not migration evidence. Existing enrollment initializes new canonical projects; first annotation publication uses revision zero through the existing journal/CAS. Do not introduce another initialization or conversion framework.

Destructive maintenance and backup operations retain their established authorization and recovery requirements. Preserve historical migration evidence; engine retirement does not authorize its deletion or reopen completed migration.

### Index consumption and dependency-scoped invalidation

Persisted indexes, resource revisions and dirty flags exist to eliminate unnecessary computation during ordinary application operations.

CLI, Visualizers and MCP must consume existing indexes through shared canonical services without implicitly rebuilding, revalidating or authenticating unrelated resource families.

Freshness checks must follow actual data dependencies. A modification to one resource family should invalidate only the derived resources that depend upon it.

Perform expensive computation and appropriate integrity validation at publication, explicit index construction, actual resource consumption or explicit audit boundaries.

Do not turn corpus-wide integrity auditing into an implicit prerequisite for ordinary browsing.

Reuse existing revision tracking, dirty-state mechanisms and persisted indexes. Do not introduce parallel invalidation systems or additional caching layers to compensate for incorrect dependency boundaries.

Migration-specific verification requirements must not become permanent ordinary application requirements merely because they were necessary during a historical transition.

For vocabulary, the following dependency semantics are permanent:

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

Ordinary reads must not invalidate indexes. Publication invalidates affected
dependencies, not unrelated resource families; successful index publication
records current dependency evidence. Apply equivalent reasoning to other indexes:
full corpus statistics depend on embedding inventory, but text vocabulary does not.

## Visualizers

### Preserve established visual design

Crossing's visual appearance and interaction design are intentional operator
decisions. Preserve them during optimization, refactoring and bug fixes unless a
design change is explicitly requested. Establish intended behavior from existing
implementations, shared styles, documentation and Git history; distinguish
rendering defects from incorrect source or derived data. Reuse shared components
and styles, and report ambiguity rather than making unsolicited design decisions.
See [engineering principles](documentation/engineering-guide.md#preserve-established-visual-design).

Structured vocabulary selection matches whole field-normalized labels, never
joined list entries or substrings of longer concepts. Reuse shared search's exact
concept mode and existing normalization. Keep lexical/free-text and embedding
retrieval distinct; do not impose exact matching on those operations.

Opening a visualizer is a browsing operation, not a corpus-processing operation. Illustration is the reference for indexed facets, bounded pages, asynchronous retrieval, lazy tabs and cancellation of stale requests. Book is another useful reference.

- Reuse `WindowVisualizer`, `Inspector`, `TabbedPanel`, `TabPanel`, `CollapsibleSection`, `MetadataBlock` and `InspectorValue`. Sync's floating Inspector is an intentional exception.
- Use the single `KeyboardManager` in `tool/shortcuts.py`; reuse launcher and IPC mechanisms. Shotlist and Illustration historically manage their own IPC; verify relevant current dispatch before changing it.
- Reuse theme tokens, combo styling, thumbnail and selection components, and existing preference keys. Do not change fixed scrollbar footprints or create competing event filters.
- Keep I/O off the GUI thread, widget population bounded, and loading indicators responsive. Use model/view virtualization where appropriate; do not create all thumbnails or initialize models at startup. Cancel or discard superseded results and stop loading indicators on success, error and cancellation.
- Preserve filter semantics, selection, navigation and existing behavior except for requested changes. Consult the relevant visualizer documentation and engineering guide before inventing a new component.

## Tests

Use the repository's existing `uv` environment and test style. For Qt tests set `QT_QPA_PLATFORM=offscreen`. When constructing real windows, sandbox **both** `tool.prefs.get` and `tool.prefs.set` before construction. Use temporary projects and stub heavy models at the imported call site. Never point tests at production.

Run syntax checks and targeted tests covering the changed behavior; broaden coverage when shared contracts change. Full regression suites are appropriate for broad changes or explicit qualification, not every edit. Report native aborts or incomplete runs accurately; do not hide failures, add arbitrary exclusions or claim exact full-suite pass deltas without evidence.

## Completion

Report changed files, behavior, focused test results and limitations. Update relevant user documentation with the implementation; do not rewrite unrelated docs. Stop at the requested scope. For current priorities use the roadmap, not old agent memories or migration transcripts.

For simplification work, report before/after operation counts, mechanisms consolidated or removed, and implementation lines added and deleted separately from tests and documentation. Distinguish source-established counts from runtime measurements; do not invent either.
