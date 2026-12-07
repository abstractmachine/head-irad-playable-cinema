"""Opt-in authoritative registry storage. No production activation on import.

Immutable allocation is shared with the existing identity implementation. Location, annotation
layout and publication-recovery state share that same registry. Reads use shared
locks; approved writes use exclusive locks and rollback-journal transactions.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import re
import threading

from data import resource_locations as locations
from tool.project_access import operation, project_operation
from data.media_id import parse_instance_id, parse_shot_id, INSTANCE_REGISTRATION_POLICY


def digest(path):
    hasher = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def create_storage_directory(project, path, *, exclusive=False):
    """Explicit write helper: durably create each missing directory entry."""
    relative_path(project, path)
    path = Path(path)
    pending = []
    current = path
    while not current.exists():
        pending.append(current)
        current = current.parent
    if exclusive and not pending:
        raise FileExistsError("Storage operation directory already exists")
    for directory in reversed(pending):
        directory.mkdir(exist_ok=not (exclusive and directory == path))
        sync_directory(directory.parent)


@project_operation
def _registry_metadata(project, path, *, check_integrity=False):
    path = locations.project_file(project, path)
    with path.open("rb") as stream:
        header = stream.read(100)
    if header[:16] != b"SQLite format 3\x00" or header[18:20] != b"\x01\x01":
        raise ValueError("Registry requires a committed rollback-journal SQLite snapshot")
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as database:
        meta = dict(database.execute("SELECT key,value FROM meta"))
        if meta.get("schema_version") != "1" or meta.get("project") != str(Path(project).resolve()):
            raise ValueError("Registry schema/project mismatch")
        if check_integrity and (database.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                    or database.execute("PRAGMA foreign_key_check").fetchone()):
            raise ValueError("Registry integrity/binding failure")
        return meta


def relative_path(project, path):
    """Validate prospective paths too; never creates directories."""
    root = Path(project).resolve(strict=True)
    path = Path(path)
    path = path if path.is_absolute() else root / path
    relative = path.relative_to(root)
    current = root
    for part in relative.parts:
        locations.component(part)
        current /= part
        if current.is_symlink():
            raise ValueError("Symlink storage path is forbidden")
    if not relative.parts:
        raise ValueError("Resource path must not be project root")
    return relative.as_posix()




_registry_lock_state = threading.local()
_READ_RECOVERY_QUERY = "SELECT 1 FROM publication_operations WHERE state NOT IN ('finished','rolled_back') AND (state IN ('installing','files_published') OR (kind IN ('annotation-collection','silhouettes','resource-removal') AND state='committed')) LIMIT 1"


@contextmanager
def registry_lock(project, registry, *, exclusive=False):
    with operation(project):
        with _registry_lock(project, registry, exclusive=exclusive):
            yield


@contextmanager
def _registry_lock(project, registry, *, exclusive=False):
    path = locations.project_file(project, registry)
    held = getattr(_registry_lock_state, "held", {})
    key = (os.getpid(), str(path))
    if key in held:
        if exclusive and not held[key]:
            raise ValueError("Shared registry lock cannot be implicitly upgraded")
        yield
        return
    with path.open("rb") as stream:
        header = stream.read(100)
    if header[:16] != b"SQLite format 3\x00" or header[18:20] != b"\x01\x01":
        raise ValueError("Registry requires a committed rollback-journal SQLite snapshot")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        held[key] = exclusive
        _registry_lock_state.held = held
        if not exclusive:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as database, database:
                if database.execute("SELECT 1 FROM sqlite_master WHERE name='publication_operations'").fetchone():
                    if database.execute(_READ_RECOVERY_QUERY).fetchone():
                        raise ValueError("Explicit publication recovery required before lookup")
        yield
    finally:
        held.pop(key, None)
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _install_schema(database):
    database.executescript("""
    CREATE TABLE resource_locations(
      instance_id TEXT NOT NULL REFERENCES instances(instance_id),
      kind TEXT NOT NULL CHECK(kind IN ('silhouettes','engravings')),
      mode TEXT NOT NULL CHECK((kind='silhouettes' AND mode='') OR
                              (kind='engravings' AND mode IN ('frame','isolated'))),
      layout TEXT NOT NULL CHECK(layout='media-first-v1'),
      revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0),
      record_path TEXT NOT NULL UNIQUE CHECK(record_path LIKE 'data/'||kind||'/%'),
      image_path TEXT NOT NULL UNIQUE CHECK(image_path LIKE 'data/'||kind||'/%'),
      field TEXT NOT NULL CHECK(length(trim(field))>0),
      label TEXT NOT NULL CHECK(length(trim(label))>0),
    record_sha256 TEXT NOT NULL CHECK(length(record_sha256)=64 AND record_sha256 NOT GLOB '*[^0-9a-f]*'),
    image_sha256 TEXT NOT NULL CHECK(length(image_sha256)=64 AND image_sha256 NOT GLOB '*[^0-9a-f]*'),
      PRIMARY KEY(instance_id,kind,mode),
      CHECK(substr(record_path,1,1)!='/' AND instr(record_path,char(92))=0 AND instr('/'||record_path||'/','/../')=0),
      CHECK(substr(image_path,1,1)!='/' AND instr(image_path,char(92))=0 AND instr('/'||image_path||'/','/../')=0));
    CREATE TRIGGER increasing_location_revision BEFORE UPDATE ON resource_locations
      WHEN NEW.revision!=OLD.revision+1 OR NEW.instance_id!=OLD.instance_id OR NEW.kind!=OLD.kind OR NEW.mode!=OLD.mode
      BEGIN SELECT RAISE(ABORT,'Immutable ownership or non-monotonic location revision'); END;
    CREATE TRIGGER no_location_deletion BEFORE DELETE ON resource_locations
      BEGIN SELECT RAISE(ABORT,'Use authorized resource lifecycle retirement'); END;
    CREATE TABLE adoption_exceptions(reference TEXT PRIMARY KEY,reason TEXT NOT NULL,payload TEXT NOT NULL);
    CREATE TABLE annotation_layouts(
      media_type TEXT NOT NULL CHECK(media_type IN ('movie','gameplay')),media_id TEXT NOT NULL,
      filename TEXT NOT NULL,layout TEXT NOT NULL CHECK(layout='media-first-v1'),
      revision INTEGER NOT NULL CHECK(revision>0),artifacts TEXT NOT NULL,
      PRIMARY KEY(media_type,media_id));
    CREATE TRIGGER increasing_annotation_revision BEFORE UPDATE ON annotation_layouts
      WHEN NEW.revision!=OLD.revision+1 OR NEW.media_id!=OLD.media_id OR NEW.media_type!=OLD.media_type
      BEGIN SELECT RAISE(ABORT,'Non-monotonic annotation layout revision'); END;
    CREATE TABLE publication_operations(
            operation_id TEXT PRIMARY KEY,instance_id TEXT REFERENCES instances(instance_id),
      kind TEXT NOT NULL,mode TEXT NOT NULL,state TEXT NOT NULL
        CHECK(state IN ('prepared','installing','files_published','committed','finished','rolled_back')),
      details TEXT NOT NULL);
    CREATE UNIQUE INDEX one_pending_publication ON publication_operations(instance_id,kind,mode)
      WHERE state NOT IN ('finished','rolled_back');
        CREATE INDEX historical_exclusions_by_instance ON publication_operations(instance_id)
            WHERE kind='historical-exclusion';
    CREATE TABLE classification_corrections(
      correction_id TEXT PRIMARY KEY,reference TEXT NOT NULL,before_sha256 TEXT NOT NULL,
      field TEXT NOT NULL,approval TEXT NOT NULL,details TEXT NOT NULL);
        CREATE TABLE generation_runs(
            instance_id TEXT NOT NULL REFERENCES instances(instance_id),provider TEXT NOT NULL CHECK(provider IN ('local','openai')),
            number INTEGER NOT NULL CHECK(typeof(number)='integer' AND number>0),mode TEXT NOT NULL CHECK(mode IN ('frame','isolated')),
            state TEXT NOT NULL CHECK(state IN ('reserved','failed','abandoned','prepared','complete')),run_path TEXT NOT NULL UNIQUE,
            run_sha256 TEXT NOT NULL,manifest TEXT NOT NULL,stage TEXT NOT NULL,reservation TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(instance_id,provider,number));
        CREATE TRIGGER immutable_complete_run BEFORE UPDATE ON generation_runs
            WHEN OLD.state='complete' BEGIN SELECT RAISE(ABORT,'Published generation runs are immutable'); END;
        CREATE TRIGGER no_run_deletion BEFORE DELETE ON generation_runs
            BEGIN SELECT RAISE(ABORT,'Generation reservations cannot be recycled'); END;
    """)
    database.executemany("INSERT INTO meta VALUES(?,?)", [("location_schema_version", "1"), ("storage_schema_version", "1")])


def upgrade_collection_journal(project, registry, *, approved=False):
    """Explicitly allow media-owned operations in the existing publication journal."""
    store = ResourceStore(project, registry, approved=approved)
    with store.transaction() as database:
        column = next(row for row in database.execute("PRAGMA table_info(publication_operations)")
                      if row["name"] == "instance_id")
        if not column["notnull"]:
            return {"upgraded": False}
        if database.execute("SELECT 1 FROM publication_operations WHERE state NOT IN ('finished','rolled_back')").fetchone():
            raise ValueError("Pending publication requires recovery before journal upgrade")
        database.execute("DROP INDEX one_pending_publication")
        database.execute("ALTER TABLE publication_operations RENAME TO previous_publication_operations")
        database.execute("""CREATE TABLE publication_operations(
            operation_id TEXT PRIMARY KEY,instance_id TEXT REFERENCES instances(instance_id),
            kind TEXT NOT NULL,mode TEXT NOT NULL,state TEXT NOT NULL
            CHECK(state IN ('prepared','installing','files_published','committed','finished','rolled_back')),
            details TEXT NOT NULL)""")
        database.execute("INSERT INTO publication_operations SELECT * FROM previous_publication_operations")
        database.execute("DROP TABLE previous_publication_operations")
        database.execute("""CREATE UNIQUE INDEX one_pending_publication ON publication_operations(instance_id,kind,mode)
            WHERE state NOT IN ('finished','rolled_back')""")
        database.execute("""CREATE INDEX historical_exclusions_by_instance ON publication_operations(instance_id)
            WHERE kind='historical-exclusion'""")
        return {"upgraded": True}




def _initialize_registry(project):
    """Create empty canonical storage under enrollment's exclusive project lock."""
    from services.silhouette_canonical_identity import initialize_schema
    from tool.project_access import CANONICAL_REGISTRY

    target = Path(project) / CANONICAL_REGISTRY
    if target.exists():
        metadata = _registry_metadata(project, target)
        if any(metadata.get(key) != "1" for key in ("storage_schema_version", "location_schema_version")):
            raise ValueError("Existing canonical storage schema differs")
        return target
    create_storage_directory(project, target.parent)
    descriptor, name = tempfile.mkstemp(prefix=".resources.sqlite3-initializing-", dir=target.parent)
    os.close(descriptor)
    staging = Path(name)
    try:
        with sqlite3.connect(staging) as database:
            initialize_schema(database, project)
            _install_schema(database)
            database.commit()
        with staging.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(staging, target)
        sync_directory(target.parent)
    finally:
        staging.unlink()
        sync_directory(target.parent)
    return target


class ResourceStore:
    """Explicit canonical writer, reusing the immutable allocator."""










    def __init__(self, project, registry, *, approved=False):
        if not approved:
            raise ValueError("Explicit storage write approval required")
        self.project = Path(project).resolve(strict=True)
        self.registry = locations.project_file(project, registry)
        if _registry_metadata(project, self.registry).get("storage_schema_version") != "1":
            raise ValueError("Canonical storage must be initialized before publication")

    @contextmanager
    def transaction(self):
        with registry_lock(self.project, self.registry, exclusive=True):
            database = sqlite3.connect(self.registry.as_uri() + "?mode=rw", uri=True, timeout=30)
            database.row_factory = sqlite3.Row
            database.execute("PRAGMA foreign_keys=ON")
            database.execute("PRAGMA synchronous=FULL")
            try:
                yield database
                database.commit()
            except BaseException:
                database.rollback()
                raise
            finally:
                database.close()

    def require_live_publication(self, database, instance_id, kind, mode):
        rows = database.execute(
            "SELECT details FROM publication_operations WHERE instance_id=? AND kind='resource-removal' AND state!='rolled_back'",
            (instance_id,),
        )
        if any(any(item["kind"] == kind and item["mode"] == mode for item in json.loads(row[0])["resources"]) for row in rows):
            raise ValueError("Removed publication cannot be reused; use a fresh extraction identity")

    def enable_removal(self, database):
        """Install controlled deletion authorization at an approved write boundary."""
        if database.execute("SELECT value FROM meta WHERE key='removal_schema_version'").fetchone():
            return
        database.execute("DROP TRIGGER no_location_deletion")
        database.execute("""
            CREATE TRIGGER no_location_deletion BEFORE DELETE ON resource_locations
            WHEN NOT EXISTS (
                SELECT 1 FROM publication_operations p, json_each(p.details, '$.resources') r
                WHERE p.kind='resource-removal' AND p.state='installing'
                  AND p.instance_id=OLD.instance_id
                  AND json_extract(r.value,'$.kind')=OLD.kind
                  AND json_extract(r.value,'$.mode')=OLD.mode
                  AND json_extract(r.value,'$.revision')=OLD.revision
                  AND json_extract(r.value,'$.record_path')=OLD.record_path
                  AND json_extract(r.value,'$.image_path')=OLD.image_path
                  AND json_extract(r.value,'$.record_sha256')=OLD.record_sha256
                  AND json_extract(r.value,'$.image_sha256')=OLD.image_sha256
            ) BEGIN SELECT RAISE(ABORT,'Use authorized resource lifecycle retirement'); END
        """)
        database.execute("CREATE INDEX resource_removals_by_instance ON publication_operations(instance_id) WHERE kind='resource-removal'")
        database.execute("INSERT INTO meta VALUES('removal_schema_version','1')")

    def reserve_generation_run(self, instance_id, field, label, provider, mode):
        """Select and reserve the next ordinal in the existing run table, never recycle."""
        from uuid import uuid4
        with self.transaction() as database:
            if "reservation" not in {row["name"] for row in database.execute("PRAGMA table_info(generation_runs)")}:
                raise ValueError("Next-run reservations require an explicitly upgraded registry schema; reads never upgrade storage")
            binding = locations.registered_instance(self.project, self.registry, instance_id)
            self.require_live_publication(database, instance_id, "engravings", mode)
            record = locations.find_media(self.project, binding["media_type"], media_id=binding["media_id"])
            if mode not in locations.MODES:
                raise ValueError("Unsupported generation mode")
            number = database.execute("SELECT COALESCE(MAX(number),0)+1 FROM generation_runs WHERE instance_id=? AND provider=?",
                                      (instance_id, provider)).fetchone()[0]
            path = locations.generation_run_destination(self.project, record, binding["media_type"], instance_id, field, label, provider, number) / "run.json"
            token = uuid4().hex
            database.execute("INSERT INTO generation_runs(instance_id,provider,number,mode,state,run_path,run_sha256,manifest,stage,reservation) VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (instance_id, provider, number, mode, "reserved", relative_path(self.project, path), "", "{}", "", token))
            return {"instance_id": instance_id, "provider": provider, "number": number, "mode": mode, "token": token}

    def register_extractions(self, records):
        from services.silhouette_canonical_identity import InstanceRegistry, prepare_extraction_registration
        from services.resource_validation import validate_source_classification
        with self.transaction() as database:
            database.execute("BEGIN IMMEDIATE")
            bindings = []
            for record in records:
                commitment = locations.annotation_commitment(self.project, record["filename"], record["media_type"], self.registry)
                locations.resolve_annotation(self.project, record["filename"], record["media_type"], registry=self.registry)
                if commitment is None:
                    raise ValueError("Extraction registration requires committed source annotations")
                findings = validate_source_classification(self.project, record, annotation_layout=commitment["layout"])
                if findings["state"] != "valid":
                    raise ValueError("Extraction registration classification invalid: " + json.dumps(findings))
                bindings.append(prepare_extraction_registration(record, self.project, record["registration_key"]))
            for binding in bindings:
                existing = database.execute("SELECT legacy_identity,legacy_json,registration_state FROM instances WHERE registration_key=?", (binding["registration_key"],)).fetchone()
                if existing is not None and existing["registration_state"] == "retired":
                    raise ValueError("Removed extraction identity cannot be reused")
                if existing is not None and (existing["legacy_identity"] != binding["legacy_identity"] or existing["legacy_json"] != binding["legacy_json"]):
                    raise ValueError("Conflicting immutable extraction registration")
            allocator = object.__new__(InstanceRegistry)
            allocator.database = database
            allocator.transactions = 0
            return allocator.register(bindings, manage_transaction=False)

    def register_historical_corrections(self, operation_id):
        """Allocate corrected legacy records only in an unpublished preparation store."""
        from services.silhouette_canonical_identity import InstanceRegistry, prepare_registration
        from services.resource_validation import validate_source_classification
        with self.transaction() as database:
            database.execute("BEGIN IMMEDIATE")
            operation = database.execute("SELECT details FROM publication_operations WHERE operation_id=? AND kind='classification-cohort' AND state='finished'", (operation_id,)).fetchone()
            if operation is None or database.execute("SELECT 1 FROM resource_locations LIMIT 1").fetchone():
                raise ValueError("Finished historical correction cohort and unpublished registry required")
            bindings = []
            for case in json.loads(operation[0])["cases"]:
                path = locations.project_file(self.project, case["reference"])
                record = json.loads(path.read_text())
                if record.get("field") != case["approved_field"] or digest(path.with_suffix(".png")) != case["image_sha256"]:
                    raise ValueError("Corrected classification/PNG differs from approved cohort")
                findings = validate_source_classification(self.project, record)
                if findings["state"] != "valid":
                    raise ValueError("Corrected historical source classification is invalid: " + json.dumps(findings))
                stem = Path(record["filename"]).stem
                if record.get("filename_stem", stem) != stem:
                    raise ValueError("Historical filename stem differs from source media")
                bindings.append(prepare_registration({**record, "filename_stem": stem, "path": path}, self.project))
            allocator = object.__new__(InstanceRegistry)
            allocator.database = database
            allocator.transactions = 0
            return allocator.register(bindings, manage_transaction=False)

    def finish_generation_attempt(self, reservation, state):
        if state not in ("failed", "abandoned"):
            raise ValueError("Only failed/abandoned attempts use this lifecycle operation")
        with self.transaction() as database:
            row = database.execute("SELECT state,reservation FROM generation_runs WHERE instance_id=? AND provider=? AND number=?",
                                   (reservation["instance_id"], reservation["provider"], reservation["number"])).fetchone()
            if row is None or row["reservation"] != reservation["token"] or row["state"] not in ("reserved", state):
                raise ValueError("Attempt ownership/state mismatch")
            database.execute("UPDATE generation_runs SET state=? WHERE instance_id=? AND provider=? AND number=?",
                             (state, reservation["instance_id"], reservation["provider"], reservation["number"]))

    def commit_location(self, database, binding, kind, mode, paths, metadata, expected_revision, *, operation_id):
        """Internal CAS commit; publication service owns pair validation/installation."""
        self.require_live_publication(database, binding["instance_id"], kind, mode)
        if database.execute("SELECT 1 FROM publication_operations WHERE instance_id=? AND kind='historical-exclusion'", (binding["instance_id"],)).fetchone():
            raise ValueError("Historically excluded resource cannot be published")
        record_path = relative_path(self.project, paths["metadata"])
        image_path = relative_path(self.project, paths["image"])
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("Expected revision must be a nonnegative integer")
        operation = database.execute("SELECT * FROM publication_operations WHERE operation_id=?", (operation_id,)).fetchone()
        if (operation is None or operation["state"] != "files_published" or operation["instance_id"] != binding["instance_id"]
                or operation["kind"] != kind or operation["mode"] != mode):
            raise ValueError("Location commit requires its verified publication operation")
        details = json.loads(operation["details"])
        if (details["record_path"] != record_path or details["image_path"] != image_path or details["metadata"] != metadata
                or details["expected_revision"] != expected_revision or digest(paths["metadata"]) != details["record_sha256"]
                or digest(paths["image"]) != details["image_sha256"]):
            raise ValueError("Location commit differs from installed publication")
        previous = database.execute("SELECT revision FROM resource_locations WHERE instance_id=? AND kind=? AND mode=?",
                                    (binding["instance_id"], kind, mode)).fetchone()
        if (previous[0] if previous else 0) != expected_revision:
            raise ValueError("Location revision changed; explicit replacement review required")
        statement = (
            "INSERT INTO resource_locations VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(instance_id,kind,mode) DO UPDATE SET revision=excluded.revision, "
            "record_path=excluded.record_path,image_path=excluded.image_path, "
            "field=excluded.field,label=excluded.label, "
            "record_sha256=excluded.record_sha256,image_sha256=excluded.image_sha256"
        )
        values = (binding["instance_id"], kind, mode, "media-first-v1", expected_revision + 1,
                  record_path, image_path, metadata["field"], metadata["label"],
                  details["record_sha256"], details["image_sha256"])
        database.execute(statement, values)
        return expected_revision + 1

    def commit_annotation_update(self, database, operation_id):
        """Commit only the installed collection named by its publication intent."""
        operation = database.execute("SELECT * FROM publication_operations WHERE operation_id=?", (operation_id,)).fetchone()
        if operation is None or operation["kind"] != "annotation-collection" or operation["state"] != "files_published":
            raise ValueError("Collection commit requires its files_published operation")
        details = json.loads(operation["details"])
        current = database.execute("SELECT * FROM annotation_layouts WHERE media_type=? AND media_id=?",
                                   (details["media_type"], details["media_id"])).fetchone()
        if ((current is None and (details["expected_revision"] != 0 or details["before"]))
                or (current is not None and (current["revision"] != details["expected_revision"]
                or current["layout"] != details["layout"] or current["filename"] != details["filename"]
                or json.loads(current["artifacts"]) != details["before"]))):
            raise ValueError("Concurrent collection revision/hash conflict")
        for suffix, sha in details["artifacts"].items():
            path = locations.annotation_path(self.project, details["filename"], details["media_type"], suffix, layout=details["layout"])
            if digest(locations.project_file(self.project, path)) != sha:
                raise ValueError("Collection commit differs from installed publication")
        if current is None:
            updated = database.execute("INSERT INTO annotation_layouts VALUES(?,?,?,?,?,?)",
                                       (details["media_type"], details["media_id"], details["filename"], details["layout"],
                                        1, json.dumps(details["artifacts"])))
        else:
            updated = database.execute("UPDATE annotation_layouts SET revision=revision+1,artifacts=? WHERE media_type=? AND media_id=? AND revision=?",
                                       (json.dumps(details["artifacts"]), details["media_type"], details["media_id"], details["expected_revision"]))
        if updated.rowcount != 1:
            raise ValueError("Concurrent collection revision conflict")
        return details["expected_revision"] + 1

    def commit_annotation_layout(self, record, media_type, layout, *, expected_revision=0, required=(".annotations.json",)):
        """Explicit collection commit, no file moves, rewrites or regeneration."""
        if type(expected_revision) is not int or expected_revision < 0 or not required:
            raise ValueError("Annotation commitment requires an explicit nonnegative revision and required artifact set")
        with self.transaction() as database:
            authoritative = locations.find_media(self.project, media_type, media_id=record["media_id"])
            if record != authoritative:
                raise ValueError("Annotation metadata binding is stale")
            collection = locations.annotation_artifacts(self.project, record, media_type, layout=layout, required=required)
            if collection["missing_required"]:
                raise ValueError("Missing required annotation artifacts")
            from services.resource_validation import validate_annotation_classifications
            entries = json.loads(collection["expected"][".annotations.json"].read_text())
            if not isinstance(entries, list):
                raise ValueError("Annotation commitment requires a shot list")
            for entry in entries:
                shot = entry.get("shot", {}) if isinstance(entry, dict) else {}
                annotation = shot.get("annotation", {}) if isinstance(shot, dict) else {}
                findings = validate_annotation_classifications(annotation)
                if findings:
                    raise ValueError("Annotation classification validation failed: " + json.dumps(findings))
            previous = database.execute("SELECT revision,artifacts FROM annotation_layouts WHERE media_type=? AND media_id=?",
                                        (media_type, record["media_id"])).fetchone()
            if (previous[0] if previous else 0) != expected_revision:
                raise ValueError("Annotation layout revision changed")
            artifacts = {suffix: digest(path) for suffix, path in collection["existing"].items()}
            if previous is not None:
                raise ValueError("Registered collection edits require controlled artifact publication, not layout adoption")
            database.execute("INSERT INTO annotation_layouts VALUES(?,?,?,?,?,?)",
                             (media_type, record["media_id"], record["filename"], layout, expected_revision + 1, json.dumps(artifacts)))
            return {"layout": layout, "revision": expected_revision + 1, "artifacts": artifacts}