# Commands

Commands that require a subcommand report
`✗ crossing <complete command path>: specify a subcommand.`, followed by the
same complete help as `crossing <complete command path> -h`, and exit with status
2. Invalid subcommands report
`✗ crossing <complete command path>: unknown subcommand '<value>'.`
with the same contextual help and exit status. This applies to nested command
groups too. Missing required arguments, invalid argument values, unknown options
and conditional/incompatible arguments use the same complete command path,
contextual help and exit status 2, with a message describing the actual problem.
For example, `crossing shotlist get` reports
`✗ crossing shotlist get: Must provide either --tmdb or filename.`
before displaying `crossing shotlist get -h` help. Operational failures retain
their specific errors without automatic help. Explicit help exits successfully;
bare `crossing` displays help, while `crossing visualizer` opens Project.
Intentional default actions and supported `--visualizer` shortcuts are unchanged.

## Permanent Media-First Architecture

The media-first migration and R2a/R2b control-metadata conversions are completed.
R2c retires their executable command family and conversion APIs, without aliases.
Historical implementations and procedures remain available in Git.

Select a new project with `crossing tool path /absolute/project`. Existing
enrollment initializes its canonical registry/context without migration artifacts
or corpus scanning. First annotation publication uses revision zero through the
ordinary journal; subsequent writes retain revision/hash concurrency checks.
Resource reads use registered current locations, not obsolete catalog layouts.

Effective historical assignment and exclusion commitments remain authoritative:
ordinary discovery excludes inactive resources, while explicit history access
preserves curatorial inspection. Registry publication, resource integrity,
locking and interrupted-publication recovery remain permanent contracts.
Engine retirement does not authorize resource or historical-evidence deletion.

## Explicit Resource Context

`--resource-registry PATH` selects an already committed project-local registry for
supported annotation/resource consumers. It never adopts a registry, migrates files,
chooses a layout from directory existence, or enables production cutover. Legacy
behavior is unchanged when the option is omitted.

Supported surfaces include `search`, `index illustration`, `index stats`,
`index vocabulary` (both families), `sync frame-match`, `shotlist scene detect`,
`generate cloud`, `generate flipbook`, and the `project`, `cloud`, `sync`,
`segmentation`, `shotlist`, `mosaic`, and `flipbook` visualizer subcommands.
For visualizers, place the option after the selected subcommand.

Registered `engraving list/remove/doctor/review`, `index silhouette clear/deassign`,
and `annotate remove` use exact current commitments. Annotation/silhouette retirement
requests default to planning; `--apply` does not bypass the controlled-retirement
deferral. Registered engraving removal remains plan-only. Registered human review
requires `--approved-resource-edit --expected-publication-revision N`; it journals
only the review decision and preserves PNG, run, identity and dirty state. Rejection
is a review state, not destruction of a completed generation run.
For registered deassignment, `--object-id` carries the exact instance ID, not a
legacy ordinal. Existing source identity arguments remain stale-selection checks.
Logical deassignment can commit with `--apply --approved-resource-edit
--expected-publication-revision N`; it preserves the image and queues a bounded
recheck. This does not authorize physical retirement or an index rebuild.

Registered Shotlist and Scene commits require `--approved-resource-edit`; this
approval covers the controlled shotlist/dirty-state operation. Registered Shot
inspector annotation edits and best-frame assignments use controlled collection
publication as well. `catalog --resource-registry PATH set JSON
--approved-resource-edit` permits descriptive edits while preserving media identity
and filename; registered `update/prune` and association changes remain unsupported.

`annotate shot`, `annotate scene`, `index process`, and `index frame-embeddings`
accept `--resource-registry PATH --approved-resource-edit`. Generation and manual
captions publish through the committed collection; `annotate shot --all` and
`index process --all` retain per-collection revision/hash checks. Registered manual
captions update annotation JSON descriptions, not duplicate captions in the CSV.
`index process` publishes text, annotation embeddings and manifest together; it
does not regenerate frame embeddings. Single-member legacy `index serialize/embed`
commands do not accept registered context; use `index process` instead.

`index process` (also `index annotation-embeddings`) uses the configured canonical
registry by default. `--state` reads publication metadata only and needs no write
approval. `--dirty` processes committed films whose text/embedding bundle is
missing or predates the latest annotation change. Changing the embedding model
or text mapping is not an annotation edit; reconcile an explicit title or use
`--all` for those changes. A failed or interrupted update is not marked current.
Recover any pending publication explicitly before retrying. These commands do
not refresh canonical or derived vocabulary, description candidates or corpus
statistics.

If Crossing reports an **interrupted SQLite transaction** in the canonical
registry, close the visualizers and confirm that the configured project is the
one affected. Then run `crossing tool recover-registry --approved-resource-edit`.
This lets SQLite roll back the interrupted transaction under the exclusive
registry lock. It does not complete or discard a Crossing publication; if the
command reports that publication recovery is still required, do not retry the
edit or delete journal files.
For a production archive, first stop writers and take a quiescent filesystem
snapshot (or equivalent offline copy) that retains the registry, its SQLite
journal, Crossing publication staging and affected artifacts together. A normal
SQLite backup that cannot read a hot journal is not a substitute. After rollback,
check index freshness before rebuilding anything; only rebuild the affected
source and media type.

Registered annotation generation preserves the committed BEST selection and does
not run legacy BEST, motif or index-generation follow-ups. Explicit `--with-frame`,
append-style `--log`, and annotation exports are refused before mutation. Existing
committed logs remain unchanged. An interrupted collection requires explicit
publication recovery, not a fallback to legacy paths. Provider publication, physical
association changes and production registry adoption remain separately authorized.

## Registered Silhouettes And Linked Engravings

These commands use permanent canonical project admission and registered resources.
Where supported, `--resource-registry PATH` overrides the canonical registry;
omitting it does not enable a legacy workflow.

`index silhouette extract LABEL --field FIELD --shot SHOT_ID` accepts repeatable
`--registration-key HEX64` for fresh objects, or `--instance-id INSTANCE_ID --force`
for same-identity replacement. Keys are explicit immutable extraction tokens, never
legacy object ordinals. Accepted candidate count must match the provided identities.
Batch extraction accepts `--extraction-plan FILE`, a JSON object mapping each exact
shot ID to either `{"registration_keys": [...]}` or `{"instance_ids": [...]}`.
`--dry-run` validates that plan without allocation, model loading or publication.
Registered vocabulary expansion and `.scanned` publication are disabled.

`engraving generate`, `engraving batch`, `engraving reprocess` and
`engraving link-run` accept `--resource-registry PATH`. These explicit ordinary
commands authorize their existing internal canonical writer operations without
an additional approval flag. Generation retains runs; `--link` separately requests
linking. Human `engraving review` still requires `--approved-resource-edit` and the
loaded publication revision; destructive maintenance retains its safeguards.
Each generation attempt
reserves a provider run number; failures retain it, and completed runs are immutable.
The obsolete unregistered `prepare` provider is removed. `engraving generate`
and `engraving batch` default to local Qwen. Remote processing requires explicit
`--provider openai`; it is never a fallback for local failures.
Completion alone never changes a current engraving. `--link` explicitly
links the derived result, with `--expected-link-revision N` for replacement CAS.
`engraving link-run --instance-id ID --provider local|openai --run-number N`
selects a retained completed run without inference, including exact prepared-run and
selected-publication recovery. Unrelated pending operations still require recovery.
`isolated` and `frame` are independent linked resources; provider is run provenance.
Internal canonical publication APIs are unchanged. `publish-run`,
`--publish-selected` and `--expected-publication-revision` remain compatibility
spellings; the local operator vocabulary is Link, Linked and Derived.
Mixed-revision batch replacements should generate without selection and then select
each exact run separately. Registered local arbitrary `--output` copies are refused.

The read-only `services.resource_corrections.plan_registered_reclassification` plans
exact pair and immutable-run-tree destinations. Coordinated relocation and physical
retirement remain deferred, not partially implemented. Silhouette content replacement
journals only its dependent engravings dirty and preserves their PNGs and run evidence.

## Backup

`crossing backup mirror` previews the guarded SQLite reconciliation plan, displays
counts, bytes and capacity, then asks a default-No confirmation. Accept with `y`
or `yes`. Blank, invalid input, EOF and noninteractive input cancel without
changing the backup. Bare `crossing backup` and `backup update` are compatibility
aliases for this same workflow, not separate copying implementations.
`crossing backup path [folder]` and `backup status` retain their existing behavior.

```bash
crossing backup mirror                    # preview, confirm, synchronize and verify
crossing backup mirror --dry-run          # preview only; never prompts or changes the backup
crossing backup mirror --apply            # unattended non-destructive synchronization
```

No plan filename or SHA256 needs to be copied for ordinary synchronization. The
service retains the immutable plan and carries its exact digest internally. Source,
destination or device changes between preview and execution stop the operation;
restart preview rather than applying a silently regenerated plan. `--dry-run`
overrides `--apply`, including when supplied before the subcommand. Plans and
the operation lock are local maintenance artifacts; preview never writes the mirror.

Deleting backup-only files or directories needs a **second** explicit default-No
confirmation after the ordinary confirmation, showing deletion counts and bytes.
Unattended `--apply` refuses deletion without the advanced exact-plan approval
contract below, even when adopted deletion limits would otherwise allow it.
Adoption is never automatic. A missing marker, wrong device, conflict or insufficient
copy-before-delete capacity blocks synchronization. `--project /path/to/project`
selects an existing project without changing preferences; `--checksum` adds full
preview hashing and can take hours. Execution always verifies content regardless
of whether preview used checksums.

Preview resolves the mounted PLAYABLE disk via `findmnt`, verifies its UUID/label,
and uses the existing `backups/<project>/` directory. It never creates an internal
fallback, changes preferences, writes a marker or applies deletions. Reports and
queryable SQLite plans live in `outputs/maintenance/backup-mirror/`. Ordinary
preparation creates a new uniquely named plan and does not overwrite prior reports,
production plans or approval evidence. Cancellation before apply leaves the mirror
unchanged. During apply, cancellation takes effect at a safe file/verification
checkpoint, not halfway through an atomic install. Large individual files can
delay cancellation. Keep journals and staged files for reviewed resume.

For an existing destination, approve the exact plan SHA256 before destructive
reconciliation. Alternatively, explicitly approve clearing a precisely identified
old backup directory and initializing a fresh mirror from the authoritative source.
Accepting loss of backup-only files is not permission to erase sibling directories
or format their filesystem. Clearing a destination is not performed by the normal
backup command or by preview. The following are **separate explicit operations**:

```bash
crossing backup adopt --plan <plan.sqlite3> --approve-plan <sha256> --apply
crossing backup mirror --plan <plan.sqlite3> --approve-plan <sha256> --apply
crossing backup verify --plan <plan.sqlite3> --full
crossing backup verify --offline --destination <mounted-backups/project>
```

Synchronization and recovery verification are different operations.
`backup verify --full` checks the synchronized mirror against the live source and
retained plan; it does not synchronize. Project Visualizer's **Verify** button runs
that same full operation asynchronously. Full verification can take several hours;
payload checksums alone are not a completed full verification. Successful full
verification is recorded separately from successful mirroring in the existing
mirror metadata, bound to its retained plan, sealed journal and mirror completion
time. A newer mirror leaves an earlier full verification historical rather than
current. Failed, canceled and preview-only operations never advance success dates.
The Project **Path** button selects a destination; **Mirror** uses an inline
preview/Confirm workflow with separate deletion authorization. These GUI refinements
do not change the CLI's default-No confirmation behavior.

`backup verify --offline --destination ...`
checks retained recovery evidence without requiring the primary project. Preserve
verified historical snapshots and sealed evidence. Updating a mirror replaces its
snapshot with the current source state; successful synchronization is not proof
of recovery from the earlier snapshot. The completed migration is not reopened.

Offline verification uses the mirror marker's last-verified metadata-plan digest
and sealed checksum journal without requiring the primary project to survive.
It verifies every stored payload, SQLite integrity and comparable path population.
It verifies the historical completed snapshot, not equality with today's mutable
source files. Destination inotify monitoring stays active through the checksum,
SQLite and directory/population checks; insufficient watch capacity blocks this
verification rather than weakening it. Original sealed evidence is never refreshed
to accept source drift. Normal apply/replanning requirements remain unchanged.

Adoption pins source/project/device/policy in `.crossing-mirror.json`. Default
deletion limits are zero because no verified legacy baseline exists; configure
`--max-delete-files`, `--max-delete-bytes`, `--max-delete-percentage` explicitly
during reviewed adoption. Threshold excess, source-population loss and first
reconciliation require a fresh exact-plan approval; no automatic override exists.
Missing expected source roots and wrong device/marker identities always block apply.

The inherited scope includes the entire project root, including `archive/`,
`models/`, media and outputs, but skips symlink traversal as legacy `--no-links`
does. The live maintenance reports and mirror-only control names are documented
control exceptions; adoption approves these exceptions. Excluded destination
subtrees are preserved, never implicitly deleted. External code/documentation
outside the project root require a separate repository backup.

Copy-first synchronization verifies SHA256 and SQLite integrity before deleting
obsolete files. Source must be quiescent; live WAL/nonempty sidecars are rejected,
not silently omitted. Interrupted transfers resume the same plan with fresh
verification and durable intent/completion journal states. Do not delete staging
or journal evidence to force a resume. Source changes require replanning/review.
Full content verification may take hours. Metadata-only previews label matching
files UNKNOWN rather than claiming they are verified copies.

Source change monitoring requires one Linux inotify watch per included source
directory plus the root. If available watch capacity is insufficient, apply stops;
never disable monitoring to force a large backup. Resolve resource limits and
copy-first space requirements before clearing an existing backup. Space estimates
must account for exFAT allocation-unit rounding and directory/control overhead,
not just source apparent bytes.

Post-clear sibling verification has one narrow exFAT exception: inode-number
differences alone are allowed for the mount-root `.Spotlight-V100` and `.fseventsd`
directories. Both must remain directories with matching device, mode, size and
recorded timestamps, and every journaled deletion must remain under the exact
approved backup target. Other filesystems and user-data siblings such as `work/`
retain all recorded identity checks. Available baseline content hashes are checked;
directory metadata and deletion-journal confinement do not prove recursive content
preservation. Missing pre-clear content evidence must be reported, not invented.
A completed clear is resumed through verification only, never by repeating deletion.
Device, partition, mountpoint, target-root and descriptor-relative deletion checks
are not relaxed by this exception.

Stage 6 can explicitly opt into remount-safe, full read-only restoration validation.
It pins disk serial/model/size, partition UUID/size, filesystem UUID, mountpoint and
exact backup path; verifies the completed marker, metadata plan and sealed checksum
journal; and anchors a no-follow directory descriptor through verification. Only a
historical exFAT backup-root inode difference is permitted. The current target must
remain stable during the run, and hardware, marker and seals are rechecked before
success. This option is not available to adoption, synchronization or deletion;
their reviewed inode and descriptor-relative safeguards remain strict. Passing the
identity/seal preflight alone is not a full payload or offline restoration pass.

exFAT cannot preserve Linux ownership, modes, executable bits, hardlinks or
symlinks. Retained metadata plans record these for a separately verified Linux
restore; ACLs/xattrs need another approved preservation mechanism. See generated
`restore-verification.md` before claiming a complete filesystem backup. No restore
into production, disk reformatting, media-first migration or cleanup is implied.

## Tool Setup

```bash
# Show tool and data structure versions
crossing tool version
crossing tool version --init         # initialize/update data version

# Get or set the active project folder
crossing tool path [folder]

# Get or set the project name
crossing tool name [name]

# Manage models
crossing tool model get [annotate|segmentation|embed|frame_match]        # show current model (all or one role)
crossing tool model set {annotate,segmentation,embed,frame_match} <name> # set model for a role
crossing tool model list                                     # list models in project models/ folder
crossing tool model download <hf-repo-id> [--name <folder>] # download a model from HuggingFace
crossing tool model size [<name>]                            # show model disk usage
crossing tool model remove <name> [--confirm]                # delete a model folder

# Get or set persistent defaults (e.g. frames-per-shot for annotate)
crossing tool default get [key]
crossing tool default set <key> <value>

# Audio normalization baseline (global target LUFS, default: -23.0)
crossing tool default get audio-target-lufs
crossing tool default set audio-target-lufs -23.0

# Annotation field list (which fields appear in the index / search)
crossing tool default get fields
crossing tool default set fields "type, spatial, time_of_day, camera, shot, setting, description, humans, wearing, animals, objects, action, text"

# Atomic label fields (comma-joined items within these fields are split during annotation)
# Configure per-project in preferences/data/fields.yaml under the 'atomic' key.
crossing tool default get atomic-fields
crossing tool default set atomic-fields "humans, wearing, animals, objects, action"

# Send a test notification to verify a service is configured
crossing tool notify discord
```

## Media

Manage content: videos, subtitles, posters, and thumbnails.

```bash
# Import video files (supports individual files, multiple files, or folders)
crossing media import <file(s)|folder>
crossing media import --pick              # open GUI file/folder picker
  --media {movie,gameplay}                # destination (required)
  --optimize {universal,pi5}             # re-encode for a target platform (movie only; omit to copy as-is)
  --skip-metadata                         # skip automatic metadata fetch (movie only)
  --title <title>                         # display title (gameplay only; default: derived from filename)
  --game <slug>                           # game identifier for media_id prefix (gameplay only, required; e.g. rdr2)
  --verbose                               # print a message as each file import begins

# Movie examples:
crossing media import /path/to/video.mp4 --media movie
crossing media import /path/to/movies/ --media movie
crossing media import --pick --media movie    # GUI picker for single/multiple files or folder

# Gameplay examples:
crossing media import clip.mp4 --media gameplay --game rdr2
crossing media import /path/to/clips/ --media gameplay --game rdr2 --title "Red Dead Redemption 2"

# Remove a film and all its associated files
crossing media remove [query]             # match by filename or title words
crossing media remove --tmdb 391         # match by TMDb ID
  --media {movies,gameplay}              # media type (required)
  --confirm                              # actually delete (default is a dry run)

# Audit — report missing metadata, thumbnails, shotlists, and subtitles
crossing media audit
  --media {movies,gameplay}              # media type (default: movies)

# Update — fetch and save metadata/thumbnails for entries missing key fields
crossing media update
  --file <filename>                      # update a single file by filename
  --force                                # force re-fetch for all entries
  --media {movies,gameplay}              # media type (default: movies)

# Normalize audio — writes one scalar field (audio_gain_db) to metadata
crossing media normalize movie "Film Title"
crossing media normalize gameplay "rdr2-clip-id"
crossing media normalize --all

# Scan audio channel layouts — writes audio_channels mapping to metadata
crossing media channels movie "Film Title"
crossing media channels gameplay "rdr2-clip-id"
crossing media channels --all

# Read-only channel distribution (does not save metadata)
crossing media channels --count
crossing media channels --count --format json

# Download and manage subtitles
crossing media subtitle fetch [query]    # fetch missing subtitles from OpenSubtitles
crossing media subtitle fetch --tmdb 391
crossing media subtitle fetch --all      # fetch for all entries without a subtitle
crossing media subtitle fetch --force    # re-download even if one already exists
  --media {movies,gameplay}

crossing media subtitle list             # show subtitle status for all entries
  --media {movies,gameplay}
```

## Catalog Management

Use `crossing catalog` with the existing `get`, `set`, `update`, `count`,
`list`, `prune`, `audit` and `stats` subcommands and options. The former
`crossing metadata` command is no longer accepted. Resource metadata and storage
formats are unchanged.

```bash
# List all metadata entries
crossing catalog list
  --year 1966                       # filter by year
  --director "Sergio Leone"         # filter by director (substring)
  --fields title,year,director      # show specific fields only
  --sort year                       # sort by field
  --reverse                         # reverse sort order
  --media {movies,gameplay}         # media type (default: movies)

# Get metadata (all, by index, or by filename substring)
crossing catalog get [query]
  --media {movies,gameplay}
  --markdown                        # save output as Markdown to <project>/data/markdown/
  --open                            # open the saved Markdown file (implies --markdown)

# Set a metadata field manually
crossing catalog set '<json>'
# Example: crossing catalog set '{"filename": "Django (1966).mp4", "director": "Sergio Corbucci"}'

# Update metadata (fetch from TMDb/OpenSubtitles)
crossing catalog update
  --file <filename>                 # update single file
  --force                           # re-fetch all entries (including duration)
  --media {movies}

# Count entries
crossing catalog count
  --media {movies,gameplay}

# Remove orphaned entries (no matching video file)
crossing catalog prune
  --confirm                         # actually remove (default: dry run)
  --media {movies,gameplay}

# Audit metadata — show entries missing shotlists, subtitles, or annotations
crossing catalog audit
  --media {movies,gameplay}
```

## Shotlist Management

```bash
# List all available shotlists
crossing shotlist list
  --media {movies,gameplay}         # filter by media type
  --json                            # output as JSON

# Get shotlist data for a file
crossing shotlist get <filename>
crossing shotlist get --tmdb 391     # use TMDb ID instead of filename
  --scene 0                         # filter by scene number
  --media {movies,gameplay}

# Show specific shot data
crossing shotlist show shot <filename> <shot_index>
crossing shotlist show shot --tmdb 391 52
  --media {movies,gameplay}
  --field protagonists place actions        # extract specific fields (table output)
  --json                                    # output as JSON

# Show all shots in a scene
crossing shotlist show scene <filename> <scene_number>
crossing shotlist show scene --tmdb 391 1
  --media {movies,gameplay}
  --field protagonists actions
  --json

# Detect shot boundaries automatically using TransNetV2
crossing shotlist shot detect <filename_substring>
crossing shotlist shot detect --tmdb 391             # use TMDb ID
  --media {movies,gameplay}                          # media type (default: movies)
  --force                                            # overwrite existing shotlist
  --all                                              # process all entries in project (skips existing)
  --notify                                           # Discord notification when finished
  --notify-each                                      # Discord notification after each item (batch only)

# Examples:
crossing shotlist shot detect Django                 # find by filename substring
crossing shotlist shot detect --tmdb 10772           # find by TMDb ID
crossing shotlist shot detect "Fistful" --force      # overwrite existing
crossing shotlist shot detect --all                  # detect shots for all movies without a shotlist
crossing shotlist shot detect --all --media gameplay # detect shots for all gameplay entries
crossing shotlist shot detect --all --force          # reprocess everything
crossing shotlist shot detect --all --notify         # notify when the whole batch finishes
crossing shotlist shot detect --all --notify-each    # notify after every film in the batch

# Output CSV format:
# Ignore,Scene,Start,End,Start_Frame,End_Frame,Shot_Caption,Scene_Caption,Shot_Source,Shot_Confidence
# No,0,00:00:00.000,00:00:05.123,0,123,"","",auto,0.876

# Open the shotlist visualizer GUI
crossing visualizer shotlist
  --media {movies,gameplay}                     # media type (default: movies)

# Detect scene boundaries automatically from shot embeddings
crossing shotlist scene detect <filename_substring>
crossing shotlist scene detect --tmdb 391
  --media {movies,gameplay}         # media type (default: movies)
  --force                           # overwrite existing Scene values
  --dry-run                         # show proposed boundaries without writing
  --verbose                         # print boundary positions (shot indices)
  --all                             # process all available shotlists

# Examples:
crossing shotlist scene detect Django
crossing shotlist scene detect --tmdb 10772
crossing shotlist scene detect "Fistful" --dry-run --verbose
crossing shotlist scene detect --all
crossing shotlist scene detect --all --force
```

## Keyboard Shortcuts

See [shortcuts.md](shortcuts.md) for the full keyboard reference for all visualizers.

## Visualizers

All visualizer GUIs share the same theme and keyboard navigation keys, which are defined centrally in `tool/shortcuts.py`. They all support **Ctrl+Q** / **Ctrl+W** to close. See [shortcuts.md](shortcuts.md) for the full reference.

```bash
# Open the project launcher (default — no subcommand needed)
crossing visualizer
crossing visualizer project

# Open individual visualizers directly
crossing visualizer catalog               # browse all movies and gameplay
crossing visualizer shotlist              # inspect / edit shot boundaries and review LLM annotations
  --media {movies,gameplay}              # media type (default: movies)
  --filename <filename>                  # jump to (or load) a specific film; sends to a running
                                         # instance via IPC first, falls back to opening a new window
crossing visualizer mosaic               # interactive search-driven mosaic explorer
```

The **project** visualizer lets you:
- Set (via folder picker) and display the current project path
- Adjust annotation defaults (frames-per-shot, min-frame-interval, max-frames-per-shot)
- Select models for each role (annotate, segmentation, embed) from installed local models
- Launch any of the other visualizers from a grid (Catalog, Shotlist, Mosaic, and more)

The **Catalog** visualizer has Movies and Gameplay tabs with a thumbnail browser
and an Info inspector. Selecting a thumbnail updates its metadata.
`F2` opens or raises Catalog; `F3` opens or raises Shotlist using its existing
raise-only IPC helper, preserving the current movie, scene, shot and frame.
Explicit resource navigation remains separate. `crossing visualizer metadata`
is no longer accepted.

The **shotlist** visualizer always populates its film selector with the full list of all films in the project for the active media type, regardless of how many were specified on the command line.

## Annotate

Use an LLM to annotate shots or scenes. Requires a vision model configured via `crossing tool model set annotate <model-folder>`.

```bash
# Annotate all shots in a single film (uses configured model)
crossing annotate shot <filename_substring>
crossing annotate shot --tmdb 391
  --media {movies,gameplay}
  --model <model-folder-name>       # override configured model
  --frames-per-shot 3               # baseline frames to sample per shot (fast default)
  --min-frame-interval 4            # for long shots, sample at least 1 frame every N seconds
  --max-frames-per-shot 16          # hard cap on adaptive long-shot sampling
  --sample-mode {center,start,end}  # frame sampling position (default: center)
  --force                           # overwrite existing annotations
  --skip-existing                   # skip already-annotated shots (default: true)
  --no-skip-existing                # process all shots including already-annotated ones
  --limit N                         # process only first N shots
  --prompt-file <file>              # system prompt file
  --prompt-text <text>              # inline system prompt
  --user-prompt-file <file>         # user prompt file
  --export-csv <path>               # export annotations as CSV
  --export-md <path>                # export annotations as Markdown
  --verbose                         # print per-shot progress
  --log                             # write debug log file
  --reload-every N                  # reload model every N shots to prevent drift (default: 25)
  --notify                          # Discord notification on finish
  --notify-each                     # Discord notification after each film (batch)
  --with-frame                      # also run 'annotate frame' after each annotated movie (--all mode)
  --frame-model <model-name>        # CLIP model for best-frame detection (default: clip-vit-base-patch32)
  --no-best                         # skip automatic best-frame detection after shot annotation

# Annotate all films in project
crossing annotate shot --all
crossing annotate shot --all --force
crossing annotate shot --all --notify

# Manual annotation (provide caption text directly)
crossing annotate shot <filename> <shot_index> "caption text"
crossing annotate shot --tmdb 391 5 "Close-up of revolver"

# Annotate a specific scene with LLM
crossing annotate scene <filename> <scene_number>
crossing annotate scene --tmdb 391 2
  --model <model-folder-name>
  --frames-per-shot 3
  --min-frame-interval 4
  --max-frames-per-shot 16
  --force

# Manual scene annotation
crossing annotate scene <filename> <scene_number> "caption text"

# Remove annotations for a film
crossing annotate remove <filename_substring>
crossing annotate remove --tmdb 391
crossing annotate remove --all

# Audit annotation status across all films
crossing annotate audit
  --media {movies,gameplay}

# Validate and repair annotation JSON (fix comma-separated values in array fields)
crossing annotate validate <filename_substring>
crossing annotate validate --tmdb 391
crossing annotate validate --all
  --media {movies,gameplay}
  --dry-run                         # report issues without writing any changes

# Find the best matching frame per shot using CLIP
# Reads the 'description' field from each shot's existing annotation and selects the
# video frame that best matches it. Saves frames to media/frames/best/ and stores
# best_frame metadata in the annotation JSON. Requires a prior 'annotate shot' pass.
crossing annotate frame <filename_substring>
crossing annotate frame --tmdb 391
crossing annotate frame --all
  --media {movies,gameplay}
  --model <model-name>              # CLIP model (default: clip-vit-base-patch32)
  --force                           # re-process shots even when best_frame already exists
  --verbose                         # print per-shot progress
  --notify                          # Discord notification when batch finishes (--all)
  --notify-each                     # Discord notification after each film (--all)
```

Adaptive frame sampling notes:

- `--frames-per-shot` remains the baseline target (recommended default: `3` for speed).
- Short shots are still downsampled aggressively for performance.
- Long shots use interval-based sampling: at least one frame every `--min-frame-interval` seconds.
- Long-shot sampling is bounded by `--max-frames-per-shot`.

## Search

Search shot annotations by semantic query, field value, or vocabulary.

`crossing search` is a single flat command. `vocabulary` and `text` are special values for the positional `query` argument, not subcommands.

```bash
crossing search <query> [scope ...] [options]
```

```bash
# Semantic search across all annotation fields
crossing search "close-up of a gun"
crossing search "close-up of a gun" --all
crossing search "close-up of a gun" Django "Fistful"   # restrict to specific films
  --media {movies,gameplay}
  --field <field>                   # restrict to one annotation field (e.g. objects)
  --limit N                         # max total results
  --limit-per-item N                # max results per film

# Search within the annotation text field specifically (query = "text")
crossing search text "WANTED"
crossing search text "WANTED" --all

# List all distinct values for a given annotation field (query = "vocabulary")
crossing search vocabulary place
crossing search vocabulary place --all
crossing search vocabulary place Django              # restrict to one film
  --sort {alphabetical,count}
  --show_count                      # include occurrence counts
  --media {movies,gameplay}

# Vocabulary across all fields (outputs JSON)
crossing search vocabulary --all-fields
crossing search vocabulary --all-fields --exclude description humans

# Save vocabulary output as Markdown
crossing search vocabulary place --markdown --open
crossing search vocabulary --all-fields --markdown
```

## Index

Build and maintain the semantic search index (serialized text + embeddings) that powers `crossing search`.

```bash
# Serialize annotation JSON to per-shot text lines
crossing index serialize <filename_substring>
crossing index serialize --tmdb 391
  --shot N                          # serialize a single shot
  --save                            # write to .txt file
  --print                           # also print when --save is used
  --force                           # overwrite existing .txt
  --verbose
  --media {movies,gameplay}

# Embed serialized text into a .npy vector file
crossing index embed <filename_substring>
crossing index embed --tmdb 391
  --model <model-name>              # embedding model (default: BAAI/bge-small-en-v1.5)
  --force
  --verbose
  --media {movies,gameplay}

# Inspect annotation-driven freshness (current, dirty, or missing)
crossing index process --state --media movie
crossing index process --state --title "The Searchers"

# Reconcile one film, all dirty/missing films, or the complete media type
crossing index process --title "The Searchers" --approved-resource-edit
crossing index process --dirty --media movie --approved-resource-edit
crossing index process --all --force --media movie --approved-resource-edit
  --model <model-name>
  --verbose
  --media {movie,gameplay}

# Rebuild the corpus-stat cache used by the Project browser.
# Run this after manually editing shot annotation JSON so the Shots total and
# annotation-type breakdown (including <untyped>) reflect the edited records.
# This covers both movie and gameplay annotations in one command.
crossing index stats --force
crossing index stats --force --json       # rebuild and print the cached values as JSON

# Without --force, this is read-only: it prints the current cache or reports
# that the cache is missing/stale. It never silently rebuilds.
crossing index stats

# Existing Catalog thumbnails: image-only display colours, no annotations,
# shotlists, segmentation model or BEST-frame palette generation.
crossing index palette create --thumbnail --all --media movie
crossing index palette create --thumbnail --all --media gameplay
# Project rectangle styling is independent of these palettes; no rebuild is needed.
# Explicit semantic diagnostics remain separate, require annotated source
# imagery/models, and do not write display-colour caches:
crossing index palette create --thumbnail --media gameplay --title '<filename>' --visualize

# Inspect index status without modifying files
crossing index audit
crossing index audit <filename_substring>
crossing index audit --tmdb 391
  --verbose
  --media {movies,gameplay}

# Build the canonical structured vocabulary and derived free-text vocabulary:
# - canonical: data/vocabulary/vocabulary-<media_type>.json
# - derived:   data/vocabulary/vocabulary-<media_type>-derived.json
# The derived family retains free-text provenance and never changes annotations
# or enters the canonical structured fields.
crossing index vocabulary
crossing index vocabulary --media gameplay
crossing index vocabulary --all              # both movies and gameplay
crossing index vocabulary --family canonical  # structured fields only
crossing index vocabulary --family derived    # free-text candidates only
  --force                                    # rebuild even if cache exists

# These are separate from typed lexical search (`crossing search text ...`)
# and semantic embedding retrieval (`crossing search "..."`).

# Rebuild Illustration's queryable SQLite browse indexes (default: both families).
# The UI traverses indexed facets and page slices rather than source datasets.
crossing index illustration
crossing index illustration --media gameplay
crossing index illustration --media both       # movies and gameplay
crossing index illustration --media movie --kind silhouettes
crossing index illustration --media gameplay --kind engravings
# --kind {silhouettes,engravings,both} changes only the requested families;
# --media independently selects movie, gameplay or both. No other index is rebuilt.

# Query the canonical active Illustration population without scanning catalog JSON.
# These commands are read-only; inactive/superseded historical assets are excluded.
crossing index silhouette list saddle --field objects --sort-by pixel_area --descending
crossing index silhouette list saddle --field objects --limit 50 --cursor 50 --json
crossing index silhouette summary saddle --field objects --top-n 10 --json
crossing index silhouette rank saddle --field objects --limit 20 --json
crossing index silhouette cluster saddle --field objects --limit 20 \
  --candidates-per-cluster 10 --json
crossing index silhouette list saddle --field objects --media both --json

# Write a timestamped Markdown audit and open it with the default OS app.
crossing index untyped --source shot
crossing index untyped --source silhouettes
```

Untyped reports are written under `<project>/outputs/audits/` as
`untyped-shot-YYYY-MM-DD-HH-mm-SS.md` or
`untyped-silhouettes-YYYY-MM-DD-HH-mm-SS.md`. Each report groups item
shot IDs and parenthesized timecodes by media filename.

Manual annotation edits can affect more than one derived index. Use the command
that owns the feature you want to refresh:

| Derived data | Rebuild command |
|---|---|
| Project browser counts and Shots-by-type DATAVIS | `crossing index stats --force` |
| Semantic search text and embeddings | `crossing index process --dirty --media movie --approved-resource-edit` (or `--media gameplay`; use `--all --force` for a full rebuild) |
| Structured and derived vocabulary | `crossing index vocabulary --all --force` |
| Project Silhouettes/Engravings field distributions | `crossing index illustration --media both` |

`crossing index stats --force` reconstructs the cached summary without serializing
or re-embedding semantic-search data. Canonical statistics construction also needs
a current movie vocabulary index: rebuild affected vocabulary first if a committed
JSON edit has made it stale, including conservative invalidation after `type` edits.

Canonical vocabulary/statistics browsing consumes persisted indexes without
opening or hashing annotation/embedding source payloads. Sorting, filtering and
opening Mosaic do not dirty vocabulary; CLIP-only publication leaves it unchanged.
Committed annotation JSON edits and annotated-media membership changes stale the
dependent indexes. Full statistics also depend on embedding inventory.
Publication and actual source retrieval retain their integrity checks.

Project's Shots column checks only its annotation dependencies; Vocabulary reads
its independently validated index, not the aggregate statistics count. Rebuilding
Illustration or replacing an engraving does not suppress these unrelated columns.
The full statistics summary retains its broader freshness checks.

```bash
crossing index stats --verbose  # Explain stale dependencies; does not rebuild.
crossing index stats --json     # Same evidence as structured dependency_changes.
```

Stale reads still exit with status 1. New statistics snapshots retain named
dependency values; older snapshots report an aggregate fingerprint change with
historical component values unavailable rather than guessing which index changed.
File stamps/revisions describe dependency changes, not necessarily changed counts.

The [R2b metadata conversion](archive/index-freshness-refresh.md) is operator-confirmed
completed; its executable helpers are retired. Ordinary reads neither convert
freshness evidence nor rebuild contents.

## Engravings

### Local Qwen operator commands

Local Qwen is the primary workflow. Use the existing configured project and an
exact canonical silhouette JSON path for `SOURCE`. No extraction is needed.

```sh
# One silhouette: retain an immutable attempt without linking it
crossing engraving generate --source "$SOURCE" --verbose

# One silhouette: generate and link a successful derived engraving
crossing engraving generate --source "$SOURCE" --link --verbose

# Pending marked silhouettes in one category; omit --label for all categories
crossing engraving batch --media movie --label bird --link --verbose

# Production baseline: all pending marked movie silhouettes, contextual evidence
crossing engraving batch --verbose --notify --link
crossing engraving batch --media movie --evidence contextual --verbose --notify --link

# Silhouette-only comparison: uses its own mode-specific pending collection
crossing engraving batch --media movie --evidence silhouette --verbose --notify --link

# Link a retained completed run without inference
crossing engraving link-run --instance-id "$ID" --provider local --run-number "$RUN" \
  --expected-link-revision "$REVISION"
```

`REVISION` is zero for a mode with no current link; use the loaded current
revision when replacing one. Single-generation output reports the immutable run
path, instance ID and run number, and the linked path/revision when selected.
To link a retained run, no generation command needs to be repeated.
`isolated` and `frame` are independent links; the run records its mode.

Single-item and batch `--verbose` stream evidence preparation, model loading,
repair/engrave stage starts and actual completed diffusion steps (for example
`Repair: Steps 7/40`), alpha processing, validation and linking/retention. Loading
has no fabricated percentage or ETA. Illustration consumes the same stream in its
existing generation controls.
Batch `--notify` uses the existing Discord completion notifier, including failure
counts. It does not provide per-item notifications or guarantee delivery after
an early startup failure. Notification setup and implementation are unchanged.

Both local generation commands accept `--config FILE`, `--backend
bf16|q8|q6|q5|q4`, `--seed N`, `--steps N`, `--no-repair` and `--no-engrave`.
Defaults remain Q8, seed 42, 40 steps per stage and a 1024-square working canvas.
JSON overlays tune the existing stage/evidence/alpha/validation settings.
Project prompt overrides remain `prompts/engravings-local/repair-*.txt` and
`engrave-*.txt`; the alphabetically last file per stage wins, otherwise built-ins
apply. No prompt or algorithm change accompanies the workflow repair.

For a bounded preparation experiment, `--config FILE` may supply
`{"repair": {"prompt_template": "Prepare the particular $label ..."}}`.
This run-local template uses the existing variables and is retained in the
complete config and resolved repair-prompt provenance. It overrides only the
repair template; the engraving prompt, negative prompts, model settings and
production prompt files are untouched. Omission preserves normal prompt loading.
Omit `--link` to retain an experimental run without changing a published engraving.

Local alpha finishing runs in this order: exterior background extraction,
detached-island cleanup, then single-layer exterior white-matte removal.
Island cleanup removes detached eight-connected alpha components of
at most **16 pixels**. It always preserves the largest
component(s), diagonal attachments and every retained RGB/alpha value, including
opaque white interiors. Larger detached parts remain. This is an initial
resolution-dependent working cutoff, not a semantic guarantee for tiny object
parts. Override it through the existing `--config FILE` JSON overlay:
`{"alpha": {"max_island_area": 16}}`; use `0` to disable cleanup.
The postprocess stage records `alpha.island_cleanup.max_component_area` and
`removed_pixels` in both retained-run and canonical generation metadata.

Boundary white-matte removal is enabled by default. It runs once on visible
pixels with an eight-neighbour connection to the four-connected, canvas-edge
transparent exterior. It does not propagate into newly exposed layers or
enclosed openings. Nonboundary RGBA, opaque white interiors and pure black
contour pixels remain exact. Boundary RGB nuances are preserved rather than
forced to greyscale; partial alpha is supported. Integer unmatting preserves the
white-background composite pixel-for-pixel when applied alone, including
partial-alpha rounding. No brightness cutoff, morphology or protrusion removal
is applied by this operation.

Disable it independently through `--config FILE`:
`{"alpha": {"boundary_unmatting": false}}`. To disable both finishing operations,
use `{"alpha": {"max_island_area": 0, "boundary_unmatting": false}}`.
The postprocess `alpha.boundary_unmatting` provenance records `enabled`,
`boundary_pixels`, `changed_pixels`, `removed_pixels` (newly transparent) and
`partial_alpha_pixels` (resulting boundary pixels). Counts are zero when disabled.
As with island cleanup, the same report is retained in both run and canonical
generation metadata. Existing linked engravings are not reprocessed.

#### Subject, evidence and output

The subject is the individual object identified by the silhouette; the cinematic
frame is supporting visual evidence, not the subject to engrave. Both evidence
configurations produce an isolated catalogue object: black-and-white engraved
linework, opaque white interior and transparent exterior through the approved
E3 alpha finishing. Isolation describes the output, not a restriction on evidence.

Both local `generate` and `batch` accept:

| CLI evidence | Existing configuration | Canonical identity |
|---|---|---|
| `--evidence contextual` | `evidence.use_source_frame: true` | `frame` |
| `--evidence silhouette` | `evidence.use_source_frame: false` | `isolated` |

An explicit argument overrides that setting from `--config FILE`. Omit it to
preserve the configuration file; the existing default configuration is contextual.
No new configuration field, output mode or pipeline is introduced. Existing
directories, links and provenance retain their canonical mode names.

Contextual evidence is the Bird/Cowboy Hat production baseline: repair receives
the silhouette and exact registered source frame from the original shot video.
Silhouette-only repair receives just the extracted object. In both cases the
final engraving stage receives the repaired object, not the original frame as a
separate reference. Additional context frames are not assembled by the current
canonical path. Artistic preparation writes run-owned artifacts, never the
canonical silhouette. Prompts, model settings and evidence routing are unchanged.

**Future artistic experiment, not implemented:** test supplying the original
cinematic image directly to the final engraving stage for object fidelity,
materials/textures, fine-detail recovery and engraving quality. The frame remains
a reference for an isolated object, never the intended output composition.

Local batch selection reads active canonical `human_best` markers. With ready
browse indexes it shares Illustration's indexed pending selection; otherwise
explicit generation retains the existing canonical marker discovery.
`--media both` selects movie and gameplay targets with one shared model.
Existing generated links in the requested mode
are skipped unless `--force` is given. A forced replacement still requires the
correct link revision; for mixed revisions, generate without
`--link`, then link each exact retained run separately.
`--limit N` bounds local batch targets; `--label` limits them to an exact category.
Marking is separate from generation: Illustration's Mark/Unmark button or Enter
toggles only `human_best`, and permits multiple marked silhouettes per category.
Marked means intended for generation, not objectively best. Failed generations
and retained but unlinked experimental runs remain pending. Explicit single-item
regeneration is unchanged. Default/contextual CLI batches match
Illustration's frame-scoped Engraved/Not Engraved filter and pending counts;
silhouette-only batches use the separate `isolated` relationship.

#### Bounded local pilots and restart

Local batches now retain an atomic execution manifest and a companion review
JSON under `outputs/engravings/batches/<id>/` by default. An explicit path is
recommended for a limited, unlinked pilot:

```bash
crossing engraving batch --preflight
crossing engraving batch --limit 4 --manifest outputs/engravings/pilot/manifest.json --verbose --notify
crossing engraving batch --resume outputs/engravings/pilot/manifest.json --verbose --notify
```

Omit `--link` to preserve current publications. `--notification` aliases `--notify`.
Resume reads the same ordered canonical identities, mode and resolved configuration;
it never reruns marker discovery or reapplies `--limit`. Do not pass discovery
filters or `--force` when resuming. Configuration overrides, if supplied on resume,
must exactly match the frozen configuration. Linking policy/revision must also
match; unlinked runs do not become linked during resume.

Preflight reports CUDA availability in the actual process, model/config layout
availability and project free bytes without loading weights or downloading anything.
It is a readiness report, not a driver diagnosis or a storage-capacity guarantee.
Execution then hashes selected local model components once per invocation (including
resume), freezes implementation hashes and authenticates canonical source pairs,
resolved prompts and configuration. This may read tens of GB of local weights;
it is separate from the cheap preflight. Source-video path/size/mtime and frame
number are recorded; the exact decoded frame is hash-committed in the immutable
run. The whole source movie is not hashed on every object.

Each item has incremental attempt, stage, error, timing and registry-owned run
identity evidence. Completed artifacts are authenticated by the canonical reader
before reuse. Rejected/needs-review results are completed generation, not failures
to retry or artistic approval. Failed/incomplete items get new nonrecycled
ordinals. Explicit resume can finish a prepared immutable retention through the
existing recovery API; it abandons an owned interrupted reserved attempt before
retry. Integrity/config/input changes stop reuse rather than silently regenerating.
SIGINT is recorded; after an abrupt process loss, the last saved stage may still
say running until explicit resume reconciles it with the registry. A manifest
sidecar lock prevents concurrent execution of that manifest; it is not a resource
registry. Canonical resource locking/publication contracts remain unchanged.

Starting a new batch, even with the same `--limit`, is a **new selection**:
unlinked results remain pending in Illustration. To restart the pilot, use
`--resume`, not a repeated discovery command. The former existence-only
`is_complete` check was unreachable as a valid cache after fresh reservation and
has been removed; single-item conversion always retains a new immutable run.

The companion `manifest-review.json` connects silhouette/frame, canonical result,
run identity, automatic findings and stage timings; human decisions begin pending.
Use existing explicit `link-run` and review APIs only after human review. Semantic
or artistic quality is not certified by geometric/ink gates. No selections or
Book references are edited by unlinked generation.

Requested Discord notification occurs after normal completion/review-record
persistence or reports early startup failure/interruption. Delivery success/failure
is saved separately in `manifest-notification.json`; failed delivery is printed
and gives a nonzero CLI exit after an otherwise completed batch. HTTP/transport
errors do not print the webhook URL or response body. A hard process kill cannot
send a notification; resume is explicit. Total elapsed time means the sum of
active invocations, excluding downtime between resumes.

Future automated proposals may feed this same marking mechanism, followed by
operator unmarking and explicit generation. No automatic selection campaign or
separate candidate database is implemented by this workflow repair.

#### Recipe workflow: film evidence to flowing-line engraving

A recipe is an ordinary `--config` JSON overlay. Defaults are unchanged; without
these keys, generation behaves exactly as before.

| Key | Effect |
|---|---|
| `evidence.frame_crop_padding` | Four fractions (left, top, right, bottom) of the bbox's longest side. Repair receives this unscaled frame crop instead of the full frame |
| `repair.prompt_template`, `engrave.prompt_template` | Run-local templates; project prompt files are untouched |
| `engrave.output_size` | Engraving canvas, a multiple of 16 |
| `engrave.fit_margin_fraction` | Crops the preparation to the object plus this margin before engraving, retained as `engraving-input.png`. Line scale follows object scale |
| `engrave.shadow_lift` | `{"floor": 70, "gamma": 0.7}` raises dark tones of the engraving input so shade is drawn as spaced lines. White stays white |
| `alpha.ink_levels` | `[20, 225]` makes the finished image neutral and stretches it to black and white, keeping anti-aliased edges. Raw is unchanged |
| `alpha.clip_to_object` | Compares the engraving with its input: trims ground shadow outside the object and keeps pale areas inside it opaque. A drawing whose shape departs too far is left whole and flagged for review |
| `evidence.canvas_margin_fraction` | Empty border (0–0.4) around the silhouette on the preparation canvas. The silhouette PNG is tight, so without it there is no room to complete hidden or cut-off parts |
| `engrave.style_reference` | Project-relative `path` and required `sha256`. Always Picture 2, after the prepared object |
| `subjects` | Named text for template variables: `*`, then a label, then an exact instance ID; later entries win |
| `repair.reuse_runs` | `{instance_id: N}`: engrave the retained preparation of local run N, with no repair pass |
| `repair.preparation_images` | `{instance_id: {path, sha256, origin}}`: engrave a reviewed preparation file instead of running repair. A PNG on the working canvas; `origin` says how it was made and is kept in the run |

The style image is authenticated before a run is reserved and copied into the
immutable run. A changed file is an error. A template variable without text is an
error, never sent to the model. Each stage records `ordered_inputs`: picture
number, role, artifact name, size and pixel hash of the images actually passed.

```bash
RECIPE=outputs/engravings/recipes/flowing-line.json   # relative to the project directory
crossing engraving batch --preflight --config "$RECIPE"

# Exact objects, marked or not; repeat --instance-id. Always unlinked without --link
crossing engraving batch --instance-id "$ID" --config "$RECIPE" \
  --manifest outputs/engravings/batches/NAME/manifest.json --verbose --notify

# After an interruption or failure; the frozen recipe is read from the manifest
crossing engraving batch --resume outputs/engravings/batches/NAME/manifest.json --verbose --notify
```

`--config` and `--instance-file` accept absolute or project-relative paths;
`--manifest` and `--resume` are project-relative. For a longer fixed set use
`--instance-file FILE`: one instance ID per line, in order, followed by optional
free text. Exact selections cannot be combined with `--label` or `--limit`, and
skip marked-silhouette discovery. Adding `--preflight` resolves every selected
source and prompt and counts eligible and already linked objects, writing nothing.

A batch writes one `manifest-review-NN.png` per finished item: frame, silhouette,
preparation, style reference, raw, the finished result on white, grey and dark,
gate failures and uncertain-evidence reasons. An orange panel marks preparation
pixels outside the film silhouette: completed structure, or drift of the outline.
Contact pages and `manifest-index.html` collect all items.

**Long unattended batches.** `--max-hours H` and `--min-free-gib G` start no new
item after H hours of that invocation or below G GiB of free project storage; the
current item always finishes. A batch also stops after three consecutive item
failures, or when CUDA or the model is unavailable after a failure. The manifest
state is then `stopped`, untouched items stay `pending`, and `--resume` continues
them. Limits are not frozen, so pass them again when resuming. Implementation
files are frozen: do not edit the local engraving services before a resume. Run
it as a user service, which survives the terminal but not a logout:

```bash
TOOL=/absolute/path/to/crossing-tool
LOG=/absolute/path/to/batch-folder/execution.log
systemd-run --user --collect --unit=crossing-engraving --property=KillMode=mixed \
  --property=KillSignal=SIGINT --property=TimeoutStopSec=600 \
  --property=StandardOutput=append:$LOG --property=StandardError=append:$LOG --working-directory=$TOOL \
  $TOOL/.venv/bin/python -u cli.py engraving batch --instance-file "$SELECTION" --config "$RECIPE" \
  --manifest "$MANIFEST" --max-hours 8 --min-free-gib 10 --verbose --notify
systemctl --user stop crossing-engraving      # stop now; the current item is retried on resume
```

**Rerunning finished objects.** Unlinked results do not block a new run. Use a new
manifest with an exact selection; `--resume` would skip finished items, and
`--force` is not needed. New immutable runs are added beside the old ones.

**Wrong labels.** The label goes into the prompt. A `label` note for an exact
instance ID under `subjects` replaces it for that recipe only.

**Reviewing a preparation first.** Add `--no-engrave` to stop after repair and
retain the preparation. Its run also passes through alpha and validation, so
ignore its engraving gates and never link it. When the film cannot separate wear
from noise, that is the operator's decision: state it as text for that instance
under `subjects`. Then engrave the reviewed preparation without repeating repair:

```bash
crossing engraving generate --source "$SILHOUETTE_JSON" --config "$RECIPE" --preparation-run N --verbose
```

**Alpha only.** Reprocess any retained local run, linked or not, without a model:

```bash
crossing engraving reprocess --instance-id "$ID" --run-number N --config "$RECIPE" --verbose
```

The result is a new unlinked run. After review, use `link-run`.

Openings enclosed by the object stay opaque white: alpha removes only background
connected to the canvas edge and cannot tell an opening from white material.

#### Staged workflow: inspect and rerun each stage

Extract retains a labeled frame-evidence packet: same-shot first, recorded best,
last and quarter views, plus the first, recorded best and last of each adjacent
shot when available. Missing best frames and decode failures are recorded, not
invented. Adjacent shots are review evidence only. Same-shot context crops reuse
the source object's bounding box; they do not track motion, so review them before
using them. Same-shot crops are review-only by default: `max_context_frames`
sets the maximum, but never selects a crop on its own. After inspecting Extract,
use `reconstruct --from-run N --context-frame FRAME`, repeating the option at
most twice, to select exact retained same-shot crops. A missing crop is an error;
neighboring shots and uncropped older frames cannot be selected. The reconstruction
record lists the images actually supplied to the model.

Segment additionally retains `07-foreground-proposal.png` when a reference can
provide a coarse shape guide. It is a review-only alternative, not the mask used
for transparency. It can remove valid features or retain shadows; inspect it
before explicitly supplying an edited mask. The normal mask remains unchanged.

The same recipe can run as nine named stages. Every stage command keeps a **new,
unlinked** local run holding its result plus copies of the earlier stages. Nothing is
overwritten and no intermediate is deleted.

| Stage | Command | Output | What it does |
|---|---|---|---|
| 1 Extract | `extract` | `01-cutout.png`, `01-frame.png` | Gathers the film cut-out and frame, and the working images (`subject.png`, `mask.png`, `frame-crop.png`) |
| 2 Reconstruct | `reconstruct` | `02-reconstruction.png` | Completes the object (local model) |
| 3 Clean Reconstruction | `clean-reconstruction` | `03-reconstruction-clean.png` | Removes a grey backdrop and canvas-edge lines only |
| 4 Reference | `reference` | `04-reference.png` | Fits the object to the canvas and lightens dark tones (`fit_margin_fraction`, `shadow_lift`) |
| 5 Engrave | `engrave` | `05-engraving-raw.png` | Draws the Reference (local model). The separate **Style Reference** shows line technique only |
| 6 Clean Engraving | `clean-engraving` | `06-engraving-clean.png` | Applies `clip_to_object` and `ink_levels` |
| 7 Segment | `segment` | `07-foreground-mask.png` | White is the object, black is the exterior background |
| 8 Create Transparency | `transparency` | `08-engraving.png` | Applies the mask, crops, and softens the outer edge |
| 9 Review | `review` | review page | Shows every stage; records your decision |

```bash
# One object through every stage
crossing engraving extract --instance-id "$ID" --config "$RECIPE" --through transparency --verbose

# See the stages of run N, then record a decision (this never links anything)
crossing engraving review --instance-id "$ID" --run-number N
crossing engraving review --instance-id "$ID" --run-number N --state accepted --note "good lines"

# Try a lighter Reference without the model, look at it, then engrave it
crossing engraving reference --instance-id "$ID" --from-run N --shadow-lift 110 0.6
crossing engraving engrave --instance-id "$ID" --from-run M --through transparency --verbose

# Continue from an image you edited by hand, of the same pixel size
crossing engraving reference --instance-id "$ID" --from-run N --image edited.png --note "removed shadow"
crossing engraving segment --instance-id "$ID" --from-run N --through transparency \
  --image mask.png --note "opened the handle"
```

- `--from-run N` starts from run N and continues with its recorded recipe, unless
  `--config` gives another one. `--through STAGE` continues past the named stage. Each
  command prints its new run number and the next command.
- `extract` needs `--config`; without it the built-in defaults apply, which include no
  Style Reference, tone lift or cleanup.
- `--image` with `--note` works for stages 2, 3, 4, 6 and 7. The run marks that stage as
  supplied, not generated.
- If a stage fails, the finished ones are kept. Continue with `--from-run` and the
  printed attempt number.
- A run that stops before stage 8 has status `partial` and cannot be linked. Link a
  finished run with `link-run`, after review.
- Each stage records its input and output hashes, settings, time and, for model stages,
  seed, prompt and model. `made_in_run` names the run that produced a copied stage.

**Older runs** can be reviewed and continued. Their files are shown under the stage they
match, and stages they never saved are shown as not kept. They have no stage 3, 6 or 7
result, so start at `clean-reconstruction`, `engrave` or `clean-engraving`.

**Staged batch.** Add `--staged` to an ordinary local batch. Limits, notification,
manifest and review index work as above. `--resume` continues an unfinished object after
its last finished stage, so a failed engraving does not repeat its reconstruction. A
kept file that has changed is not reused. The time limit is checked between objects,
not between stages.

```bash
crossing engraving batch --staged --instance-file "$SELECTION" --config "$RECIPE" \
  --manifest "$MANIFEST" --max-hours 8 --min-free-gib 10 --verbose --notify
crossing engraving batch --resume "$MANIFEST" --max-hours 8 --min-free-gib 10 --verbose --notify
crossing engraving review --manifest "$MANIFEST"    # rebuild the pages, including your decisions
```

**Reading the review.** Run pages are kept under
`outputs/engravings/reviews/INSTANCE/run-NNN/`, with every decision in `decisions.json`.

| Colour | Meaning | Check |
|---|---|---|
| Orange, stage 2 | Drawn outside the film cut-out | A completed part, a drifted outline or a shadow? |
| Red, stages 3 and 6 | Removed by the cleanup | Was a real part lost? |
| Orange, stage 6 | Ink kept although it lies outside the Reference | A shadow or an invented part? |
| Violet, stage 7 | Will be transparent | Is part of the object missing? |
| Blue, stage 7 | Large blank areas kept opaque | A highlight, or a real opening? |

Limits, unchanged by this workflow:

- Stage 3 does not detect a shadow on white paper. Edit the image if you see one.
- Stage 6 removes only larger marks low in the image and clear of the object. A shadow
  that touches the object, or is already in the Reference, stays. If too much ink lies
  outside, nothing is removed and the run is flagged.
- Stage 7 cannot tell an opening from white material: enclosed white stays opaque. To
  open one, paint it black in the mask and supply the mask.
- Stage 4 lightens everything evenly. It does not remove reflections, and a lighter
  Reference does not guarantee a lighter engraving.

The single-pass `generate`, `batch` and `reprocess` commands are unchanged. Stages give
the same visible image as a single pass; the empty border can be tighter because specks
are removed before cropping.

### Explicit alternative provider

Operation, provider, model and visual evidence are independent concepts. Local
computation is the ordinary default; remote processing is never an automatic
fallback. `generate` and `batch` replace the former `local-generate` and
`local-batch` names, which are not retained as aliases. `local-download`,
`reprocess` and `link-run` are unchanged.

| Operation | Default / `--provider local` | Explicit `--provider openai` |
|---|---|---|
| `generate --source SOURCE` | Existing local Qwen single-item pipeline | Existing OpenAI single-item pipeline |
| `batch` | Existing mode-specific pending marked collection | Existing OpenAI marked-target batch |

```sh
crossing engraving generate --source "$SOURCE" --provider openai --mode frame --link
crossing engraving batch --provider openai --media movie --mode frame --link
```

OpenAI retains its existing `--mode isolated|frame|both` selection (default
`isolated`), `--model` (default `gpt-image-2`) and `--size` (default `1024x1024`).
These options are OpenAI-only. Its existing batch supports one media type at a
time, existing verbose output, `--notify` and `--notify-each`; it retains its
marked-target/run behavior rather than adopting the local pending-only workflow.
Repeated OpenAI batches can retain additional attempts even for linked objects.
No new remote generation functionality is added.

Local-only controls are `--evidence`, `--config`, `--backend`, `--seed`, `--steps`,
`--no-repair`, `--no-engrave`, single-item `--output`/`--verbose`, and batch
`--limit`/`--media both`. Incompatible provider options fail before project access.
Use local `--evidence` and its existing config overlay for the ordinary production
methodology; neither provider identity nor existing canonical modes are renamed.

### Reprocess an existing local engraving without inference

Reprocessing uses the currently linked local run's authenticated
`02-engraving-raw.png`, never its finished RGBA image. It runs only current
exterior extraction, detached-island cleanup, boundary unmatting and final
validation. No Qwen initialization, inference, source-frame extraction or
structural repair is performed. Missing raw/evidence or a checksum discrepancy
is an explicit error, never a request to regenerate.

```sh
# SOURCE is the exact canonical engraving JSON, not the silhouette JSON
crossing engraving reprocess --source "$SOURCE" --verbose

# Reprocess and replace the loaded link if validation does not reject the result
crossing engraving reprocess --source "$SOURCE" --link --verbose
```

Alternatively use `--instance-id ID --mode frame` (or `isolated`) instead of
`--source`. Identity selection defaults to `frame`; a source JSON supplies its
stored mode. `--config FILE` uses the existing JSON configuration overlay;
only its current `alpha` and `validate` settings are executed. Original model
configuration, prompts, seed, source evidence and run artifacts are preserved.

Each invocation retains a new immutable local run and prints its result and
run number, even without `--link`. Updated finishing settings, counts, validation,
timing and exact parent-run/raw checksum are recorded under
`generation.parameters.reprocessing`; original generation fields remain intact.
An automatically rejected result is retained for inspection but cannot replace
the current link. Reprocessing an already reprocessed link still starts at raw.

`--link` uses the revision loaded at the start as its canonical CAS revision.
Optionally supply `--expected-link-revision N` to require a particular revision.
Concurrent changes are not silently overwritten. Replacement preserves artistic
Selected state and silhouette identity, updates the existing engraving index
entry and leaves the linked count unchanged. No manual index rebuild is needed;
reload Illustration's browser to view externally changed links.
Without `--link`, the current engraving, review/selection and index stay untouched.
The new run may also be linked later using the existing `engraving link-run`
command with its printed run number and current expected link revision.

Operator recipes for the two existing frame engravings, using the configured
project (these are single-item commands, not batch reprocessing):

```sh
# Compañeros — Bird: retain a reprocessed preview
crossing engraving reprocess --instance-id 'tmdb_61044@f078383-f078476#0001' \
  --mode frame --verbose

# Cowboy hat: retain a reprocessed preview
crossing engraving reprocess --instance-id 'tmdb_10747@f000862-f001063#0007' \
  --mode frame --verbose

# Bird: reprocess and replace the current link
crossing engraving reprocess --instance-id 'tmdb_61044@f078383-f078476#0001' \
  --mode frame --link --verbose

# Cowboy hat: reprocess and replace the current link
crossing engraving reprocess --instance-id 'tmdb_10747@f000862-f001063#0007' \
  --mode frame --link --verbose
```

### Linking and review

An engraving becomes an Illustration through the registered pair publication
transaction:

```
data/engravings/<media_type>/<media-folder>/<field>/<label-slug>/<instance_id>/
    engraving-<mode>.json
    engraving-<mode>.png
    runs/<provider>/run-NNN/       # independently owned generation artifacts
```

`crossing index illustration` consumes committed registered publications.
Generation artifacts retain their own reservation/run identity and do not become
Illustrations merely by directory discovery. Movie media folders use the
canonical filename stem; gameplay folders use stable media identity.

The retired catalog and pre-mode-aware local-run layouts are not discovered or
converted. Illustration variants use immutable instance identity plus mode.
`mode` is `isolated` (silhouette only) or `frame` (silhouette plus the source
frame). **The generation backend is provenance, not identity** — it is recorded
in `generation.service` and mirrored to the scalar `generation_service` so the
index can filter on it. `Book` therefore cannot tell an OpenAI engraving from a
locally generated one, and does not need to.

`review_state` records human judgement and is independent of `status`:

| value | meaning |
|---|---|
| `needs_review` | automatic gates passed; structure not yet judged by a human |
| `accepted` | a human approved it |
| `rejected` | a human rejected it; the decision is recorded without deleting or unlinking the generated resource |

Automatic gates can reject an output but never accept one, so a freshly
generated engraving is always `needs_review`. It is still indexed, so it can be
inspected in Illustration before approval.

Canonical linking, replacement, review, Selected edits and removal maintain the
affected engraving relationship in its existing family/media SQLite index.
Unlinked generation does not affect that index or Project's count. No corpus
statistics rebuild is needed. A ready index remains ready; an already stale index
retains its stale warning until an explicit family-scoped refresh:
`crossing index illustration --media movie --kind engravings`. This reads
engravings and their directly associated source/annotation evidence, not the
silhouette collection.

```sh
# Inspect
crossing engraving list --backend qwen-local --review-state needs_review
crossing engraving inspect --source "$ENGRAVING"

# Inspect reports the current publication revision. Use it for review:
crossing engraving review --source "$ENGRAVING" --state accepted \
  --expected-link-revision "$REVISION" --approved-resource-edit
# --state rejected or needs_review records those decisions instead.

# Audit integrity (indexes, provenance, orphans, Book references)
crossing engraving doctor

# Remove engravings — DRY RUN by default, nothing is deleted
crossing engraving remove --instance-id 'tmdb_1@f000010-f000020#0001' --mode frame
crossing engraving remove --instance-id 'tmdb_1@f000010-f000020#0001' --mode frame --apply --approved-resource-edit

# Remove a silhouette; dependent engraving publications require explicit inclusion
crossing silhouette remove --instance-id 'tmdb_1@f000010-f000020#0001'
crossing silhouette remove --instance-id 'tmdb_1@f000010-f000020#0001' --include-engravings --apply --approved-resource-edit

# Complete an interrupted removal, without reselecting or regenerating anything
crossing silhouette remove --resume OPERATION_ID --apply --approved-resource-edit
```

Replace the example identity with a real registered instance ID. Repeat
`--instance-id` for multiple exact identities; omission never selects the corpus.
Engraving's existing media/label/title/backend/review/status filters further narrow
these selected identities. Omit its `--mode` to remove both published modes.
`--resource-registry PATH` is optional when canonical project context supplies it.

Both commands share exact-pair lifecycle planning and execution. They delete only
selected committed JSON/image payloads and their current publication rows.
Silhouette identity becomes retired; engraving-only removal leaves its silhouette
and other modes intact. Removal is terminal for a selected identity/publication
pair: future generation uses a fresh extraction identity, never recycled ordinals.
Immutable identities, allocation high-water marks, generation runs, source
annotations/frames and independent Book assets remain.

Direct Book references, selected pending operations and unresolved dependencies
block removal. Book checks read layer manifests, not image payloads. There is no
`--force` bypass or `--include-provenance` deletion of immutable run evidence.
Plans are rechecked under existing registry ownership and revision/hash CAS before
execution. Batches commit per identity; an interrupted identity resumes through the
existing publication journal using the reported operation ID (either command's
`--resume`). Before deletion starts, API recovery may cancel a prepared operation;
once installation starts it must complete forward, not reconstruct removed images.

Only touched source/media Illustration indexes become stale. Silhouette changes
also stale dependent cached statistics; text vocabulary stays unchanged.
No rebuild is implicit. Use `crossing index illustration` and, when needed,
`crossing index stats` explicitly.

`doctor` grades findings so it stays useful in automation:

| severity | meaning | examples |
|---|---|---|
| `blocking` | identity or metadata cannot be resolved | duplicate identity, unparseable `engraving.json`, malformed source path, dangling Book reference |
| `repairable` | fixed by rebuilding the index | stale/missing index, unindexed asset, generated record with no canonical PNG |
| `warning` | true but harmless or expected | stale absolute source path, legacy provenance layout, unpublished run |

A `pending` record legitimately has no canonical output, so its absence is
never reported. Its *stored inputs* are still checked, which is how engravings
carrying absolute paths from another machine are surfaced. Doctor reports facts
— the path, whether it is absolute, whether it resolves, the record status —
and never guesses a replacement.

Removing assets and rebuilding the index are deliberately separate: `remove`
only *invalidates* the index, and `crossing index illustration` is the single
mechanism that rebuilds it. A rebuild never deletes media.

`crossing index silhouette list`, `summary`, `rank`, and `cluster` are read-only
operations over the canonical active Illustration index. They share the exact same
candidate population with Illustration and MCP: `assignment_state=active`. They do not
scan the physical silhouette catalog and will report that the Illustration index is not
ready rather than exposing inactive or superseded historical records.

## Generate

Generate content from project data.

### Mosaic

Generates a contact-sheet grid image from thumbnails or shot frames.

```bash
# Mosaic of all movie thumbnails
crossing generate mosaic thumbnails --media movies --all

# Mosaic of frames matching a shot annotation search query
crossing generate mosaic search "close-up gun" --all
crossing generate mosaic search "close-up gun" Django    # restrict to one film
crossing generate mosaic search text "WANTED" --all      # restrict to annotation text field
  --field <field>                   # restrict to one annotation field
  --limit N                         # max results / tiles
  --layout {landscape,portrait}     # grid orientation (default: landscape)
  --frame_pct 0.5                   # frame position in shot (0.0=start, 1.0=end)
  --no-open                         # do not open result
  --notify                          # Discord notification when finished

# Export individual JPEG frames for each search result
crossing generate mosaic export "close-up gun" --all
  --limit N                         # max results to export
  --frame_pct 0.5
  --no-open
  --notify

# Open the interactive mosaic explorer GUI
crossing generate mosaic --visualizer

# PDF contact sheet of every shot in a movie (one frame per shot)
crossing generate mosaic shots --movie "Film Title"
crossing generate mosaic shots --all               # one PDF per movie
  --best                            # use precomputed CLIP best-frame PNGs
  --media {movies,gameplay}         # media type (default: movies)
  --output <path>                   # override output path (single movie only)
  --no-open                         # do not open result in desktop viewer
  --verbose                         # print per-frame progress
  --notify                          # Discord notification when batch finishes
  --notify-each                     # Discord notification after each movie (--all)

# PDF contact sheet grouped by scene, with title card + scene-number intertitles
crossing generate mosaic scenes --movie "Film Title"
crossing generate mosaic scenes --all              # one PDF per movie
  --best                            # use precomputed CLIP best-frame PNGs
  --media {movies,gameplay}         # media type (default: movies)
  --output <path>                   # override output path (single movie only)
  --no-open                         # do not open result in desktop viewer
  --verbose                         # print per-frame progress
  --notify                          # Discord notification when batch finishes
  --notify-each                     # Discord notification after each movie (--all)
```

**Flags (thumbnails):**

| Flag | Default | Description |
|------|---------|-------------|
| `--media` | `movies` | `movies` or `gameplay` |
| `--all` | — | Include all entries (required for now) |
| `--layout` | `landscape` | `landscape` (wider grid) or `portrait` (taller grid) |
| `--caption` | `short` | `short` (title + year) or `none` |
| `--output` | auto | Full save path override |
| `--notify` | — | Discord notification when finished |

**Flags (search / export):**

| Flag | Default | Description |
|------|---------|-------------|
| `--media` | `movies` | `movies` or `gameplay` |
| `--all` | — | Search all movies (overrides positional scopes) |
| `--field` | — | Restrict search to one annotation field |
| `--limit` | — | Max search results / tiles |
| `--layout` | `landscape` | Grid orientation: `landscape` or `portrait` |
| `--frame_pct` | `0.5` | Frame position within shot (0.0=start, 0.5=middle, 1.0=end) |
| `--output` | auto | Override output file path |
| `--no-open` | — | Do not open the result in the desktop viewer |
| `--notify` | — | Discord notification when finished |

Output is saved to `<project>/outputs/mosaics/` (`searches/` sub-folder for search results, `shots/` for shot PDFs, `scenes/` for scene PDFs).

#### Mosaic flags (shots / scenes):

| Flag | Default | Description |
|------|---------|-------------|
| `--movie` | — | Fuzzy movie title (required unless `--all` is used) |
| `--all` | — | Generate a PDF for every movie in the project |
| `--best` | — | Use precomputed CLIP best-frame PNGs instead of raw first frames |
| `--media` | `movies` | `movies` or `gameplay` |
| `--output` | auto | Full save path override (single-movie only) |
| `--no-open` | — | Skip opening the result in the desktop viewer |
| `--verbose` | — | Print per-frame loading progress |
| `--notify` | — | Discord notification when the batch finishes |
| `--notify-each` | — | Discord notification after each movie (batch only) |

### Composition

Builds a single tableau image by compositing a randomly sampled background frame against
a search-driven foreground. Uses the semantic search index.

```bash
# Build a composition with a background matching a search query
crossing generate composition "Sunrise"
crossing generate composition "close-up gun"
  --orientation {portrait,landscape}  # canvas preset (default: portrait)
  --output <path>                     # override output file path
  --no-open                           # do not open result in desktop viewer
  --notify                            # Discord notification when done
```

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--orientation` | `portrait` | `portrait` (1240×1754) or `landscape` (1920×1080) |
| `--output` | auto | Full save path override |
| `--no-open` | — | Skip opening the result in the desktop viewer |
| `--notify` | — | Discord notification when done |

Output is saved to `<project>/outputs/compositions/`.

### Cloud

Generate a word-cloud PDF from annotation text across one or all movies.

```bash
# Generate cloud for all movies, all annotation fields
crossing generate cloud

# Generate cloud for a specific movie (fuzzy match on title)
crossing generate cloud --scope "Film Title"

# Restrict to a specific annotation field
crossing generate cloud --field description
crossing generate cloud --field objects --scope "Film Title"

# Adjust word count and minimum frequency
crossing generate cloud --max-words 200 --min-count 3

# Specify output path
crossing generate cloud --output ~/Desktop/my-cloud.pdf

# Open the interactive visualizer
crossing generate cloud --visualizer
crossing visualizer cloud
```

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--scope` | all | Film title (fuzzy match) to restrict the cloud to a single movie |
| `--field` | all fields | Annotation field to use: `setting`, `description`, `objects`, `action`, `humans`, `wearing`, `animals`, `text` |
| `--media` | `movies` | Media type: `movies` or `gameplay` |
| `--max-words` | `150` | Maximum number of words to render |
| `--min-count` | `2` | Minimum word frequency to include |
| `--output` | auto | Full save path override (PDF or PNG by extension) |
| `--no-open` | — | Skip opening the result in the desktop viewer |
| `--notify` | — | Discord notification when done |
| `--visualizer` | — | Open the interactive GUI instead of saving |

Output is saved to `<project>/outputs/clouds/`.

## API Keys

```bash
# Get stored API key
crossing tool api_key get {discord,opensubtitles,tmdb}

# Set API key
crossing tool api_key set {discord,opensubtitles,tmdb} <key>
```

## Models

Download models from HuggingFace using the built-in downloader:

```bash
crossing tool model download <hf-repo-id>
crossing tool model download <hf-repo-id> --name <folder-name>  # custom folder name
```

Example:

```bash
crossing tool model download Qwen/Qwen3-VL-8B-Thinking --name quen3-vl-8b-thinking
```

Models are saved to `<project>/models/`. After downloading, set the model for a role:

```bash
crossing tool model set annotate quen3-vl-8b-thinking
```

## Discord Notifications

Long-running batch commands (`shotlist shot detect`, `annotate shot`) support optional
Discord notifications via a webhook URL.

**One-time setup:**
1. In Discord, open **Server Settings → Integrations → Webhooks → New Webhook**.
2. Name it, pick a channel, then click **Copy Webhook URL** — it will look like:
   `https://discord.com/api/webhooks/1234567890/xxxxxxxxxxxx`
3. Paste it into the CLI (this saves it to `preferences/keys/discord_api_key.txt`):
```bash
crossing tool api_key set discord https://discord.com/api/webhooks/1234567890/xxxxxxxxxxxx
```
4. Verify it was saved:
```bash
crossing tool api_key get discord
```

**Flags:**

| Flag | Behaviour |
|------|-----------|
| `--notify` | Send one message when the entire process finishes (single film or full batch) |
| `--notify-each` | Send a message after each individual film in a batch, including elapsed time |

```bash
# Notify on batch completion
crossing shotlist shot detect --all --notify

# Notify after every film + on completion
crossing annotate shot --all --notify --notify-each
crossing shotlist shot detect --all --notify --notify-each
```

## MCP Server

`mcp_server/mcp_server.py` exposes crossing data to LLMs via the [Model Context Protocol](https://modelcontextprotocol.io). This lets you query your film library directly from Claude Desktop (or any MCP-compatible client) without leaving the chat.

See [mcp.md](mcp.md) for tool reference, server setup, and client configuration.

## Retired Historical Remediation Commands

Historical silhouette provenance imports, canonical-search audit/import,
deassign/recheck, archive execution and archive-reference inspection are retired.
Historical classification selectors such as `--provenance-state` are unsupported;
there is no Valid / Questionable / Unverifiable browse filter.
Their recorded evidence and current effective assignments remain unchanged.
Use ordinary `silhouette remove` / `engraving remove` for explicitly selected
generated publications; no historical audit or archive machinery is involved.
