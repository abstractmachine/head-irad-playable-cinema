# Crossing — Development roadmap

Status baseline: 2026-12-06, supplemented by operator-confirmed R2a/R2b deployment and GUI observations. R2c is source/fixture work, not a new production audit.

Current development authority is [AGENTS.md](../AGENTS.md), the
[engineering guide](engineering-guide.md) and this roadmap. Completed transitional
documents under `archive/` are historical records, not active instructions.
Consult them only when explicitly investigating historical implementation decisions;
do not revisit, revalidate or execute archived procedures during ordinary development.

## Completed work

- Stage 2B.3d media-first migration (`media-first-stage-2b3d`): status reported maintenance `open`, phase/status `released`, approval `completed`, workflow `Completed and reopened`. All 669,634 moves, 668,681 transforms and 15 index outputs completed; 668,004 silhouette identities published, 46 excluded. Historical BEST failure text persisted in status; it was previously authenticated as retained historical text, not current graph rejection.
- December 2 functional smoke test: 15 representative service checks passed, including canonical admission, movie/gameplay discovery, annotations, BEST retrieval, silhouettes, engraving, vocabulary, cached statistics, embeddings and scoped search. Not exhaustive certification or an MCP transport/Qt test.
- H1: operator renamed and manually deleted both obsolete `data/silhouettes/catalog/` and `data/engravings/catalog/` trees. Residual markers and pairs were intentionally expendable. No further reconciliation needed. Preventing recreation remains separate work.
- CLI1: canonical CLI invocation validation is committed, as reported by the operator. Missing/invalid subcommands, required arguments and conditional invocation errors use complete contextual help and exit status 2; operational failures remain distinct.
- V2.1: Catalog keyboard zoom is operator-verified; the broader V1/V2 GUI confirmations remain separate.
- V3.1: vocabulary/cached-summary execution-path simplification is implemented and focused-fixture tested (258 passing tests); no later operator confirmation is recorded.
- R1: [migration-retirement dependency and deletion plan](archive/migration-retirement-plan.md) completed from source and existing reports. No removal implementation or production qualification.
- R2a: permanent admission detached from completed migration evidence; explicit control-metadata normalization implemented. Focused admission, real publication recovery and unchanged vocabulary tests: 332 passed. Operator reports successful production normalization (`normalized: true`); no additional GUI verification is inferred.
- R2b: dependency-scoped vocabulary/statistics consumption and publication invalidation implemented; 295 focused tests passed. Production freshness-metadata refresh and ordinary Project/Mosaic operation are operator-confirmed.

## Active development sequence

### E2 — Local Qwen engraving workflow restoration

Implemented with temporary fixtures only. Best/Enter now commits `human_best`
through the existing resource publication journal and revision CAS, preserving
image bytes, identity and lifecycle assignment. Multiple Best silhouettes remain
supported; unmarking changes only artistic selection. Engravings display the same
persisted marker as **Selected**, independently of human review or publication.

Local generation/batch, retained-run publication and human review now accept the
required authorization/context. Canonical project context supplies the registry
when omitted; review still requires a loaded publication revision. Illustration's
existing Engrave/Generate Marked subprocesses now use local Qwen with explicit
publication selection. Batch skips already-generated publications in its configured
mode. Existing repair source-frame evidence remains available; settings, prompts,
preparation and alpha processing are unchanged.

E2.1 below replaces manual engraving-index refresh after canonical publication
with scoped row maintenance. E2.2 extends that same mechanism to silhouette Best
edits; missing/incompatible silhouette indexes still require explicit construction.

Future restrained automatic proposals should reuse existing quality, viability
and proposal mechanisms to mark Best, followed by subtractive operator unmarking.
No new ranking, selection store or curation interface is introduced.
No production access, selection edits, generation/inference, model downloads,
publication or index rebuilding were performed; no automatic commit.
Verification: 60 focused temporary-fixture tests passed (293 deselected), including
canonical checksum-safe selection, scoped invalidation, Best filtering after an
explicit fixture index refresh, Qt dispatch, local source-frame evidence,
publication/review authorization and publication recovery. Python syntax and
patch whitespace checks passed.

### E2.1 — Engraving index scope, visibility and linked counts

Source-established cause: Illustration's existing index QThread called
`rebuild_all` even from Engravings, authenticating every silhouette before
reaching engravings, and building a media-wide annotation lookup. It now calls
`rebuild_index` for the originating tab and selected media only. Engraving
discovery uses the registry's existing unique canonical-path index, not a scan of
silhouette rows; authentication covers only engraving publications and their
exact source silhouettes. Shot-type enrichment reads only their associated
media's annotation JSON.

Bounded read-only operator-resource inspection found two completed local movie
engravings: Companeros/bird and The Outlaw Josey Wales/cowboy hat, both registered
as frame publications at revision 1. The persisted movie engraving index still
contains only Bird and has stale revision evidence, explaining Project's last
indexed count of one. The hat's complete canonical pair and source validate.
Bird's engraving JSON fails its registered checksum; its PNG and source pair
match. Unrestricted indexed browsing therefore reports a canonical integrity
error, not a media/filter exclusion. No production metadata was repaired, index
rebuilt or engraving regenerated; Bird requires a separately authorized repair
before both resources can pass a rebuild.

Canonical engraving publication/removal now updates only the affected instance's
rows/count in the existing SQLite browse index. Ready indexes remain current;
pre-existing stale evidence is preserved, and missing/incompatible indexes are
constructed at the write boundary from engravings only. Replacement, review and
Selected edits do not increase counts; unlinked attempts never affect them.
Interrupted index updates remain explicit and use existing publication recovery.
The existing registry lock protects rebuild snapshots against concurrent writes.

Illustration's existing generation callbacks reload the engraving catalog and
invalidate the relationship lookup. Its Delete worker now invokes canonical,
reference-aware removal rather than recursively deleting an instance directory.
Sources, sibling modes and retained runs are preserved, and errors are reported.
The originating browser alone refreshes after a rebuild, even if tabs changed
while its worker ran. Index errors identify the failing path rather than appearing
as empty successful pages. V10 below supersedes Project's reactivation refresh:
activation now preserves its display; explicit indexing still refreshes columns.
No new threading, cache or progress infrastructure.

Verification: **96 focused temporary-fixture tests passed** (531 deselected);
Python syntax checks for 13 affected files and patch whitespace checks passed.
Tests cover linked/unlinked generation,
replacement/selection/removal counts, scoped annotations, family/media dispatch,
canonical integrity failure, recovery and visualizer refresh. No production
writes, inference, model downloads, profiling, backup work or corpus traversal.

### E2.2 — Bird repair and local workflow completion

Authorized exact-resource comparison established a formatting-only discrepancy,
not a selection or review field change: Bird's JSON lacked its trailing newline.
Re-serializing its unchanged parsed content with the original two-space indentation
and newline reproduced the committed SHA-256 exactly. Restored those bytes under
the existing authorized ResourceStore transaction/lock using the atomic text helper.
No registry checksum/revision was replaced; no fields, PNGs, source silhouette or
retained run artifacts changed. The suspected earlier selection edit cannot be
attributed conclusively, but no semantic discrepancy remains.

Executed only `crossing index illustration --media movie --kind engravings`:
**2 indexed**, **0.118 seconds** wall time including CLI startup. Both exact
canonical relationships resolve at revision 1: Companeros/bird and The Outlaw
Josey Wales/cowboy hat. Project's engraving-only index-backed statistics report
ready, count 2 (animals 1, wearing 1). No silhouette or corpus-statistics rebuild.

Operator terminology is Link/Linked/Derived: local commands expose `--link`,
`link-run` and `--expected-link-revision`; previous publication spellings remain
compatible and internal canonical publication infrastructure is unchanged.
Illustration shows Linked state and Derived navigation in the existing controls.

Single-item local generation now accepts `--verbose`. Single and batch CLI streams
include evidence, model loading, repair/engrave stage starts and real Qwen
step-end counts, alpha, validation and link/retain stages. Existing subprocess
workers share the streaming mechanism; existing GUI buttons consume these
messages, including combined diagnostic output on failure. No new threading,
progress component, prompts, model settings or alpha algorithm.

The existing per-instance engraving index updater is reused for silhouette
Best mark/unmark. Ready indexes remain ready and Best filtering changes
incrementally; previously stale evidence stays stale. Missing/incompatible
silhouette indexes are invalidated only, never implicitly rebuilt. Canonical
instance resolution and the existing composite filter index bound row maintenance;
count maintenance applies the row delta instead of counting the whole table.
Existing journal recovery retains the selection-only intent after interruption.

Verification: **108 focused fixtures passed** (525 deselected), covering actual
step callbacks without inference, verbose CLI and link compatibility, streamed
GUI progress/errors, incremental Best filters and recovery. Syntax checks for
10 affected Python files and patch whitespace checks passed. E2.2's net
implementation delta is +70 lines; cumulative uncommitted E2–E2.2 implementation
is +449/-238 lines versus HEAD, excluding tests/documentation. No production
inference, selection changes, model downloads, extraction, backup operation or
automatic commit.

### E3.2 — Minimal engraving finishing

The operator approved E3.1's detached-island cleanup. Local alpha post-processing
now uses eight-neighbour connectivity and an inclusive 16-pixel working cutoff,
configurable through `alpha.max_island_area` in the existing JSON config overlay;
zero disables it. All largest components (including ties), diagonal attachments,
larger detached parts and every retained RGBA pixel are preserved. Only removed
islands' alpha changes. The cutoff is resolution-dependent, not a semantic rule.
Applied threshold and removed-pixel count are recorded in the existing
postprocess stage in retained-run and canonical generation metadata.

A separate session-only fringe study used just Bird, cowboy hat and their exact
retained raw engravings. Unchanged raw extraction reproduced both canonical RGBA
images exactly. One-layer exterior brightness cutoffs left broken light rims;
boundary-only white-matte removal was more promising and preserved each
white-background composite exactly, with byte-identical nonboundary interiors.
It alters boundary RGB/alpha and assumes light edge pixels are a white matte,
so it remains experimental pending operator approval. Four-background composites,
magnified feathers/claws/contours and exact difference masks were produced.
No fringe algorithm was integrated; canonical assets, registry and indexes were
unchanged. No inference, model changes, additional dependencies or commit.

Verification: **50 focused tests passed**, with 12 subtests, covering deterministic
local layers, disabled cleanup, tiny main objects/ties, islands, diagonal
attachments, larger detached parts, exact retained RGBA and canonical provenance
through stubbed generation. Python syntax and patch whitespace checks passed.

### E3.3 — Boundary white-matte removal integrated

The operator approved E3.2's boundary-unmatting candidate, completing the initial
alpha-finishing research. Local Qwen now runs exterior extraction, the approved
detached-island cleanup, then one single-layer exterior white-matte removal.
`alpha.boundary_unmatting` defaults to true in the existing configuration and
can be disabled independently; `alpha.max_island_area` remains 16 (zero disables
island cleanup). No brightness-threshold candidate was integrated.

The implementation reuses E3.2's four-connected transparent exterior labels,
eight-neighbour visible boundary and channel-aware unmatting. It applies once:
nonboundary RGBA, opaque interiors, enclosed openings and pure-black contour
pixels are preserved. Quantizing the white composite before unmatting extends
the operation to partial alpha while keeping white-background compositing
pixel-exact. Original RGB nuances are not forced to greyscale. Existing generation
provenance records enabled state, boundary/changed/newly-transparent pixel counts
and resulting partially transparent boundary pixels.

Verification: **56 focused tests passed**, with 23 subtests, including combined
finishing order, fine/diagonal attachments, opaque interiors, independent
disabling, colour nuances and white-composite equality across all alpha levels.
Temporary canonical fixtures verify retained and canonical provenance.
The implementation also matches both retained E3.2 candidate RGBA images exactly;
no fringe investigation or generation was repeated. Syntax and whitespace checks
passed. No production reads or writes, inference, registry/index work, new
dependencies, services, controls or automatic commit.

### E3.4 — Reprocess retained local engravings without inference

`engraving reprocess --source ENGRAVING_JSON` (or the existing instance-ID/mode
selectors) now authenticates the currently linked local run and its retained raw
engraving. It calls the existing alpha finishing pipeline and final validator,
then retains a new immutable local run. `--link` replaces the current link using
the loaded revision CAS and existing incremental index maintenance. E4.4b removes
the separate public approval flag for these ordinary operations while preserving
internal writer approval; current alpha/validation settings accept the
existing `--config` overlay. Original model provenance, prompts, seed, source
relationships and immutable artifacts are preserved. Reprocessing provenance
records the parent run, raw checksum, finishing settings/counts and validation.
Missing raw data is an explicit failure; rejected results are retained but never
linked. No model initialization or inference path is called.

Shared run-linking now reuses exact run/manifest authentication. Replacement
also preserves an absent Selected marker instead of inadvertently inheriting
the source silhouette's Best marker. Ready engraving indexes update only the
affected instance; linked counts do not increase and unlinked runs do not alter
the browser index. CLI documentation includes exact Bird and cowboy-hat recipes.

Verification: **54 focused tests passed**, with 23 subtests, covering reprocessing,
alpha/config contracts, existing local/OpenAI linking and interrupted-run
recovery. Reprocessing fixtures cover both retained evidence-mask names, both
source selectors, selected/unselected links, once-only finishing/validation,
repeatability (including reprocessing a replacement), no model/evidence assembly,
unchanged raw and original runs, disabled finishing, missing/corrupt raw,
rejected validation, CAS/approval/source guards and incremental index/counts.
Syntax and whitespace checks passed. No production access or modifications,
inference, model downloads, corpus traversal, full index rebuild or commit.

### E3.4b — Project statistics dependency scope

Project's cached Shots/shot-type column now checks committed annotation JSON and
annotated-media membership independently of aggregate statistics freshness.
Vocabulary consumes its independently validated persisted index and indexed count,
even without aggregate statistics. Silhouette and engraving index consumption is
unchanged. Full corpus-statistics freshness retains its broader dependencies.

Explicit statistics publication records named evidence alongside the existing
fingerprint, preserving the existing fingerprint byte order and schema. The same
comparison supplies `index stats --verbose`, stale `--json` output and the existing
Project stale-label tooltip. Older aggregate snapshots report unavailable
historical component values rather than fabricated differences; their Shots
checks conservatively use the saved broader annotation token until an explicit
refresh. No automatic refresh or new invalidation mechanism is introduced.

The engineering guide now distinguishes content revision from count revision.
Verification: **68 focused tests passed**, covering unrelated Illustration and
unchanged vocabulary rebuilds, actual linked engraving replacement, annotation
and embedding dependency separation, stale vocabulary, older snapshots and
shared verbose/JSON/tooltip diagnostics. Syntax and whitespace checks passed.
Temporary canonical fixtures only; no production inspection, index rebuilding,
statistics refresh, inference or commit.

### E4.1 — Fluid Illustration item navigation

**Complete, operator-verified and closed (2026-12-09).**

Item selection previously called the full Generate Marked count path: one
Best-set query/materialization, canonical resolution of every matching silhouette,
and one engraving-status sidecar read per Best item plus another for the selected
record. This happened on both source tabs. Annotation loaded even when collapsed;
double-click repeated the preceding selection callback.

Selection now consumes existing page records/cells. The existing bounded,
cancellable relationship worker supplies both Derived and Engrave/Linked controls;
no separate selected-item status read remains. Batch totals refresh only at
relevant reload/edit/generation/removal boundaries, not selection or engraving
Selected edits. Collapsed Annotation is lazy through the existing section signal;
expanded Annotation retains one authenticated source read/parse. Its redundant
preliminary path resolution is removed. Double-click activates without re-emitting
an unchanged selection. No new cache, worker, debounce or loading framework.

Temporary three-Best instrumentation measured per-selection Best materializations
**1 -> 0**, engraving-status reads **4 -> 0**, and bounded relationship requests
**1 -> 1**. Annotation loads remain **1 -> 1** while expanded, **1 -> 0** collapsed.
For N Best items, the eliminated materialization previously resolved N canonical
silhouettes; these counts describe the source path, not production profiling.

Verification: **23 focused tests passed**, including 43 successive mouse/auto-repeat
selection events on each tab, unchanged bounded page loading, lazy/current and
authenticated annotations, superseded relationship results, canonical Best/Selected,
Shotlist/Segmentation targets, local-generation dispatch and count-refresh events.
Syntax and whitespace checks passed. Implementation **+42/-32** lines; no production
access, index rebuild, generation, new infrastructure or commit. Operator GUI
navigation and interaction checks passed; no further profiling or testing requested.

### E4.2 — Illustration Marked and Selected filtering

**Complete, operator-verified and closed (2026-12-09), including Marked
terminology and pending-generation filtering.**

The existing indexed `human_best` page predicate now drives a Selection dropdown
at the top of each Illustration inspector: All / Marked / Unmarked for silhouettes,
All / Selected / Unselected for engravings. Ordinary launch is unrestricted.
The same predicate extends existing facet queries, including all-media queries;
scope, title, field, letter, vocabulary, mode and sorting remain composable.
Browsing does not enumerate resource JSON to discover markers. Explicit batch
action queries keep their own scope rather than inheriting the browse filter.

Canonical marker publication and incremental per-instance index maintenance are
unchanged. An item leaving the active filter triggers bounded current-page
queries, not catalog reload or index reconstruction. Unchanged cells/thumbnails
are retained; the next item fills the vacant place. Selection follows the next
item, falls back to the preceding item at the end, and clears honestly for an
empty collection. Negative filters behave symmetrically. Exact navigation clears
Selection so an explicitly requested record is not hidden.

Keyword counts reuse the existing cancellable facet worker and bounded combo
population without rebuilding the page. Active zero-match vocabulary filters
remain explicit. No new cache, worker, selection storage, index family or
generation path is introduced. E4.1's arrow/mouse selection path is unchanged.

Verification: **62 focused tests passed** using temporary SQL and canonical
publication fixtures. Coverage includes both source tabs, positive/negative/all
selection, combined filters and media scopes, counts, pagination, incremental
mark/unmark, retained cells, page refill, end/empty continuity, failed edits,
exact destinations and E4.1 navigation regressions. Syntax and whitespace checks
passed. Task-only implementation **+140/-5** lines, excluding the existing E4.1
worktree changes. No production access, production index rebuild, generation or commit.
Operator GUI filtering and curation-continuity checks passed.

#### Additional terminology and pending-generation filtering

Illustration uses Mark/Unmark for silhouette generation intentions and
Select/Deselect for engraving curation, without renaming persisted `human_best`
or migrating data. The independent silhouette All States / Engraved / Not
Engraved filter uses linked `frame` publications, matching default generation;
Marked + Not Engraved is the pending collection.

State filtering, facets and pending counts query existing indexed canonical
resource locations by stable instance and mode. No new index columns, revision
mechanisms or index rebuilds are required. Counts consume no resource payloads;
ready-index batch selection uses the same predicate. Explicit generation retains
its existing canonical discovery when a browse index is unavailable, rather than
adding an index-readiness gate. Failed attempts and unlinked runs remain pending.

Generate Marked covers all titles/categories within its media scope, not the
current browse filters; All Media dispatches both media types with one shared model.
Running countdowns retain their original scope. Individual item navigation does
not trigger a recount. Existing generation/removal callbacks reconcile an active
state-filtered page, and hidden-tab refreshes cannot replace the active inspector.
Explicit single-item regeneration remains unchanged. No production generation,
automatic marking, production index rebuilding or commit.

Verification: **82 focused tests passed**, covering mode-specific linked states,
independent marking/state/vocabulary filters, payload-free counts, unlinked and
failed attempts, actual movie/gameplay batch targets, limits, link removal without
silhouette-index invalidation, completion refreshes, hidden-tab inspector safety
and E4.1/E4.2 navigation/curation regressions. Temporary fixtures and model stubs
only during implementation; operator GUI marking, combined filtering and pending
count checks subsequently passed.

### E4.3 — Illustration zoom interaction parity

**Complete, operator-verified and closed (2026-12-09).**

Both source tabs reuse `ZoomManager`, Catalog's window/browser keyboard
delegation, zoom increments/limits and preference persistence, plus Mosaic's
`request_reflow` integration. Existing Tools sections provide Zoom + / Zoom -;
Ctrl+Plus, Ctrl+Equals, Ctrl+Minus, Ctrl+0 and Ctrl+wheel affect only the active
browser. The existing browser event filter handles wheel input over the
viewport, grid and cells; no new dispatcher, filter framework or worker.

Zoom resizes retained `ThumbnailCell` widgets from their loaded image, with
Catalog's maximum-size decode through the existing `ThumbnailLoader`.
Page capacity remains based on the unzoomed viewport capacity so zoom cannot
change record offsets or request another page. Selection stays visible, and
arrow/Enter curation uses the existing navigation and incremental update paths.
Other shared-browser callers have not opted into zoom and retain their behavior.

Per zoom operation, fixture assertions establish **zero** page queries,
resource-path resolutions, thumbnail reloads, cell rebuilds, pending recounts
or selection/Inspector callbacks. This is operation-count evidence, not a
production timing measurement. No production operations, rebuilds or commit.

Verification: **101 focused tests passed**, including 11 new zoom cases
covering both tabs, real keyboard focus/shortcuts, buttons, wheel targets,
ordinary scrolling, limits, preferences, retained images/selection/filters,
bounded page queries and Enter-driven filtered curation. Existing E4.1/E4.2
and Catalog zoom regressions pass. Syntax and whitespace checks pass.
Task-only implementation delta: **+120 / -8**, excluding tests and documentation.
Implementation verification used offscreen temporary fixtures. The operator
subsequently confirmed all eleven GUI checks across E4.1-E4.3, including navigation,
marking, combined filtering, pending counts, curation continuity and zoom in both
tabs. These assignments are closed; resume E4 artistic engraving production.

### E4.4b — Engraving evidence terminology and ordinary CLI

Local generation and batches now expose `--evidence contextual|silhouette`
through the existing config overlay: contextual maps to `use_source_frame=true`
and canonical `frame`; silhouette maps to false and canonical `isolated`.
Explicit CLI evidence wins over config; omission preserves config, whose existing
default is contextual. No resources, paths or provenance are renamed.

The subject is the extracted object, evidence may include its cinematic frame,
and the output remains an isolated catalogue engraving with opaque white
interior and transparent exterior. The successful Bird/Cowboy Hat baseline,
prompts, model/backend/seed/steps, repair/engrave routing and E3 alpha finishing
are unchanged. Illustration's generation subprocesses explicitly request
contextual evidence, retaining coherence with frame-scoped state filtering and
pending counts. Silhouette-only CLI batches retain isolated-mode pending selection.

Local generation, local batches, reprocessing and explicit run linking now
authorize the existing canonical writers internally. Their redundant public
approval option is removed, including GUI dispatch and current recipes.
Human review's explicit approval/revision requirements and destructive/
exceptional safeguards are unchanged, as are validation, resource identities,
revision CAS, locking, transactions, recovery and incremental index maintenance.
No new authorization mechanism is introduced.

The production command is `crossing engraving batch --verbose --notify
--link`; explicit contextual and silhouette variants are documented in
[engraving commands](commands.md#local-qwen-operator-commands). Existing pending
selection skips linked modes, leaves failures and unlinked runs pending, and
supports rerunning an interrupted batch. Existing verbose/inference-step and
Discord completion implementations are reused without modification.

**Future artistic research only:** the current contextual pipeline supplies the
cinematic frame during repair; engraving receives only the repaired object.
Investigate a direct frame reference during final engraving for fidelity,
materials/textures, fine details and quality in a separate experiment. It is not
implemented here.

Verification: **112 focused tests passed**, covering config precedence, default/
explicit evidence, canonical identities, ordinary generation/link/reprocess,
internal approval rejection, source/raw and revision guards, mode-specific pending
selection, linked-item skipping, existing reporting dispatch and E4.1-E4.3 GUI
regressions. Fake models and temporary canonical fixtures only; no real inference
or Discord messages. Syntax and whitespace checks passed.
An additional broader selection passed 402 tests and exposed one pre-existing
CLI help-order test failure: its command-list assertion omits the `publish-run`
alias. The same assertion fails on unchanged HEAD; E4.4c below resolves the help
listing while retaining the assertion unchanged.
Implementation **+15 / -7** lines; tests **+122 / -18**, excluding documentation.
No production operations, model initialization/downloads, resource migration or
automatic commit. Production batch launch remains the operator's next action.

### E4.4c — Local-first engraving CLI

Implemented; operator batch launch remains pending. Public `generate` and `batch`
now default to the existing local Qwen handlers. Explicit `--provider local` is
equivalent; explicit `--provider openai` selects the already implemented remote
single-item or batch handler. Provider-incompatible arguments are rejected before
project access. Local failures never fall back to remote processing.
Four public generation entry points consolidate to two operation names; each
still dispatches to exactly one existing provider handler (source-established,
not a runtime measurement).

The redundant `local-generate` and `local-batch` commands are retired without
aliases; maintained callers and recipes use the simplified names. No established
external dependency was found in maintained callers. `local-download`, `reprocess`,
`link-run` and its documented `publish-run` compatibility alias remain. Sorted
subcommand help lists aliases as separate entries, fixing the existing alias-help
failure without weakening its test.

Production commands:

```sh
crossing engraving batch --verbose --notify --link
crossing engraving batch --media movie --evidence contextual --verbose --notify --link
crossing engraving batch --media movie --evidence silhouette --verbose --notify --link
```

Illustration dispatches `generate`/`batch` with explicit contextual evidence,
preserving frame-scoped pending counts, filtering and canonical relationships.
Config precedence, mode-specific pending selection, internal writer authorization,
integrity/transaction/recovery contracts, model settings, prompts, evidence routing,
alpha finishing and existing verbose/Discord implementations are unchanged.
Local-first artistic computation is now an explicit permanent engineering
convention; operation, provider, model and evidence remain independent concepts.
No new provider framework or remote functionality is introduced.

Verification: **432 focused tests passed**, including the complete CLI suite,
unchanged alphabetical alias-help assertion, default/explicit provider dispatch,
unsupported options before resource access, no remote fallback on local failure,
configuration precedence, canonical local/OpenAI fixture publication and linking,
pending-only selection, linked-item skipping, existing progress/Discord dispatch,
Illustration dispatch and E4.1-E4.3 regressions. Syntax and whitespace checks passed.
An expanded check also exposed two unchanged registry-less fixtures in
`test_engraving_openai.py`: their missing-key/missing-PNG expectations fail earlier
at canonical registry admission. Those unrelated fixtures and generation services
are unchanged. All provider integration tests use temporary canonical projects,
fake models/API responses and mocked notifications; no real inference, API calls,
Discord messages, production operations, corpus traversal or commit.

Implementation **+52 / -132** lines, excluding tests and documentation and measured
against the E4.4c starting worktree (not the earlier E4.4b/V10 changes).

### E5 — Engraving-oriented intermediate preparation

Preflight verified 2026-12-12 for the ten artist-specified A01-A05/B01-B05
identities; none substituted. All have authenticated published local `frame`
runs with Qwen-Image-Edit-2511/Q8, contextual evidence, 1024-square working
canvas, seed 42, repair 40 steps/true CFG 7 and engraving 40 steps/true CFG 4.
Exact original frames, silhouette inputs, working subject/mask pixels and resolved
engraving prompts reproduce the retained E4 evidence. B03's canonical label is
rifle but its retained images depict the requested revolver; B05 is labelled
lantern. These metadata differences do not change the selected identities.

The existing JSON configuration now accepts an optional run-local
`repair.prompt_template`, resolved through existing templating and retained
provenance. Omission preserves normal project/default prompt loading. This
enables E5-A/B/C without editing production prompts or introducing modes or another
pipeline. Engraving/negative prompts, evidence routing, model settings, alpha
finishing and canonical writer contracts are unchanged. Six A03/B05 smoke
conditions must verify the protocol before the remaining twenty-four proceed;
all runs are explicitly unlinked.

Manifest, exact prompts/configs, immutable E4 evidence copies, execution script
and report are under `outputs/experiments/e5-20261212/` in the configured project.
The script uses existing canonical generation and retained-run transactions,
shared local model and completion notifier. It records attempts and validation,
checks original E4 resource hashes/revisions/links, and renders ten four-row
comparison sheets plus pilot intermediate/final white/grey overview sheets.
No E4 regeneration, linking, curation changes or automatic winner selection.

Focused verification: **16 tests passed**, including run-local template precedence,
unchanged engraving/evidence/settings and canonical local generation fixtures.
An initial test invocation aborted natively because offscreen Qt was omitted;
the corrected offscreen invocation passed. Syntax and whitespace checks passed.
GPU bake-off completed: **30/30** new unlinked runs, six smoke conditions verified
before the remaining twenty-four, zero execution failures/retries. All thirty
retained runs and artifact manifests authenticated; all original E4 publication
revisions, links, curatorial/resource files and retained evidence hashes remain
unchanged. Existing automatic gates report 27 `needs_review` and 3 `rejected`:
A01/A and A01/C disconnected-mark counts (48/23, maximum 12), B04/B silhouette
IoU 0.151946. These are diagnostics, not artistic acceptance or rankings.

Measured campaign execution: **3 h 28 min 46 s**, excluding later rendering and
inspection; per-run processing 412.28-426.56 seconds, median 416.88 seconds,
peak allocated VRAM 21.79 GiB. Sixteen full-resolution sheets are available
(ten individual, two intermediate overviews, four white/grey final overviews),
alongside the completed report, exact prompts/configs, results and verification.

Initial visual observations are recorded separately from measurements/hypotheses:
B03/B-C and B05 show local tonal/monochrome improvements, but source-specific
material/morphology changes and substantial A03/A04 graphic regressions prevent
any automatic production recommendation. B04 variants rotate the source pose.
Recorded kernel differs from E4 (-44 to -48); recorded Python/Torch/CUDA/GPU match.
No winner selected, production configuration or published resources changed,
index rebuilding, visualizer changes or E6 work. E5 execution/deliverables are
complete. The operator's subsequent artistic review found no sufficiently
consistent improvement over E4; no variant becomes the production default.
No automatic commit.

### E6 — Non-generative photometric preparation

**Phase 2 complete; stopped for artistic review.**
Reused authenticated E4 `01-repair.png` for exact A03/A04/B02/B05 identities
from the verified E5 manifest. Created sixteen fixed-canvas 1024-square RGB
preparations: byte-identical P0; Pillow continuous-tone grayscale P1; P2 with a
shared subject-sampled, capped global gamma lift; P3 with one gentle bilateral
pass blended 50% with P2. No prompt, reconstruction, engraving, production
configuration or visualizer changes; no new dependencies or permanent framework.

Subject sampling excludes estimated near-white background and is retained for
inspection, never applied as an image/alpha mask. Target median is 0.45 and
minimum gamma 0.65; resolved exponents are 0.65/0.65/0.919479/0.890325.
Median luma changes 29→62, 12→35, 107→115 and 104→115 respectively.
Bilateral parameters are diameter 5, range sigma 12 and spatial sigma 2 pixels.
All parameters are shared, independently configurable and recorded; none were
tuned against individual artistic results.

Results, exact parameters, per-condition provenance/measurements, full-resolution
four-by-four overview with cinematic/E4 context, preview and report are under
`outputs/experiments/e6-20261212/`. Visual review finds retained main ornament and
construction, expected loss of colour-only distinctions and slight softening of
fine texture; dark objects remain dark under the intervention cap. This does not
establish improved engraving quality or a winning condition.

Verification: **12 focused tests passed**; all sixteen saved conditions recompute
pixel-exactly, P0 files are byte-identical, and protected E4/E5 hashes and E4
links/revisions remain unchanged. CPU preparation/authentication/rendering took
3.44 seconds, excluding later verification/inspection. No GPU/model
initialization, generation, canonical publication, index rebuild, E7/E8 work or
commit during Phase 1. The operator approved all sixteen preparations without
stronger attenuation or smoothing on 2026-12-12.

Phase 2 freezes their exact bytes, parameters and provenance, and authenticates
the sixteen existing E4/E5 runs for these four identities. A bounded experimental
driver calls the existing engraving, alpha and validation stages and canonical
immutable-run writer directly; it never calls reconstruction or links a result.
The complete E4 configuration and resolved engraving prompts remain unchanged;
the explicit execution record distinguishes skipped reconstruction from the
retained baseline's enabled repair configuration. P0 is regenerated for each
object as a current-environment control, not replaced by the historical E4 final.
Preparation/execution fixture verification: **17 focused tests passed**. Phase 2
outputs are isolated under the experiment's `phase2/`. All **16/16** engraving-only
runs completed, authenticated and retained unlinked; zero execution failures,
retries or automatic rejections. All automatic verdicts remain `needs_review`.
Measured campaign wall time is **42 min 46 s**, excluding later rendering,
verification and reporting; median engraving time 158.04 seconds, peak allocated
VRAM 21.35 GiB.

All four regenerated P0 raw engravings and alpha-finished images are
**byte-identical to retained E4**, despite the recorded kernel difference.
Prepared inputs/parameters, original selected-object E4/E5 runs, protected
resource/curatorial files and E4 links/revisions remain unchanged. Four individual
comparison sheets and white/neutral-grey collection overviews, with all previews,
are complete alongside the report, exact prompts/configs, validation, timing,
source/software provenance and independent verification.

Visual observations are separated from measurements and hypotheses: A03 retains
constructive hatching; A04 P1 changes the head/ear silhouette and tack; B02 still
shows patterned black areas and soft grey shading rather than consistent
constructive hatching; B05 loses unwanted blue but not its patterned graphic
treatment. No winning condition is selected. No reconstruction, production
default changes, resource linking, index rebuild, E7/E8 work or automatic commit.

### Bounded unlinked pilot — durable selection and restart (2026-12-23)

Implemented explicit local batch manifests under `outputs/`, freezing ordered
canonical identities, mode, configuration, input/prompt provenance and selected
model/implementation hashes. Resume authenticates recorded immutable artifacts,
skips completed needs-review/rejected runs and retries only failed/incomplete
items with new ordinals. Prepared retention uses existing registry recovery;
owned interrupted reservations are abandoned, never recycled. Removed the
existence-only cache branch after fresh reservation: it did not provide safe
completed unlinked reuse. Atomic attempt/stage/error/timing records now survive
partial failure and cover early startup. No second resource registry or changed
publication semantics. See [pilot/restart commands](commands.md#bounded-local-pilots-and-restart).

Cheap explicit preflight reports host CUDA, local model/config and free storage
without loading weights. Execution separately hashes selected components once
per invocation. Existing Discord delivery is recorded and failure surfaced,
including requested startup-failure notification; transport errors redact
webhook-sensitive details. Review JSON connects source/frame, canonical result,
run identity, automatic findings and pending human decisions.

Verification: **22 focused batch/readiness tests passed**, plus **86 existing
engraving tests and 23 subtests**. The broader related run passed 424 tests and
23 subtests with two unrelated failures (retired extraction identity expectation,
Mosaic worker-start expectation), reproduced from unchanged HEAD test cases.
Syntax/whitespace checks passed. Temporary projects and fake models cover
interruption/recovery, retry, partial/early failures, changed artifacts/prompts/
model/config, publication preservation, preflight and notification failures.

Actual host CUDA was available on the RTX PRO 4500 Blackwell; approximately
36 GB free (98% filesystem usage). A fixed four-item, default two-stage **unlinked**
pilot completed in **1709.54 seconds**, zero execution failures/retries and
**four automatic rejections**. Repair took 254–273 seconds/item and engraving
158–160 seconds/item; peak allocated VRAM 21.78 GiB. One boot failed silhouette
agreement; the lantern, clock and second boot exceeded disconnected-ink counts.
An actual resume authenticated **reused=4, converted=0** in 19.62 seconds without
inference or new attempts. Discord completion delivery verified.

Manifest, execution/resume logs, contextual review sheet, verification and report:
`outputs/engravings/pilots/pilot-20261223/`. All eight prior/new selected runs
authenticate; 1552 E4–E8 file hashes and four selected publication rows remain
unchanged. All human decisions remain pending. No links, selections, Book
references, defaults, indexes or E4–E8 artifacts changed. No larger campaign or
automatic commit; artistic production readiness is **not** established.

### E9 — Flowing-line recipe in the maintained local workflow

**Implemented; two-object check complete; artistic review pending. Nothing linked.**
The accepted boot-lace experiment differed from the maintained path in five ways:
a style reference as Picture 2, a separate engraving canvas, a source-frame crop,
engrave-stage templates and object-specific wording. These are now optional
`--config` keys; defaults are unchanged. Added exact `--instance-id` batches,
`--preparation-run`, `reprocess --run-number` and per-item review sheets. See
[recipe workflow](commands.md#recipe-workflow-film-evidence-to-flowing-line-engraving).

The CLI reproduced the accepted boot raw and finished images pixel for pixel. A
wear instruction recovered part of the fraying but invented marks on the toe tip.
A saddle kept its form and tooling; general wording that named cracks caused
invented cracks, and was corrected at preparation stage only. Report:
`outputs/engravings/pilots/workflow-check-20261223/report.md` in the project.

Operator decision: boot run 8 is the reference; hidden structure is completed, not
omitted. Added a canvas margin for completion, refitting before engraving,
`--instance-file`, `--max-hours`, `--min-free-gib`, safe stops and an HTML review
index with completed areas marked. Real three-object checks (boot, saddle, horse)
finished without failures. The boot has a full sole, heel and modest fraying. Open:
the saddle's tooling is still smoothed away in engraving; the horse gained a ground
shadow, addressed by animal-only wording in `flowing-line-v5.json` that has **not**
been tested with real inference; enclosed openings stay opaque; one seed.
The long batch is run by the operator and has not been started. Status:
`outputs/engravings/batches/overnight-v5/status.md` in the project.

### E10 — Corrections from the 51-object review

**Implemented; one real diagnostic (horse); the 51-object rerun is the operator's and has not been started.**
The v5 batch finished 51 of 59. Black masses and most ground shadows appeared in the
engraving step; some darkness and small shadows came from the preparation. Two
lanterns took the shape of the style reference. Added optional `shadow_lift`, `ink_levels`, `clip_to_object`,
canvas-edge and backdrop cleanup, and `flowing-line-v6.json`. The horse lost its
ground shadow, tint and solid blacks, but its average darkness did not fall. Gun and
machine wording is untested. An accordion engraved from its old preparation, with the
operator's chosen target as reference, stayed too dark and gained an invented strip;
a new evenly lit preparation is the next thing to test
(`outputs/engravings/batches/accordion-target-20261224/report.md`). That new
preparation was tried and stayed glossy. A non-generative matte preview and
`repair.preparation_images` now exist; its one engraving awaits operator review
(`outputs/engravings/batches/accordion-matte-20261224/report.md`). Report: `outputs/engravings/batches/overnight-v6/report.md`.

### E11 — Staged local engraving workflow

Extract now retains bounded same-shot and adjacent-shot frame evidence and the
review page displays it. Only configured same-shot views can enter model
reconstruction; the actual ordered model inputs are recorded. Segment retains
a reference-guided mask proposal for review without applying it. This proposal
is not a solved general shadow-removal method: the boot test retains shadow,
and reference shape drift can erase real parts. The ordinary mask is unchanged.

**Implemented and CPU-tested; no staged run has used the real model yet.**
Extract, Reconstruct, Clean Reconstruction, Reference, Engrave, Clean Engraving, Segment
and Create Transparency run separately or as a range, each into a new unlinked run
(`services/engraving_local_workflow.py`). `batch --staged` resumes after the last
finished stage. `engraving review` shows all stages of a run and records decisions.
Replaying the non-model stages on 54 retained runs gave identical References and
visibly identical results. Accordion local run 13 stays the comparison control.

Open quality work: projected shadows in a reconstruction, shadows touching the object,
enclosed openings, and reflections in the Reference are still found by eye and corrected
by hand. See the [staged workflow](commands.md#staged-workflow-inspect-and-rerun-each-stage).

### E7 — Constructive engraving and historical visual conditioning

**Phase 1 complete; final E7-S/E7-H references await artistic approval. No GPU execution.**
The operator's E6 review confirmed successful colour removal without the
systematic E5 regressions; the decorative lamps still lack convincing
constructive engraving. E7 investigates graphic autonomy without morphological
autonomy, not further reconstruction or stronger photometric preparation.

Authenticated only the A03 boot and B02 lantern E6-P2 canonical runs and froze
their exact prepared inputs and existing engravings as G0. Five proposed
historical references cover organic, mechanical, animal, textural and optical
description: Scientific American Supplement (1892), Jardine/Lizars (1843),
Dillmont (catalogue-dated 1890) and Ganot/Atkinson (1893). Original scans,
publication/rights evidence, candidate decisions, exact crops, deterministic
paper normalization, cleaned masters and full-size/preview review sheets are
retained under `outputs/experiments/e7-20261212/`. The same five masters form a
captionless shared plate and the independent-image organization. No optional
mineral reference is proposed. At the first artistic review the operator
approved the other references but requested removal of the engine's ground
shadow and stronger preservation of the fish's drawing marks. The revised
engine removes only a recorded external-ground polygon; all other engine pixels
remain exact. Fish paper estimation now samples blank border strips rather than
mistaking dense interior drawing for paper, and bypasses the highlight lift.
The same central muscle region's median luma changes 217→173 versus the first
proposal; this is a photometric measurement, not an aesthetic score. The three
other references remain byte-identical. Earlier revisions are retained; revised
animal-reference approval and the G3 decision remain pending. The operator later
rejected all four shortlisted rhinoceros illustrations and relaxed the species
constraint, not the graphic criteria. The subsequent crayfish/horse shortlist
is retained under `outputs/experiments/e7-20261212/animal-shortlist-20261213/`;
the crayfish was rejected for insufficient resolution. The operator selected
two final Animal alternatives: Figuier's **Ovula oviformis** shell (1868, page
422, figure 253) and Pettigrew's whole-horse superficial musculature (1874,
page 30, figure 9). The shell uses an authentic native 500-ppi London-edition
JP2, not the supplied watermarked stock derivative or enlarged UW extraction.
The horse's recorded ground exclusion preserves all four hooves; native-pixel
guards corrected clipping found in a draft mask. Conservative paper cleaning,
original archival files, exact operations, rights/provenance, two captionless
plates, independent-image organizations and a native-stroke comparison sheet
are retained under `outputs/experiments/e7-20261212/reference-preparation-20261213/`.
E7-S uses Shell and E7-H uses Horse; their four other masters and plate cells
remain identical. The complete fish-based palette remains immutable. A04-only
improvements with the horse reference must not be interpreted as general
stylistic improvement. The reserve shell is omitted per operator clarification;
neither final prepared palette nor any GPU campaign is yet approved.

Installed-source preflight confirms ordered multi-image support in the existing
model interface, target-first numbering, independent approximately 384-square
vision and 1024-square VAE budgets, and the necessity of retaining explicit
1024-square output dimensions. Fish-based G1/G2/G3 image sequence counts are
8192/12248/28636, excluding text/VL embeddings, not measured memory or runtime
multipliers. Six-input G3 is API-supported but GPU feasibility remains
unqualified; no hard 2511 image-count cap or style-only isolation was found.
The predecessor's optimal 1–3 guidance is not treated as a hard current limit.
Approval must distinguish a bounded G3 trial from omission. The final E7-S/H
static G3 counts are 28600/28556; these do not qualify GPU feasibility.

Original/first-revision verification: syntax checks and **7 focused CPU tests passed**; five masters and
the plate reproduce pixel-exactly; two E6 runs reauthenticated, 83 protected
files and 16 existing pilot registry rows unchanged. Revised/conditioned prompts
and unchanged baseline settings are retained as an **unexecuted** proposal.
No application source changes, dependencies, inference, reconstruction,
publication/linking, production defaults, E8 or automatic commit. Stop for
artistic review before any engraving campaign. Final S/H preparation also
passes the seven CPU tests; 68 fish-baseline/configuration hashes, eight shared
master copies and four shared plate cells are unchanged, with 5208 guarded
lower-leg ink pixels and four hoof interiors preserved. Subsequent campaign
completion uses the existing CLI `--notification` or Discord helper only after
generation, comparison rendering and verification; delivery must be checked.

### E4.5 — Illustration inspector section ordering

Moved the existing Tools section above Info and Annotation in the shared
inspector assembly for both tabs. Silhouettes retains Selection, Engraving state,
Filter and Sort above Tools; Engravings retains its applicable Selection, Filter
and Mode sections. No sections or controls are recreated or added. Expansion
preferences, styling, dimensions, signals, filtering, navigation, zoom and
generation dispatch are unchanged.

Verification: **88 tests passed** in the Illustration fast-loading suite,
including two new exact section-order checks. Three unrelated annotation/initial
filter-query assertions also fail with the unchanged HEAD inspector assembly;
they are left unchanged. Syntax and whitespace checks passed. Offscreen temporary
fixtures only; no production operations or commit. Operator GUI confirmation
is pending.

### V10 — Preserve Project display on activation

Implemented; operator GUI confirmation pending. Project's `showEvent` and
`ActivationChange` handler both forced the existing full column worker, clearing
all six column displays to loading before re-reading the live/cached tiers.
First show now uses the existing initial-load guard, and the activation refresh
handler is removed. Repeated F1, mouse activation, focus and hide/show preserve
the current columns, cells and loading state without data reads or workers.

Explicit indexing-completion and project-folder selection refresh paths remain.
They still consume current indexed engraving counts; canonical linking/removal
continues maintaining those indexes. Illustration is a separate process with no
existing resource-change notification to Project. No new notification mechanism
is introduced: external edits become visible on explicit refresh, including
reselecting the current folder through Browse without rebuilding indexes.
The neutral-grey renderer, layout and interaction handlers are unchanged.

Verification: **18 focused tests passed**, covering real F1 events, activation/
focus/show events, retained cells, first-show loading, explicit indexing success/
failure paths, engraving-count refresh and project-folder refresh. Per repeated
activation the regression records zero extra worker starts, data reads and column
updates; the former source path forced one complete reload per eligible event.
Syntax and whitespace checks passed. Implementation **+1 / -8** lines, excluding
tests/documentation. Temporary fixtures and stubbed indexing completions only;
no production operations, index rebuilding or commit.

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
| R4 | Invalid-resource cleanup and historical-remediation retirement | Complete through R4f; current population accepted; do not reopen |
| V3 | Restore fast Mosaic cold startup | V7.2 operator-verified; no production timing |
| V4 | Restore fast Project summary loading | R2b operator-confirmed; hidden launcher-hub work removed in V7 |
| V5 | Palette and Flipbook lazy loading | Implemented in V8 with selected-resource workers and exposed-cell population |
| V7 | Loading consistency and unnecessary computational activity | Implemented with focused fixtures; findings below |
| V7.1 | Explicit Project indexing scopes and thumbnail palette regression | Implemented; no production indexing or cache correction |
| V7.2 | Mosaic vocabulary population regression and optional selection | Operator-verified; measurements below |
| V8 | Palette/Flipbook loading and Mosaic keyboard/startup coherence | Implemented with temporary fixtures; operator GUI confirmation pending |
| V8.1 | Keyboard zoom coherence | Flipbook and Sync window delegation repaired; focused Qt verification below |
| V9 | Hardware activity investigation | Complete; operator measurements show interaction/population CPU work, not sustained idle processing or NVIDIA inference |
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

The bounded V7 activation/population repairs below supersede the earlier deferral.
No production timing or broader startup rewrite is claimed.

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

[R1](archive/migration-retirement-plan.md) separates completed migration execution from
permanent project identity/locking, registry publication/allocation, atomic writes
and interrupted ordinary publication recovery. It inventories whole modules,
embedded branches, CLI/tests and legacy paths with source line estimates.
Historical assignment/exclusion evidence and silhouette remediation are separate.

R2 follows three independently fixture-verifiable steps: detach admission from
receipts/graph journals using existing context/state; narrow vocabulary/summary
freshness to relevant committed source evidence; remove the migration command
family/engine and disentangle legacy callers. R2a is implemented, including explicit
normalization using existing exclusive ownership and atomic control-state writes;
the operator reports the [production procedure](archive/canonical-admission-normalization.md)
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
The [freshness-metadata conversion](archive/index-freshness-refresh.md) is operator-confirmed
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
not the previously identified corpus-wide source authentication. V7 addresses
source-demonstrated activation/population inconsistencies below; no new cache,
worker manager or loading abstraction is introduced.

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

See the [retirement inventory](archive/migration-retirement-plan.md) for retained permanent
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

Source-only [cleanup and code-removal plan](archive/historical-remediation-retirement-plan.md)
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
[retirement inventory](archive/historical-remediation-retirement-plan.md): semantic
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

R2b loading is operator-confirmed above. V7 prevents hidden launcher hubs from
starting unrelated dashboard workers. Existing earlier findings remain context,
not an instruction to repeat the completed audit.

Operator: Shots and Vocabulary columns load more slowly than before migration. Other navigation works. Trace cached corpus statistics and vocabulary readers and repeated admission/freshness work. No automatic rebuild or annotation traversal. Show unavailable/stale states honestly and keep GUI responsive. Compare with fast Illustration summary columns.

### V5 — Palette and Flipbook

Prepared by V7 and implemented in V8 below. No Palette/Flipbook loading or
rendering changes were included in V7 or V7.2.

Operator: F8/F9 slow; Palette can hang. Inspect initialization, selected-title loading, grid creation, thumbnails and any eager work. Defer inactive/unselected work; use bounded workers and incremental or virtualized views. Preserve existing palette/motif semantics and exports. No implicit generation.

### V7 — Loading consistency and bounded compute inspection

Implemented ordinary development only; no production access, profiling, index
rebuild, generation, inference or historical work.

- CLI2: `index illustration --kind {silhouettes,engravings,both}` defaults to
  `both`. Existing `rebuild_all` still shares annotation lookup for both families;
  single-family requests call existing `rebuild_index`. Media selection remains
  independent. Obsolete resource-registry help wording is removed.
- Cloud and Segmentation empty browser canvases now paint only their normal grey
  background. Loading/error/Inspector messages are unchanged.
- Mosaic activation paths are documented in [Mosaic](visualizer-mosaic.md#activation-and-loading-lifecycle).
  Standalone and F4 reach the same window and show-time workers; shared raising
  does not reload. Explicit Project field/type navigation still changes scope.
  Sort/zoom/geometry/section preferences are restored, not invented persisted
  title/field/query preferences. Retained windows preserve their live controls.
- Demonstrated GUI-thread work: vocabulary rows were hidden with layout disabled,
  built in zero-delay batches, then all revealed/laid out at once. V7 changed this
  to visible batches with layout/painting enabled and a positive timer interval.
  **That population change regressed large lists and is reverted by V7.2 below.** Completed
  content is retained; interrupted loads restart on reopen, with stale delivery
  rejected. Mosaic's animation timer pauses while hidden and stops on close.
- F4 without an existing Project creates a hidden launcher hub. Previously its
  constructor started one dashboard worker plus its sweep timer, competing with
  the requested browser. Now a never-shown hub starts **zero** dashboard workers;
  the first actual Project show starts **one**, without restarting on raise.
- Shared SweepBar skips hidden animation/update requests. It paints a two-pixel
  strip at owner-driven intervals (usually 20 ms), not the full browser. Other
  owners' hidden timers may still wake; no new timer-management system is added.

These are source-established mechanisms and fixture behavior, not a measured
attribution of the operator's exact two-second delay. Title metadata/combo work
still runs synchronously; large vocabulary row construction remains GUI work.
Worker JSON reads/merge/sort can compete for CPU/GIL even without inference.

**Compute findings.** The inspected Project/Mosaic/Cloud/Illustration/Palette/
Flipbook opening paths do not call model loaders, CUDA discovery, segmentation,
embedding inference or BEST generation. Project lists local model filenames,
not model weights. Mosaic reads persisted vocabulary/Illustration facets; query
BEST is an explicit Search-worker branch. Cloud generation is explicit CPU word
layout/rendering. Illustration browsing uses indexed pages and image thumbnails;
its 400 ms generation-button and 2 s batch-count timers start only on explicit
generation. Palette's generation worker loads configured models, and its manual
segmentation worker loads SAM, only when requested. Its ordinary frame listing
uses deterministic BEST paths and existence checks, not BEST computation.
Flipbook joins existing annotations/palettes/motifs and paints text/colours.
Book's 40 ms spinner is generation-scoped; its rendering is CPU/PDF/image work.
OpenCV/NumPy/PIL imports or Qt graphics/compositing are not evidence of inference.
Sync's configured live-model activity remains intentional and unchanged.

No workstation measurements were made during V7. The operator's subsequent
measurements and completed hardware investigation are recorded under V9 below;
the earlier profiling proposal is closed. Physical fan attribution remains
unidentified, not an active investigation.

**Smallest V5 follow-up (reuse first).**

| Visualizer | Current bounded findings | Next implementation |
|---|---|---|
| Palette | Constructor queues `_load_films` at zero delay; this is still GUI work and not a paint guarantee. It reads metadata, selects the first title, synchronously loads review/shotlist/frame existence state, builds every frame cell, and decodes selected-frame/previews. Grid images decode lazily during paint, but full pixmaps are smooth-scaled on each paint. Other titles' frames are not eagerly loaded. | Start selected-title data retrieval after showing, using existing QThread/request-ID cancellation conventions. Keep `AspectGridWidget`, selection and scrub semantics; populate a bounded page/batches as Illustration does. Use shared `ThumbnailManager`/`ThumbnailLoader` for current-page QImages and selected previews rather than decoding in paint. Do not initialize models. |
| Flipbook | Constructor synchronously reads title metadata and checks annotation paths for every title, then loads only the first title's annotation/palette/motif/shotlist join. `_ensure_loaded` already retains per-title data. Every page becomes a QWidget synchronously. Pages are text/colour, not image thumbnails; `processEvents()` is in explicit PDF export, not startup. | Defer title discovery and the selected-title join through existing workers; keep `_ensure_loaded`'s selected-title semantics and add stale-result guards. Reuse bounded population/`AspectGridWidget`, not an image loader for text pages. Preserve motif editing and PDF export. |

Both currently start at the first title; only geometry/zoom and existing UI
preferences are persisted, not a stored title/frame selection. Retain live
selection when reopening. Illustration's indexed pages/lazy tabs and Book's
composition of `IllustrationBrowser`/`EngravingSource` are working references;
reuse their selection-scoped loading, not a new lazy-loading architecture.

**Verification:** 160 focused CLI/Qt/worker-lifecycle tests passed in 7.71 seconds;
Python syntax and whitespace checks passed. A broader Project selection exposed
the existing `test_refresh_corpus_stats_cache_writes_and_load_reads_it_back`
fixture's missing canonical registry. It fails identically with the committed
statistics service; that unrelated fixture is unchanged. Implementation:
43 lines added / 35 deleted; tests: 166 added / 5 deleted.

### V7.1 — Project indexing scopes and thumbnail palette regression

Implemented with temporary fixtures only. The former generic Index queued four
CLI invocations (movie thumbnails, gameplay thumbnails, vocabulary, Illustration)
but **zero** statistics refreshes. Thus attempting to repair `STATS STALE` invoked
unrelated thumbnail analysis and still omitted the needed cache publication.
Index Statistics now dispatches exactly one `index stats --force` invocation.
The existing batch is named Index All, retains its four steps and adds Statistics
last (five CLI invocations). These are source-established counts, not production
measurements. The existing subprocess queue, polling, error log and column worker
are reused; no indexing manager is added.

Thumbnail extraction incorrectly required semantic categories: movie posters
were rejected because they have no per-image shot annotation; gameplay thumbnail
annotation lookup required the source video timestamp and shotlist. Ordinary
thumbnail extraction now uses bounded Pillow quantization and existing NumPy
perceptual ranking/colour-output helpers. Cinematic BEST-frame semantic extraction
is unchanged and still fails explicitly on missing semantic input/model results.
Explicit thumbnail semantic diagnostics do not write display-colour caches.
No shotlist or annotation is generated for incomplete media.

The original colour trace identified a gameplay-only dependency on cached
`thumbnail.foreground.rgb`. The operator's final design correction supersedes the
earlier decision to retain that mapping: all movie and gameplay rectangles now
share the established neutral grey movie rendering. The palette lookup helper,
per-item RGB statistics field and renderer override are removed. Layout,
typography, proportions, selection and hover behavior are preserved.

No palette artifacts are regenerated or deleted. Earlier proposed cache
correction/quarantine is unnecessary and withdrawn. Index Statistics, Index All
and the other V7.1 indexing scopes are unchanged. No palette methodology changes
are included in this final correction; future work returns to visualizer loading.

Initial V7.1 verification: **136 focused tests passed in 3.13 seconds**, including real
temporary statistics publication without shotlists/unrelated generation,
image-only movie/gameplay thumbnails without annotations, semantic requirements,
diagnostic non-publication, Project action dispatch/failure handling and cached
colour rendering. Syntax and whitespace checks passed. V7.1 implementation:
**122 lines added / 81 deleted**; tests: **228 added / 81 deleted**, excluding
pre-existing V7/archive work and documentation.

The figures above describe the initial V7.1 implementation, before the final
neutral-grey correction.

Final correction verification: **72 focused tests passed** in two bounded
foreground runs (70 in 2.08 seconds; 2 persisted-palette fixtures in 0.10 seconds).
Coverage includes neutral pixels for both media types, unchanged palette bytes,
no palette retrieval, media-item layout/title/interaction behavior and preserved
indexing scopes. Syntax and whitespace checks passed. Correction-only
implementation delta: **2 lines added / 49 deleted**, excluding tests and
documentation. Source-established dashboard palette reads fall from one per
gameplay item to zero; movie reads remain zero. No production operations or
automatic commit.

### V7.2 — Mosaic vocabulary population regression

The V7 diff removed `VocabularyTable`'s deferred-layout guard and changed the
40-row batch timer from zero to one millisecond. Each growing visible batch
triggered layout/geometry/paint work through the enclosing Inspector/TabPanel
scroll area. The widget and label construction counts did not change; the
cumulative presentation work did.

Bounded, foreground, offscreen measurements used the same deterministic 8,400
terms in a real Mosaic window with vocabulary workers stubbed. Temporary probes
counted row size-hint/paint calls and layout/resize/paint events on the table's
ancestor chain, not every internal Qt operation. Times exclude process imports,
initial window construction and index retrieval. They are fixture measurements,
not workstation/production timings:

| Population mechanism | Total | Row constructors | Constructor time | Ancestor layout requests | Ancestor resizes | Row paints |
|---|---:|---:|---:|---:|---:|---:|
| V7 progressively visible batches | 43.907 s | 8,400 | 0.391 s | 1,476 | 1,916 | 1,526 |
| Pre-V7 deferred-layout mechanism reproduced | 1.996 s | 8,400 | 0.368 s | 28 | 20 | 7 |
| Repaired implementation | 2.075 s | 8,400 | 0.388 s | 28 | 20 | 7 |

V7's cumulative batch checkpoints were 5.604 / 20.185 / 43.524 seconds at
2,800 / 5,600 / 8,400 rows: successive thirds cost approximately 5.6 / 14.6 /
23.3 seconds. Repaired checkpoints were 0.479 / 0.926 / 1.612 seconds before
final delivery/layout/paint settled. Each implementation creates 8,400 row
widgets and 16,800 labels in 210 batches. Measured row `sizeHint` and
`minimumSizeHint` calls were 8,400 each in V7 versus 16,800 each deferred;
repeated explicit row size-hint calls are therefore not the explanation.
Ancestor paint counts were 3,150 versus 858 repaired (including ordinary window
and loading-indicator activity). Repeated growing layouts/geometry and repainting
existing rows, rather than additional row construction, explain the regression.

Retrieval was measured separately on persisted temporary canonical/derived
indexes containing 4,200 terms each, through the real shared service and canonical
fixture admission. A cold `vocabulary_from_index("--all", sort="count")` took
**7.105 ms**: two index reads took 0.080 ms within two load/parse/validation calls
totalling 1.527 ms; one source-context computation took 0.691 ms; two explicit
freshness comparisons took 0.095 ms; remaining aggregation/sort/dispatch took
4.791 ms. No freshness contract, index contents or retrieval service was changed.

The repair selectively restores the existing hidden-table/disabled-layout path
and zero-delay bounded construction. Only the completed table is revealed and
laid out once; the surrounding controls and SweepBar remain responsive. Clear,
replacement and cancellation restore layout/updates and discard partial rows.
Unrelated V7 reopen/request-ID, hidden timer and hidden Project-hub corrections
remain intact. Illustration already bounds widget construction to indexed pages;
Catalog constructs its cells then hands them to `FlowWidget.set_cells` for a bulk
reflow. Mosaic still eagerly constructs offscreen rows for the selected list,
but the measured two-second repair does not require adding pagination controls,
rewriting its Inspector design or introducing a new virtualized browser.

Field now defaults to **----** (None): no vocabulary worker/population or loading
animation starts, and manual search remains available across fields. Selecting
an actual field or All Fields uses the repaired loading path. The
`mosaic_vocabulary_field` preference initially stored explicit selection, including
None; **V8 supersedes this persistence with the operator's fresh-opening defaults**.
At V7.2, explicit Project/constructor field selection won over that saved value. Shot
Type may still load its field-choice facets; None never requests vocabulary
population. Stale requests cannot repopulate the empty table.

The vocabulary path is index/context I/O, Python merge/sort and CPU Qt widget/
layout/painting work. It does not initialize models, access CUDA, decode frames,
generate images or compute BEST frames. OpenCV is imported by Mosaic but no
vocabulary call invokes it. CLIP loading/query-BEST computation remains inside
the explicit SearchWorker Best branch, not VocabularyWorker or shot-type facets.
SweepBar remains a 20 ms, two-pixel-strip animation, paused while hidden; the
repair removes the prolonged population work rather than masking it with None.

No production sample, inference, index rebuild, Palette/Flipbook work or automatic
commit was performed during V7.2. Subsequent operator hardware measurements close
the profiling question under V9 below; no further profiling is required.

Verification: **147 focused tests passed in 9.55 seconds**, covering the real
8,400-row population with a ten-second regression ceiling, interrupted population
replacement/clear, default/saved/explicit field selection, manual search, stale
result rejection and shared activation/worker lifecycle. Syntax and whitespace
checks passed. Implementation: **44 lines added / 8 deleted**; tests:
**132 added / 19 deleted**, separately from documentation. Temporary probes were
removed; no permanent profiling framework was added.

Operator confirmation before V8: Mosaic opens correctly with None, All Fields and
individual fields populate very quickly, and Illustration remains almost
instantaneous. The vocabulary regression is resolved; V8 does not reopen it.

### V8 — Palette/Flipbook loading and Mosaic keyboard/startup coherence

**Mosaic.** Browser keyboard handling already used `ZoomManager`, but the main
window did not forward zoom keys. The window now uses the same
`handle_key_event()` path as Catalog/Palette; Plus, Equals and Minus work with
window, canvas and viewport focus. Buttons, wheel, bounds and zoom preferences
are unchanged. Fresh/reopened windows default to movie / All Titles / All Shot
Types / None. The obsolete field preference is no longer read or written.
Explicit CLI (`--media`, `--filename`, `--shot-type`, `--field`) and in-process
Project destinations apply together with blocked signals before vocabulary
retrieval; unspecified controls default. No intermediate vocabulary request is
issued. F4 raising an open window neither navigates nor reloads it. Geometry,
panels, zoom and sorting retain existing preferences. Title metadata/combo
population remains synchronous; the operator-verified vocabulary mechanism is
unchanged. Generic cross-process singleton raising still cannot deliver new CLI
selection arguments to an already-running process; no new IPC layer was added.

**Palette.** Previously a zero-delay GUI callback performed metadata/review/frame
reads and constructed every selected-title frame widget, even in Single Frame.
Full frame pixmaps decoded during paint; the native selected image and Inspector
previews could also load while inactive. First show now queues owned read workers
using existing admission, request-ID and interruption conventions. Only selected
media metadata and selected-title frame/review data are read. Lightweight frame
state is still needed for generation controls; full display/preview derivation is
limited to the selected frame or actually constructed cells. The shared grid
factory leaves Single Frame's inactive grid empty and materializes exposed All
Frames cells only. Existing `ThumbnailManager` decodes exposed thumbnails and
visible previews; larger zoom refreshes undersized thumbnails. Native image
loading occurs only in Single Frame, preserving pipette pixels. Saved media,
title, stable shot ID and mode restore before selection display; explicit media
wins. Loaded raises retain work; interrupted reopen resumes missing work.

**Flipbook.** Metadata/annotation discovery and selected-title joins previously
ran synchronously at construction, followed by every text/colour page widget.
Owned workers now perform discovery and the existing selected-title
`load_flipbook_data` join after showing. The existing per-title loaded state
retains completed joins. Shared grid factories materialize only exposed page
widgets, not an entire offscreen hierarchy. Title and relative scroll position
restore per media scope; viewport population waits for deferred scroll restoration.
Request IDs reject stale title deliveries; close pauses construction and
cooperatively cancels reads, and reopening resumes missing work. Title editing
and PDF export wait for selected-title delivery. The original page painter,
cover/text composition, canonical title edit service and complete-book PDF
payload are preserved; export does not depend on materialized cells.

**Shared mechanisms and cost boundaries.** `AspectGridWidget` retains its original
best-fit geometry and bulk `set_cells` API, adding an optional descriptor factory
instead of a second browser. Scroll refresh computes exposed indices without
re-running best-fit layout. Hidden 40-cell batches reveal the completed viewport
once; deterministic tests assert no per-batch reflow or early reveal. Offscreen
cells are recycled and partial construction resumes without duplicating live
cells. At fit-all zoom every descriptor is exposed and still requires a widget:
this is not claimed as constant-work population. No new cache, loading manager,
event filter or dispatcher was introduced. Shared thumbnail loading adds only
size-zero native-image support. No palette algorithms or focus/ambiance semantics
changed.

Temporary, offscreen fixtures separate worker retrieval from GUI population.
These are not production timings or before/after speedup claims:

| Fixture | Source-established old widget count | New initial widgets at zoom 3 | Retrieval | GUI population |
|---|---:|---:|---:|---:|
| Palette, 1,200 frame descriptors | 1,200, even in Single Frame | 168 in All Frames; zero in inactive Single Frame | 0.7 ms | 7.4 ms |
| Flipbook, 1,200 shots plus covers | 1,202 | 240 | 11.3 ms | 10.4 ms |

Palette uses temporary JSON-backed frame enumeration with real review/state
processing; Flipbook uses the real join over temporary annotation JSON with absent
optional resources. Metadata/path lookup is stubbed, no images or models are
generated. A separate generic 1,200-record grid constructed 195 initial cells and
186 at the final viewport in 8.4 ms total GUI fixture time. These counts depend
on viewport/aspect, not production titles. Old retrieval/layout timings were not
measured. Existing keyboard/selection, palette review/rendering, title editing,
loading/error/cancellation and PDF-input tests cover preserved interactions.

Necessary synchronous work remains: metadata combo insertion, visible widget
construction/painting/scaling, selected Palette display derivation and explicit
mutation actions; Flipbook font registration, selected-book summaries, font
metrics and explicit PDF export. Palette's existing frame service may read
metadata again during selected-title enumeration. Cooperative cancellation cannot
interrupt a currently blocking filesystem read or image decode; close waits for
it. No production profiling, corpus traversal, index building, palette generation,
inference, full suite, background commands or automatic commit was performed.

Implementation counts against HEAD: Mosaic **113 added / 14 deleted**, Palette
**301 / 71**, Flipbook **179 / 63**, shared grid/thumbnail loader **120 / 8**,
CLI/Project integration **17 / 12**; total **730 / 168**. Mosaic's figures include
the pre-existing uncommitted V7.2 work (initially **44 / 8**) and must not be read
as an exact V8-only attribution. Tests are separate: **774 added / 31 deleted**
including the pre-existing V7.2 tests and new 570-line loading fixture file.
Documentation is excluded from implementation/test counts.

Verification: **366 focused loading/keyboard/rendering/lifecycle tests passed in
18.74 seconds**; **5 selected CLI/Project dispatch tests** and **10 selected
canonical-admission tests** also passed. The dedicated loading fixtures account
for 26 of the 366 tests. Python syntax and patch whitespace checks passed.
No native aborts or incomplete runs occurred in these final checks.

### V8.1 — Keyboard zoom coherence

Flipbook and Sync already delegated browser keyboard zoom to
`ZoomManager.handle_key_event()`, but their window handlers did not. Focused Qt
tests reproduced failures for window-focused Ctrl+Plus, Ctrl+Equals and Ctrl+Minus
in both windows while the corresponding browser-focused cases passed. Both
window handlers now delegate to their existing browser/workspace manager before
normal navigation. Catalog, Mosaic and Palette already had the corresponding
window delegation; no changes were needed there. Other visualizers have no
existing shared browser-zoom integration and gained no zoom functionality.

Implementation: **4 lines added / 0 deleted**, separate from tests/documentation
and pre-existing V8 work. Zoom limits (including Sync's 100% ceiling),
preferences, buttons, wheel handling, navigation and V8 loading are unchanged.
Shortcut documentation now lists the existing keys and focus behavior.
Verification: **24 focused Qt keyboard-zoom cases passed in 0.63 seconds**,
covering Flipbook window/browser/viewport, Sync window/workspace and the existing
Mosaic window/browser/viewport paths. Python syntax and patch whitespace checks
passed. The pre-fix run demonstrated six window-focus failures and nine passing
browser-focus cases across the two corrected visualizers.
No production operations or automatic commit.

### V9 — Hardware activity investigation completed

**Complete.** Operator measurements during Mosaic vocabulary population:

- NVIDIA RTX PRO 4500 GPU utilization remained at **0%**.
- NVIDIA fan speed remained at **30%**; GPU temperature remained at **25°C**.
- VRAM allocation remained at **39 MiB**.
- GPU power remained approximately **9.8 W**, in **P8**.
- Mosaic's Python process briefly utilized approximately **100% of one logical
  CPU**; nearly all measured CPU activity occurred on the **main GUI thread**.

During a subsequent **ten-second idle measurement**:

- Mosaic process average CPU utilization: **0.10%**.
- All individually reported threads averaged **0.00%** at displayed precision.
- UV launcher average CPU utilization: **0.00%**.

These observations establish that Mosaic's computational activity is associated
with interaction and population rather than sustained idle processing. No NVIDIA
inference or NVIDIA fan acceleration was observed. The exact physical fan
responsible for audible acceleration was not directly identified.

V7.2 already corrected excessive cumulative layout and repaint work. No further
profiling or implementation changes are required for V9. Genuine vocabulary-list
virtualization remains a deferred optimization opportunity, not an active defect.
This entry records operator measurements only; no new profiling was initiated.

### H2 — Legacy roots

Canonical-path prevention is included in R2; historical-remediation removal is
reserved for R4. The operator's root removal remains completed.

Inspect current path helpers and `.scanned` call sites only. Registered workflows must not recreate removed catalog roots. Legacy support can remain intentional. Redundant future scanning is acceptable; overwriting or duplicating published resources is not. No historical marker comparison or exclusion reconciliation.

## Reference behavior and verification

Illustration/F7, Book/F10 and Sync/F12 open quickly; preserve them. Catalog via Movies/Gameplay headers and Shotlist via Shots header work. Mosaic/F4 is operator-verified after V7.2; V8 Palette/F8 and Flipbook/F9 await operator GUI confirmation. Use focused fixture tests, then operator-led representative GUI checks where needed. Record cold vs warm behavior and measured timings rather than inventing performance thresholds. Production profiling requires separate agreement and bounded scope.

## Deferred work

Genuine Mosaic vocabulary-list virtualization is an optional future optimization,
not an active defect or a reason to reopen the completed V7.2/V9 investigations.

D2: `commands.md`, `project.md`, `mcp.md`, `source.md`, archive and individual visualizer docs contain mixed historical/current descriptions. Update affected sections with verified code, not a wholesale rewrite.

T1/T2 are superseded by R2 deletion of migration status/finalization machinery;
do not optimize or requalify the completed workflow. V7's bounded repairs and
V8's selected-resource/exposed-cell changes are recorded above; broader performance work requires separately
agreed, bounded verification.
