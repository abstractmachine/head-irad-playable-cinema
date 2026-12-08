# Historical remediation retirement record

> Historical record only, not current engineering instructions. Consult only when explicitly investigating historical implementation decisions; do not execute archived procedures. Current authority: [AGENTS.md](../../AGENTS.md), [engineering guide](../engineering-guide.md) and [roadmap](../development-roadmap.md).

## R4d/e implementation status

All seven whole-module candidates below and their exclusive commands/tests are
removed. Historical curation rechecks/replacements, Illustration's coupled
De-assign action and archive-navigation fallback, unreachable extraction recheck
branches, the six-case correction-cohort executor and preparation-only corrected
registration API are also removed. Ordinary curation, exact-concept correctness,
publication/removal/recovery, immutable identities and Book assets remain.

No current canonical state or persisted evidence was modified or reassessed.
Two decision-preserving guards remain: committed revision-specific graph-key
assignment overlays in `resource_locations.current_location()`, and historical
exclusion refusal in publication/storage. Removing them without existing canonical
state representing those same decisions could reactivate accepted inactive
resources or permit excluded identities to publish. Missing-field correction
application/status remain for recorded prepared-operation recovery; registered
reclassification planning is permanent functionality. Identity research/census and
legacy reservation mechanisms remain outside this defect-specific retirement.

The original plan below is retained as **non-executable historical context**.
Its candidate queries, capability-gap descriptions and proposed cleanup procedures
are superseded by R4b/R4c and this implementation; they are not instructions to
repeat validity work or perform production cleanup. See the
[roadmap](../development-roadmap.md#r4de--historical-remediation-implementation-retired).

## Original R4a planning record

Source-only planning, 2026-12-07. No production records were queried. R3's
permanent exact-concept matching remains; no reclassification, regeneration,
archive qualification or migration reconciliation is proposed.

**Subsequent operator decision (R4b/R4c):** R4b is complete; the historical summaries
have been consulted and current canonical population is the authoritative starting
point. Do not repeat historical validity, classification or reconciliation.
R4c completes the ordinary removal capability identified below, using the existing
lifecycle and publication journal. The earlier capability gap is historical,
not a current instruction to block supported removal. See
[ordinary removal commands](../commands.md) and the [roadmap](../development-roadmap.md).
Historical infrastructure retirement and any production cleanup remain separate.

## 1. Reusable evidence and counts

| Existing record | Meaning and use |
|---|---|
| `outputs/tests/silhouette-semantic-audit/silhouette_provenance.csv` and `report.json` | Original recorded `VALID_SINGLE`, `VALID_EXACT`, `QUESTIONABLE_SPLIT`, `QUESTIONABLE_PARTIAL`, `QUESTIONABLE_UNSUPPORTED`; includes annotation values, exact-match and separate-component evidence and historical paths. |
| `outputs/tests/silhouette-canonical-search-audit/canonical_search_records.csv` and `report.json` | Later `VALID`, `QUESTIONABLE`, `UNVERIFIABLE` decisions and source-shot/search evidence. A failed historical lexical search is not itself proof of a bad mask or an exact-concept verdict. |
| Persisted `search_provenance` | Audit version, classification, source evidence; canonical importer can supersede earlier provenance. Use the recorded version, not an assumed equivalence between audit families. |
| Registry `classification_corrections` | Approved missing-field correction proposals, before/after hashes and applied/prepared state. Corrected resources must not be deleted using an obsolete path verdict. Not an invalid-resource list. |
| `publication_operations` historical assignment/exclusion commitments; recorded recheck/replacement references | Effective activity and exclusion authority. Superseded means completed retirement/recheck, not necessarily compound-label invalidity; inactive also has legitimate uses. |

**Exact populations are unknown.** Source defines no `CONFIRMED_INVALID` audit
category. No count of confirmed invalid, questionable, unclassified, corrected or
currently published candidates can honestly be supplied without reading the
recorded production evidence. This does not mean zero invalid resources.
The previously reported 46 migration exclusions are not a compound-label count.

Start with recorded association errors, not every inactive/superseded resource.
Separate (a) explicitly approved invalid identities supported by recorded
classification evidence, (b) questionable/unverifiable candidates, (c) corrected
or valid replacement identities. Leave (b) untouched unless the operator
explicitly approves a bounded evidence-based cohort. Do not infer invalidity from
word count, quality score, assignment state or current substring tests.

### Proposed read-only evidence query — operator approval required

For the two exact CSVs above, stream only their classification columns and count
by classification; do not invoke either audit service. Read their small existing
report summaries for comparison. Missing records are an unresolved evidence gap,
not permission to rerun an audit. Then select only the approved recorded rows,
retaining historical reference, source shot/media/field, label, evidence and audit
version. No annotation or image payload reads are needed for this step.

For those references only, use the canonical registry read-only:

```sql
-- Bind one recorded project-relative reference per lookup.
SELECT instance_id, registration_state, media_type, media_id, shot_id
FROM instances WHERE legacy_json = :reference;

SELECT correction_id, reference, field, details
FROM classification_corrections WHERE reference = :reference;

-- After unique immutable identity binding, not a registry-wide join.
SELECT kind, mode, revision, record_path, image_path, field, label
FROM resource_locations WHERE instance_id = :instance_id;

SELECT operation_id, kind, state, details
FROM publication_operations
WHERE instance_id = :instance_id
  AND (kind IN ('historical-exclusion', 'silhouettes', 'engravings')
       OR state NOT IN ('finished', 'rolled_back'));

SELECT provider, number, mode, state, run_path
FROM generation_runs WHERE instance_id = :instance_id;
```

Current canonical references can additionally bind directly through
`resource_locations.record_path`. Do not guess missing mappings from display
titles or ordinals. Check deterministic `graph-…` assignment operation keys by
primary key as `current_location()` does. Extract only assignment, revision and
replacement fields from results, not full journal before-images. Count distinct
identities separately from current silhouette pairs, engraving modes and files;
report unresolved bindings and questionable candidates separately.

## 2. Minimal current dependency checks

- For each approved identity, inspect its exact current location revisions,
  effective assignment and referenced replacements. Preserve valid replacements,
  including replacements shared by multiple predecessors. Follow recorded edges
  only; do not rebuild a graph or scan annotation sources.
- Query engraving locations/runs for that same identity. A silhouette cannot
  disappear beneath a retained engraving: `resolve_engraving()` authorizes its
  source silhouette. Either explicitly approve the dependent engraving modes
  for retirement too, or hold the identity.
- Check direct Book references to selected record/image/run targets.
  `book_dependencies_for()` is existing prior art, but currently reads every
  Book's `layers.json` and probes reference existence. It is not a target-indexed
  lookup. If existing recorded references do not establish completeness, request
  approval for a **Book-manifest-only** pass, not a filesystem/media census.
  Independent copied Book images stay untouched; unresolved direct dependencies
  hold only affected targets.
- Pending selected publication/run/correction operations must be resolved through
  their existing recovery path before retirement. No global authentication.
  At execution, verify only selected committed targets/CAS and safe exact paths.

## 3. Exact proposed cleanup sequence and the implementation gap

**There is no supported canonical physical-retirement operation today.**
`engraving_lifecycle.plan_removal()` provides exact-pair planning and Book checks,
but marks registered execution unsupported; `apply_removal()` refuses it.
`clear_catalog()` likewise refuses registered removal. The registry trigger
`no_location_deletion` rejects raw location deletion. Archive execution moves old
catalog files using historical census/qualification machinery; it is not a
canonical deletion substitute. Do not run these as cleanup workarounds.

Once separately authorized, the minimum desired operation is:

1. Select the approved immutable identities and exact silhouette/engraving modes;
   acquire existing project/registry ownership and compare selected revisions.
2. Make those publications non-discoverable/non-resolvable in canonical lifecycle
   state, with no historical assignment reconstruction. Remove their current
   publication bindings through an authorized permanent lifecycle operation.
3. Delete only the selected canonical JSON/image files. Do not recursively delete
   shared directories, valid replacements, annotation/frame sources or Book assets.
   Retained generation runs are immutable: deleting their files is **not** presently
   supported either. Keep them out of a first pair-only cleanup, or explicitly
   scope permanent run-payload retirement while preserving reservation records.
4. Invalidate affected source/media browse indexes and dependent statistics.
   Preserve `instances`, `shots.high_water` and run-number reservations permanently.
   Finished publication journals are recovery/history evidence, not live assignments;
   do not erase them or create dangling recovery references to force simplification.

Steps 2–3 are requirements, **not an executable recipe**. A small permanent
generated-resource retirement capability must first extend existing registry,
publication/CAS and recovery machinery. It must coordinate files and state across
interruption without disabling triggers, inventing a historical-cleanup framework
or adding another journal. A retired instance alone is insufficient:
`indexed_publications()` currently enumerates all location rows and would fail
when resolving it. Retirement-aware enumeration and run-payload policy belong to
that precise capability gap. R4a does not design or implement it.

## 4. Implementation deletion inventory

Current source line counts, not guaranteed net deletions:

| Whole-module candidates after dependency clearance | Lines |
|---|---:|
| `services/silhouette_provenance.py` | 277 |
| `services/silhouette_canonical_search_audit.py` | 1,034 |
| `services/silhouette_canonical_search_provenance.py` | 608 |
| `services/silhouette_recheck.py` | 1,200 |
| `services/silhouette_archive.py` | 631 |
| `services/silhouette_archive_execute.py` | 605 |
| `services/silhouette_archive_reference.py` | 148 |
| **Conditional whole-module total** | **4,503** |

- `silhouette_curation.py`: approximately 736 gross lines from `_pending_recheck`
  through historical completion/deassignment procedures. Preserve ordinary
  `human_best`, label grouping and artistic curation; retain or separate any
  legitimate inactive-state operation before deleting its historical workflow.
- Six CLI handler bodies total 259 lines: provenance import, canonical provenance
  import, deassign/recheck, archive and historical reference. Remove corresponding
  dispatch/parser/help paths too. Canonical-search audit's CLI entry is another
  candidate. Keep ordinary artistic review and canonical reclassification.
- `data/resource_locations.py`: remove historical import metadata lookup and
  graph-key assignment reconstruction **only after surviving publications no
  longer require overlays**. Preserve path/identity/revision/hash integrity.
- `resource_storage.py` / `resource_publication.py`: retire
  `register_historical_corrections()` and historical-exclusion special cases only
  when permanent retired state prevents excluded identities from republication.
  Retain ordinary publication recovery, CAS and `_assignment_only` state validation.
- `resource_corrections.py`: missing-field/adoption-exception/cohort machinery is
  historical; preserve supported registered reclassification and any unresolved
  recorded correction. Do not drop the whole module.
- Remove obsolete historical `.scanned` recheck bypasses, archive-only consumer
  integration, audit classification filters/index columns only if no longer used.
  No visualizer rendering/loading redesign is implied.
- Dedicated tests: provenance, canonical-search audit/provenance, recheck, archive,
  archive executor and archive compatibility/reference suites. Partition mixed
  curation/lifecycle/resource-storage tests; preserve permanent active/inactive,
  Book, identity, integrity and recovery contracts.
- Retire their command/documentation sections and historical research procedures;
  retain this concise decision record and non-executable evidence.

These are about **5,498 gross candidate lines** including the curation block and
six handlers, plus uncounted embedded/parser code. Some shared logic must remain.
Identity research/census and legacy allocator modules total another 1,628 lines
but are **not included**: their broader reservation/research use is not established
as solely compound-label remediation. Do not delete the canonical allocator,
ordinary provenance or number/morphology research merely by association.

## 5. Indexes, resolver simplification and stop conditions

Use existing `illustration_index.invalidate_index(project, source, media_type)`
for only touched silhouette/engraving families and movie/gameplay scopes.
Do not use `invalidate_for_record()` here: it recognizes obsolete catalog paths.
Explicit `crossing index illustration` is the existing rebuild command (help
documents its selectors); rebuilding is separately authorized, not implicit.
Silhouette revision changes already stale cached corpus statistics through
`corpus_stats._annotations_fingerprint()`. Existing `crossing index stats` refreshes
them explicitly. Annotation vocabulary remains unchanged when only generated
resources are removed.

The desired ordinary resolver consumes current registered locations and ordinary
assignment state, without audit imports, archive fallback, historical exclusions
or corrective graph-key lookups. Keep legitimate inactive states. If any valid
survivor still depends on a historical overlay, removing invalid objects alone
does **not** authorize dropping that overlay; retain the exact branch until its
effective state can be represented through existing canonical publication.

Stop for: absent/ambiguous recorded confirmation, non-unique identity mapping,
unresolved selected dependencies, still-required survivor overlays, or the missing
permanent retirement capability. None requires another corpus investigation.
No tests or production commands ran for this documentation-only plan.
