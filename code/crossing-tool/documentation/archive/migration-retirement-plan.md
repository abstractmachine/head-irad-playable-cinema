# R2c - Completed migration infrastructure retirement

> Historical record only, not current engineering instructions. Consult only when explicitly investigating historical implementation decisions; do not execute archived procedures. Current authority: [AGENTS.md](../../AGENTS.md), [engineering guide](../engineering-guide.md) and [roadmap](../development-roadmap.md).

The media-first migration is completed and released. The operator removed the
obsolete silhouette/engraving catalog trees, confirmed R2a canonical-context
normalization and confirmed R2b production freshness-metadata refresh. Ordinary
Project/Mosaic movie and gameplay operation is operator-confirmed.

R2c is source removal and temporary-fixture verification only. It does not reopen
migration, inspect production, regenerate resources, rebuild production indexes,
delete production resources or discard historical migration evidence.

## Whole-module removal

The complete R1 inventory of **4,801 potentially removable implementation lines**
was removed, without moving its implementation into replacement subsystems:

| Deleted module | Implementation lines |
|---|---:|
| `services/resource_graph.py` | 1,631 |
| `services/resource_migration.py` | 1,351 |
| `services/migration_interface.py` | 436 |
| `services/resource_rename.py` | 429 |
| `services/migration_authorization.py` | 393 |
| `services/resource_integration.py` | 295 |
| `services/maintenance_preflight.py` | 266 |
| **R1 total** | **4,801** |

The additional 177-line `data/resource_locations_legacy.py` and 185-line
`services/engraving_smoke.py` are also removed.
Small sibling-image helpers needed for current images and explicit historical
evidence remain in the existing engraving path module, not a legacy subsystem.
No substantial whole-module candidate from the R1 list remains.

## Embedded infrastructure and commands removed

- Entire `crossing migration` family, parser/dispatch, migration-only admission
  exceptions and handlers.
- `crossing index annotations migrate-names`, `crossing annotate migrate`,
  `crossing shotlist migrate` and `crossing engraving migrate-provenance`,
  including implementations and obsolete command documentation. No aliases.
- Migration authorization, temporary rename/authorization/graph fixture owners,
  fixture adoption/import machinery and migration execution qualification tests.
- Completed R2a normalizer, conversion helpers and reserved maintenance scope.
- Completed R2b vocabulary/statistics metadata refresh, historical freshness-token
  reconstruction, source-stamp comparison and conversion-only tests.
- Migration index-output destination/write overrides and unpublished-destination
  helper; permanent builders retain their existing atomic publication.
- Flat annotation and catalog constructors/discovery, legacy source-path
  resolution, unregistered catalog publication, old local-run fallback/conversion
  and filesystem/TTL freshness branches.
- Operator-approved removal of the unsupported unregistered `prepare` provider,
  its raw metadata writes and legacy status converter. Its shared project-relative
  helper remains in the existing engraving paths module. Generation requires an
  explicit provider; removing the old no-API default never starts inference.

The unrelated BEST source-field backfill command is not the media-first migration
engine or one of the approved retired commands. Its supported maintenance
capability remains; no new alias or conversion mechanism was added.

## Permanent mechanisms retained and reused

Canonical project/root/enrollment identity, registry installation identity,
execution-local leases, shared/exclusive locking, immutable allocation,
registered resource resolution, atomic publication, revision/hash CAS,
ordinary publication journals and explicit interrupted-publication recovery
remain in their existing modules.

Enrollment now shares the existing allocator/storage schema to initialize empty
canonical projects under exclusive root ownership. Context is established before
open state. New projects require neither migration receipts nor execution modules.
First annotation publication uses revision zero through the ordinary collection
journal; successful publication commits revision one. Existing-source reads still
require exact committed integrity evidence.

Vocabulary/cached-statistics consumers retain R2b dependency-scoped evidence,
dirty propagation and existing persisted-index formats. Ordinary reads do not
authenticate annotation/embedding payloads or implicitly rebuild. Publication,
construction, actual resource retrieval and explicit audits retain integrity.
Embedding-only publication does not invalidate unrelated text indexes.

## Historical dependencies retained for precise reasons

| Dependency | Reason / boundary |
|---|---|
| Effective historical assignment and exclusion publication rows | Current registered activity and exclusion from republication depend on these commitments; frozen metadata is not rewritten. R4 owns retirement. |
| `adoption_exceptions`, historical correction allocation and `resource_corrections` | Existing approved missing-field/historical remediation evidence and correction semantics remain separate from engine execution. R3/R4 own removal. |
| Immutable `legacy_identity`, `legacy_json`, `legacy_png` columns | Existing bindings are immutable; ordinary new extraction registration also uses these logical-origin columns. They are not fallback resource locations. |
| Historical silhouette census/archive/reference/allocation research | Retained classification, reservation and evidence semantics are R3/R4 work, not ordinary discovery or current generation. |
| Existing persisted vocabulary filename support | Existing indexes remain consumable with current dependency evidence; no historical token acceptance or source-layout fallback is retained. |
| Historical Book/provenance references | Curated content and recovery evidence must survive retirement. No production cleanup is authorized here. |

Historical migration implementation remains in Git. The
[R2a conversion record](canonical-admission-normalization.md) and
[R2b conversion record](index-freshness-refresh.md) document completed one-time
operations; their executable APIs are retired.

## Verification and remaining work

Final bounded canonical regression selection: **967 passed in 24.56 seconds**,
using temporary projects and `QT_QPA_PLATFORM=offscreen`. All 47 changed Python
files parse/compile; retired imports are absent and permanent CLI/services import
successfully. Earlier failures exposed obsolete fixture assumptions and were
corrected before this final passing selection.

Focused canonical fixtures exercise project creation/admission, both media types,
registered silhouette/engraving producer paths, immutable allocation, actual
annotation/embedding reads, source-free vocabulary/statistics consumption,
dependency invalidation, publication/recovery and retired-command rejection.
Legacy proposal/flat-layout qualification is removed; independent permanent
resource and Book/config coverage is retained.

Six migration execution test modules and conversion-only tests are removed.
Registered publication tests retain movie/gameplay generation, mode isolation,
batch behavior, immutable runs, source integrity and recovery; legacy unregistered
preparation/layout qualification is removed. Independent prompt/image/path tests
remain. No full suite, model inference, production access or GUI qualification was
performed. Retained historical-remediation suites were not qualified wholesale.

## R2c-only line changes

Counts use Git's line diff against the saved pre-R2c worktree, preserving prior
uncommitted R2a/R2b changes; they are not the total branch diff.

| Category | Added | Deleted | Net |
|---|---:|---:|---:|
| Implementation | 672 | 9,172 | -8,500 |
| Tests | 676 | 9,448 | -8,772 |
| Documentation | 339 | 806 | -467 |

All seven R1 candidates are gone: 4,801 whole-module lines, plus 362 lines from
the two additional obsolete modules. Embedded retirement is additional to that
5,163-line whole-module removal. No substantial R1 candidate remains.

Source-established mechanism counts: five approved migration command entry points
to zero; three completed one-time conversion APIs to zero; obsolete ordinary
catalog-layout resolver modules to zero. Canonical consumption retains R2b's zero
annotation/embedding payload authentication for valid persisted-index reads; this
is not a new R2c timing measurement. No production metadata refresh is needed.

See the [roadmap](../development-roadmap.md#r2c--physical-migration-retirement) for
verification status and the qualitative operator GUI observations. They are not
instrumented performance measurements or R2c GUI certification.

R3 compound-label correctness and R4 separately authorized invalid-resource
cleanup remain unstarted. Further visualizer performance/loading work is deferred
until architectural and historical-remediation retirement is complete.
