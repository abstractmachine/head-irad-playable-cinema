import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from services.engraving_paths import read_engraving_meta
from data.resource_storage import ResourceStore
from services.silhouette_canonical_identity import InstanceRegistry, RESEARCH, prepare_registration
from data import resource_locations as locations
from data.resource_storage import digest
from services.resource_publication import publish_resource, publish_generation_run, recover_publication, publication_status
from services.resource_validation import validate_metadata
from services.resource_resolution import resolve_silhouette, resolve_engraving
from services.resource_corrections import propose_missing_field, apply_missing_field, correction_status














@pytest.fixture
def writable(tmp_path):
    from PIL import Image
    from tool.project_access import enroll, canonical_registry
    from services.resource_publication import publish_annotation_collection
    enroll(tmp_path, approved=True)
    registry = canonical_registry(tmp_path)
    media = {"filename": "film.mp4", "media_id": "tmdb_1"}
    metadata = tmp_path / "data/metadata/movie.json"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(json.dumps({"media": [media]}))
    record = {**media, "media_type": "movie", "filename_stem": "film",
              "shot_id": "tmdb_1@f000010-f000020", "frame": 12, "field": "objects", "label": "field"}
    annotation = locations.annotation_destination(tmp_path, media, "movie")
    annotation.parent.mkdir(parents=True)
    annotation.write_text(json.dumps([{"shot": {"shot_id": record["shot_id"], "annotation": {"objects": ["field"]},
                                                 "best_frame": {"frame": 12, "score": 0.8, "method": "semantic"}}}]))
    store = ResourceStore(tmp_path, registry, approved=True)
    store.commit_annotation_layout(media, "movie", "media-first-v1")
    instance = store.register_extractions([{**record, "registration_key": "1" * 64}])[0][1]
    image = tmp_path / "input.png"
    Image.new("RGBA", (2, 2), (20, 30, 40, 255)).save(image)
    content = {**record, "publication_contract": "media-first-v1", "resource_kind": "silhouettes", "instance_id": instance,
               "bbox": [0, 0, 2, 2], "frame_size": [2, 2], "mask_area": 4, "sam_model": "fixture-sam",
               "frame_match_model": "fixture-clip", "source_frame": "frame:12"}
    return tmp_path, registry, instance, content, image


def pending_id(registry):
    with sqlite3.connect(registry) as database:
        return database.execute("SELECT operation_id FROM publication_operations WHERE state NOT IN ('finished','rolled_back')").fetchone()[0]


@pytest.mark.parametrize("values,valid", [
    (["fur hat"], True), (["fur", "hat"], False), (["fur"], False),
    (["hat"], False), (["large fur hat"], False), ([" Fur  Hat "], True),
])
def test_registered_extraction_plan_requires_exact_source_concept(writable, values, valid):
    from services.silhouette_catalog import extract_registered_plan
    project, registry, instance, content, image = writable
    entries = [{"shot": {"shot_id": content["shot_id"], "annotation": {"objects": values}}}]
    publish_fixture_collection(project, registry, {".annotations.json": json.dumps(entries).encode()})
    call = lambda: extract_registered_plan(
        project, {content["shot_id"]: {"registration_keys": ["2" * 64]}},
        "fur hat", "objects", registry=registry, dry_run=True,
    )
    if valid:
        assert call()["total_shots"] == 1
    else:
        with pytest.raises(ValueError, match="classification invalid"):
            call()


def test_engraving_best_source_selection_preserves_complete_concept(writable):
    from services.engraving_batch import scan_best_silhouettes
    project, registry, instance, content, image = writable
    labels = ["fur hat", "fur", "hat", "large fur hat"]
    entries = [{"shot": {"shot_id": content["shot_id"], "annotation": {"objects": labels}}}]
    publish_fixture_collection(project, registry, {".annotations.json": json.dumps(entries).encode()})
    for number, label in enumerate(labels, 2):
        record = {**content, "label": label, "human_best": True}
        identity = ResourceStore(project, registry, approved=True).register_extractions(
            [{**record, "registration_key": str(number) * 64}])[0][1]
        publish_resource(project, registry, identity, "silhouettes", {**record, "instance_id": identity}, image, approved=True)
    selected = scan_best_silhouettes(project, label="fur hat", registry=registry)
    assert [item["label"] for item in selected] == ["fur hat"]


def test_classification_association_cannot_authorize_substring_label(writable):
    from services.resource_validation import validate_source_classification, validate_annotation_classifications
    project, registry, instance, content, image = writable
    entries = [{"shot": {"shot_id": content["shot_id"], "annotation": {"objects": ["large fur hat"]}}}]
    publish_fixture_collection(project, registry, {".annotations.json": json.dumps(entries).encode()})
    findings = validate_source_classification(project, {
        **content, "label": "fur hat", "source_annotation_value": "large fur hat",
    })
    assert findings["state"] == "invalid"
    assert validate_annotation_classifications({
        "objects": ["large fur hat"], "classification": {"field": "objects", "label": "fur hat"},
    }) == [{"path": "annotation.classification", "state": "invalid",
            "message": "classification differs from source field vocabulary"}]


def publish_fixture_collection(project, registry, changes):
    from services.resource_publication import publish_annotation_collection
    commitment = locations.annotation_commitment(project, "film.mp4", "movie", registry)
    publish_annotation_collection(project, registry, "film.mp4", "movie", changes,
                                  expected_revision=commitment["revision"],
                                  expected_hashes=commitment["artifacts"], approved=True)
    return locations.annotation_commitment(project, "film.mp4", "movie", registry)


@pytest.mark.parametrize("media_type,media_id", [("movie", "tmdb_1"), ("gameplay", "game_fixture")])
@pytest.mark.parametrize("boundary", [None, "prepared", ".annotations.json-installed", "before-commit"])
def test_first_annotation_publication_uses_canonical_journal(tmp_path, media_type, media_id, boundary):
    from tool.project_access import enroll, canonical_registry
    from services.resource_publication import publish_annotation_collection

    enroll(tmp_path, approved=True)
    registry = canonical_registry(tmp_path)
    metadata = tmp_path / "data/metadata" / f"{media_type}.json"
    metadata.parent.mkdir(parents=True)
    media = {"filename": "film.mp4", "media_id": media_id}
    metadata.write_text(json.dumps({"media": [media]}))
    entries = [{"shot": {"shot_id": f"{media_id}@f000010-f000020", "annotation": {"objects": ["wagon"]}}}]
    payload = {".annotations.json": json.dumps(entries).encode()}

    def interrupt(state):
        if state == boundary:
            raise RuntimeError("first publication interrupted")

    if boundary:
        with pytest.raises(RuntimeError, match="first publication interrupted"):
            publish_annotation_collection(tmp_path, registry, "film.mp4", media_type, payload,
                                          expected_revision=0, expected_hashes={}, approved=True, interrupt=interrupt)
        recover_publication(tmp_path, registry, pending_id(registry), approved=True)
    else:
        publish_annotation_collection(tmp_path, registry, "film.mp4", media_type, payload,
                                      expected_revision=0, expected_hashes={}, approved=True)
    commitment = locations.annotation_commitment(tmp_path, "film.mp4", media_type, registry)
    assert commitment["revision"] == 1
    assert json.loads(locations.resolve_annotation(tmp_path, "film.mp4", media_type, registry=registry).read_text()) == entries
    with pytest.raises(ValueError, match="conflict"):
        publish_annotation_collection(tmp_path, registry, "film.mp4", media_type, payload,
                                      expected_revision=0, expected_hashes={}, approved=True)
    assert not (tmp_path / "data/silhouettes/catalog").exists()
    assert not (tmp_path / "data/engravings/catalog").exists()


def test_embedding_only_publication_keeps_text_indexes_and_resources_clean(writable, monkeypatch):
    import io
    import numpy as np
    from unittest.mock import Mock
    from services import resource_publication, illustration_index, vocabulary_index, derived_vocabulary

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    vocabulary_index.build_vocabulary_index(project, registry=registry, force=True)
    derived_vocabulary.build_derived_vocabulary(project, registry=registry, force=True)
    invalidation = Mock(wraps=illustration_index.invalidate_index)
    dirtying = Mock(wraps=resource_publication.mark_media_resources_dirty)
    monkeypatch.setattr(illustration_index, "invalidate_index", invalidation)
    monkeypatch.setattr(resource_publication, "mark_media_resources_dirty", dirtying)
    commitment = locations.annotation_commitment(project, "film.mp4", "movie", registry)
    buffer = io.BytesIO()
    np.save(buffer, np.ones((1, 2), dtype=np.float32))
    resource_publication.publish_annotation_collection(
        project, registry, "film.mp4", "movie", {".annotations.npy": buffer.getvalue()},
        expected_revision=commitment["revision"], expected_hashes=commitment["artifacts"], approved=True,
    )
    invalidation.assert_not_called()
    dirtying.assert_not_called()
    assert not vocabulary_index.vocabulary_cache_is_stale(project, registry=registry)
    assert not derived_vocabulary.derived_vocabulary_is_stale(project, registry=registry)
    assert resolve_silhouette(project, instance, registry=registry)["revision"] == 1


def test_initial_collection_without_annotation_json_is_rejected(writable):
    from services.resource_publication import publish_annotation_collection

    project, registry, *_ = writable
    metadata = project / "data/metadata/gameplay.json"
    metadata.write_text(json.dumps({"media": [{"filename": "game.mp4", "media_id": "game_fixture"}]}))
    with pytest.raises(ValueError, match="requires annotation JSON"):
        publish_annotation_collection(project, registry, "game.mp4", "gameplay", {".annotations.npy": b"invalid"},
                                      expected_revision=0, expected_hashes={}, approved=True)
    assert locations.annotation_commitment(project, "game.mp4", "gameplay", registry) is None


def test_first_manual_annotation_uses_existing_publication_service(writable):
    from data.annotate import annotate_manual

    project, registry, *_ = writable
    metadata = project / "data/metadata/gameplay.json"
    metadata.write_text(json.dumps({"media": [{"filename": "game.mp4", "media_id": "game_fixture"}]}))
    shot_id = "game_fixture@f000010-f000020"
    result = annotate_manual(project, "game.mp4", "gameplay", [shot_id], "A wagon waits.",
                             registry=registry, approved=True, expected_revision=0, expected_hashes={})
    assert result["revision"] == 1
    entries = json.loads(locations.resolve_annotation(project, "game.mp4", "gameplay", registry=registry).read_text())
    assert entries[0]["shot"]["annotation"]["description"] == "A wagon waits."


@pytest.mark.parametrize("boundary", ["prepared", "image-installed", "metadata-installed", "before-commit", "committed"])
def test_publication_process_exit_recovers_from_durable_journal(writable, boundary):
    import subprocess
    import sys
    project, registry, instance, content, image = writable
    annotation = locations.annotation_path(project, "film.mp4", "movie")
    before = annotation.read_bytes(), image.read_bytes()
    child = '''
import json
import os
import sys
from services.resource_publication import publish_resource
project, registry, instance, content, image, boundary = sys.argv[1:]
def interrupt(state):
    if state == boundary:
        os._exit(73)
publish_resource(project, registry, instance, "silhouettes", json.loads(content), image,
                 approved=True, interrupt=interrupt)
raise RuntimeError("fault boundary was not reached")
'''
    result = subprocess.run([sys.executable, "-c", child, str(project), str(registry), instance,
                             json.dumps(content), str(image), boundary], capture_output=True, text=True, timeout=30)
    assert result.returncode == 73, result.stderr
    operation = pending_id(registry)
    with sqlite3.connect(registry) as database:
        assert database.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert database.execute("SELECT count(*) FROM instances").fetchone()[0] == 1
    if boundary != "prepared":
        with pytest.raises(ValueError, match="recovery"):
            resolve_silhouette(project, instance, registry=registry)
    for repeat in range(2):
        assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["record"]["instance_id"] == instance and current["revision"] == 1
    assert current["image"].read_bytes() == image.read_bytes()
    assert before == (annotation.read_bytes(), image.read_bytes())


@pytest.mark.parametrize("boundary", ["prepared", "image-installed"])
@pytest.mark.parametrize("member", ["record_path", "image_path"])
def test_interrupted_publication_refuses_changed_destination(writable, boundary, member):
    project, registry, instance, content, image = writable
    def interrupt(state):
        if state == boundary:
            raise RuntimeError("qualification interruption")
    with pytest.raises(RuntimeError, match="qualification interruption"):
        publish_resource(project, registry, instance, "silhouettes", content, image,
                         approved=True, interrupt=interrupt)
    operation = pending_id(registry)
    with sqlite3.connect(registry) as database:
        details = json.loads(database.execute("SELECT details FROM publication_operations WHERE operation_id=?", (operation,)).fetchone()[0])
        bindings = database.execute("SELECT instance_id,registration_key FROM instances").fetchall()
    target = project / details[member]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"unrelated changed destination")
    with pytest.raises(ValueError, match="destination changed"):
        recover_publication(project, registry, operation, approved=True)
    assert target.read_bytes() == b"unrelated changed destination"
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT instance_id,registration_key FROM instances").fetchall() == bindings
        assert database.execute("SELECT count(*) FROM resource_locations").fetchone()[0] == 0
        assert database.execute("SELECT state FROM publication_operations WHERE operation_id=?", (operation,)).fetchone()[0] in ("prepared", "installing")


@pytest.mark.parametrize("member", ["record_path", "image_path"])
def test_publication_rollback_refuses_changed_replacement(writable, member):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    def interrupt(state):
        if state == "image-installed":
            raise RuntimeError("qualification interruption")
    with pytest.raises(RuntimeError, match="qualification interruption"):
        publish_resource(project, registry, instance, "silhouettes", {**content, "confidence": 0.8}, image,
                         approved=True, expected_revision=1, interrupt=interrupt)
    operation = pending_id(registry)
    with sqlite3.connect(registry) as database:
        details = json.loads(database.execute("SELECT details FROM publication_operations WHERE operation_id=?", (operation,)).fetchone()[0])
    target = project / details[member]
    target.write_bytes(b"independently changed replacement")
    with pytest.raises(ValueError, match="destination changed"):
        recover_publication(project, registry, operation, approved=True, action="rollback")
    assert target.read_bytes() == b"independently changed replacement"
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT state FROM publication_operations WHERE operation_id=?", (operation,)).fetchone()[0] == "installing"
        assert database.execute("SELECT revision FROM resource_locations").fetchone()[0] == 1


def test_committed_publication_explicitly_blocks_pair_rollback(writable):
    project, registry, instance, content, image = writable
    def interrupt(state):
        if state == "committed":
            raise RuntimeError("qualification committed boundary")
    with pytest.raises(RuntimeError, match="committed boundary"):
        publish_resource(project, registry, instance, "silhouettes", content, image,
                         approved=True, interrupt=interrupt)
    operation = pending_id(registry)
    with pytest.raises(ValueError, match="Committed publication"):
        recover_publication(project, registry, operation, approved=True, action="rollback")
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT revision FROM resource_locations").fetchone()[0] == 1
        assert database.execute("SELECT state FROM publication_operations").fetchone()[0] == "committed"
    assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"


@pytest.mark.parametrize("action", ["complete", "rollback"])
def test_canonical_admission_preserves_ordinary_publication_recovery(writable, action):
    from tool import project_access as access

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    with sqlite3.connect(registry) as database:
        identities = database.execute("SELECT instance_id,registration_key FROM instances").fetchall()

    def interrupt(state):
        if state == "image-installed":
            raise RuntimeError("ordinary publication interrupted")

    with pytest.raises(RuntimeError, match="ordinary publication interrupted"):
        publish_resource(project, registry, instance, "silhouettes", {**content, "confidence": 0.8}, image,
                         expected_revision=1, approved=True, interrupt=interrupt)
    with pytest.raises(ValueError, match="publication recovery"):
        access.canonical_registry(project)
    operation = pending_id(registry)
    result = recover_publication(project, registry, operation, approved=True, action=action)
    assert result["state"] == ("finished" if action == "complete" else "rolled_back")
    assert access.canonical_registry(project) == registry
    resolved = resolve_silhouette(project, instance, registry=registry)
    assert resolved["revision"] == (2 if action == "complete" else 1)
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT instance_id,registration_key FROM instances").fetchall() == identities




@pytest.mark.parametrize("fault", ["directory", "metadata", "stage_copy", "install_copy", "registry_commit", "invalidation", "cleanup", "journal_prepare", "journal_install", "journal_finish"])
@pytest.mark.parametrize("failure", ["enospc", "permission"])
def test_publication_filesystem_fault_is_durable_and_retryable(writable, monkeypatch, fault, failure):
    import errno
    from contextlib import contextmanager
    from services import resource_publication as publication
    from services import illustration_index
    from data import annotate
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    original = resolve_silhouette(project, instance, registry=registry)
    before = original["metadata"].read_bytes(), original["image"].read_bytes()
    legacy = project / "data/silhouettes/catalog"
    assert not legacy.exists()
    with sqlite3.connect(registry) as database:
        identities = database.execute("SELECT * FROM instances").fetchall()
        reservations = database.execute("SELECT * FROM shots").fetchall()
    changed = {**content, "confidence": 0.75}
    raised = False
    def fail():
        nonlocal raised
        raised = True
        raise OSError(errno.ENOSPC if failure == "enospc" else errno.EACCES, "qualification fault")
    with monkeypatch.context() as patch:
        if fault == "directory":
            patch.setattr(publication, "create_storage_directory", lambda *args, **kwargs: fail())
        elif fault == "metadata":
            patch.setattr(annotate, "atomic_write_text", lambda *args, **kwargs: fail())
        elif fault in ("stage_copy", "install_copy"):
            copy = publication._copy
            def failing_copy(source, destination):
                if (fault == "stage_copy" and destination.name == "new.png"
                        or fault == "install_copy" and destination.name.startswith(".publication-")):
                    destination.write_bytes(b"incomplete fixture write")
                    fail()
                return copy(source, destination)
            patch.setattr(publication, "_copy", failing_copy)
        elif fault == "registry_commit":
            patch.setattr(ResourceStore, "commit_location", lambda *args, **kwargs: fail())
        elif fault == "invalidation":
            patch.setattr(illustration_index, "invalidate_index", lambda *args, **kwargs: fail())
        elif fault == "cleanup":
            patch.setattr(publication, "_cleanup", lambda *args, **kwargs: fail())
        else:
            transaction = ResourceStore.transaction
            class FaultConnection:
                def __init__(self, database):
                    self.database = database
                def __getattr__(self, name):
                    return getattr(self.database, name)
                def execute(self, statement, *args, **kwargs):
                    matches = (fault == "journal_prepare" and statement.startswith("INSERT INTO publication_operations")
                               or fault == "journal_install" and "SET state='installing'" in statement
                               or fault == "journal_finish" and "SET state='finished'" in statement)
                    if matches:
                        fail()
                    return self.database.execute(statement, *args, **kwargs)
            @contextmanager
            def faulty_transaction(store):
                with transaction(store) as database:
                    yield FaultConnection(database)
            patch.setattr(ResourceStore, "transaction", faulty_transaction)
        with pytest.raises(OSError) as error:
            publish_resource(project, registry, instance, "silhouettes", changed, image,
                             expected_revision=1, approved=True)
        assert error.value.errno == (errno.ENOSPC if failure == "enospc" else errno.EACCES)
    assert raised
    rows = publication_status(project, registry, instance_id=instance)
    operation = next((row for row in rows if row["details"]["metadata"].get("confidence") == 0.75), None)
    if operation is None or operation["state"] == "prepared":
        current = resolve_silhouette(project, instance, registry=registry)
        assert (current["metadata"].read_bytes(), current["image"].read_bytes()) == before
    elif operation["state"] in ("installing", "files_published", "committed"):
        with pytest.raises(ValueError, match="recovery"):
            resolve_silhouette(project, instance, registry=registry)
    else:
        assert operation["state"] == "finished"
    if operation is None:
        publish_resource(project, registry, instance, "silhouettes", changed, image,
                         expected_revision=1, approved=True)
    else:
        for repeat in range(2):
            assert recover_publication(project, registry, operation["operation_id"], approved=True)["state"] == "finished"
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["record"]["confidence"] == 0.75 and current["revision"] == 2
    assert current["image"].read_bytes() == before[1]
    assert not legacy.exists()
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT * FROM instances").fetchall() == identities
        assert database.execute("SELECT * FROM shots").fetchall() == reservations
        assert database.execute("SELECT count(*) FROM publication_operations WHERE state!='finished'").fetchone()[0] == 0


def test_collection_journal_supports_media_without_instance(writable):
    from data.resource_storage import upgrade_collection_journal
    project, registry, instance, content, image = writable
    with pytest.raises(ValueError, match="approval"):
        upgrade_collection_journal(project, registry)
    assert upgrade_collection_journal(project, registry, approved=True) == {"upgraded": False}
    with ResourceStore(project, registry, approved=True).transaction() as database:
        database.execute("INSERT INTO publication_operations VALUES(?,?,?,?,?,?)",
                         ("collection-probe", None, "annotation-collection", "", "finished", "{}"))


@pytest.mark.parametrize("state", ["finished", "prepared"])
def test_existing_collection_journal_upgrade_preserves_rows(writable, state):
    from data.resource_storage import upgrade_collection_journal
    project, registry, instance, content, image = writable
    with sqlite3.connect(registry) as database:
        schema = database.execute("SELECT sql FROM sqlite_master WHERE name='publication_operations'").fetchone()[0]
        database.execute("DROP TABLE publication_operations")
        database.execute(schema.replace("instance_id TEXT REFERENCES", "instance_id TEXT NOT NULL REFERENCES"))
        database.execute("CREATE UNIQUE INDEX one_pending_publication ON publication_operations(instance_id,kind,mode) WHERE state NOT IN ('finished','rolled_back')")
        database.execute("INSERT INTO publication_operations VALUES(?,?,?,?,?,?)", ("existing", instance, "silhouettes", "", state, '{"evidence":"retained"}'))
    if state == "prepared":
        with pytest.raises(ValueError, match="recovery"):
            upgrade_collection_journal(project, registry, approved=True)
    else:
        assert upgrade_collection_journal(project, registry, approved=True) == {"upgraded": True}
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT * FROM publication_operations").fetchone() == ("existing", instance, "silhouettes", "", state, '{"evidence":"retained"}')
        assert next(row for row in database.execute("PRAGMA table_info(publication_operations)") if row[1] == "instance_id")[3] == int(state == "prepared")


def test_registered_layout_cannot_bypass_publication(writable):
    project, registry, instance, content, image = writable
    store = ResourceStore(project, registry, approved=True)
    media = locations.find_media(project, "movie", filename="film.mp4")
    locations.annotation_commitment(project, media['filename'], 'movie', registry)
    with pytest.raises(ValueError, match="controlled artifact publication"):
        store.commit_annotation_layout(media, "movie", "media-first-v1", expected_revision=1)
    locations.annotation_path(project, "film.mp4", "movie").write_text("[]")
    with pytest.raises(ValueError, match="controlled artifact publication"):
        store.commit_annotation_layout(media, "movie", "media-first-v1", expected_revision=1)


def test_registered_annotation_worker_passes_loaded_commitment(writable, monkeypatch, resource_app):
    from visualizers.shot_visualizer import AnnotateWorker
    project, registry, instance, content, image = writable
    commitment = locations.annotation_commitment(project, locations.find_media(project, 'movie', filename='film.mp4')['filename'], 'movie', registry)
    received = []
    monkeypatch.setattr("data.annotate.annotate_file_shots", lambda **kwargs: received.append(kwargs) or {"updated": 1})
    worker = AnnotateWorker(project, "film.mp4", "movie", "fixture", 1, registry=registry, approved=True, commitment=commitment)
    worker.run()
    assert received[0]["registry"] == registry and received[0]["approved"]
    assert received[0]["expected_revision"] == 1 and received[0]["expected_hashes"] == commitment["artifacts"]
    assert received[0]["on_shot_done"] is None
    worker.deleteLater()
    from PyQt5.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_actual_cli_registered_descriptive_metadata(writable, monkeypatch):
    import cli
    from data.metadata import MOVIE_REQUIRED
    project, registry, instance, content, image = writable
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args, **kwargs: None)
    record = {field: "descriptive" for field in MOVIE_REQUIRED}
    record.update(filename="film.mp4", media_id="tmdb_1", title="Edited title", year=1970, runtime=90)
    arguments = ["catalog", "--resource-registry", str(registry), "set", json.dumps(record)]
    with pytest.raises(ValueError, match="approval"):
        parsed = cli.build_parser().parse_args(arguments)
        parsed.func(parsed)
    parsed = cli.build_parser().parse_args(arguments + ["--approved-resource-edit"])
    parsed.func(parsed)
    assert locations.find_media(project, "movie", media_id="tmdb_1")["title"] == "Edited title"
    before = (project / "data/metadata/movie.json").read_bytes()
    record["media_id"] = "tmdb_2"
    parsed = cli.build_parser().parse_args(["catalog", "--resource-registry", str(registry), "set", json.dumps(record), "--approved-resource-edit"])
    with pytest.raises(ValueError, match="association"):
        parsed.func(parsed)
    assert (project / "data/metadata/movie.json").read_bytes() == before


def test_actual_cli_registered_frame_publication(writable, monkeypatch):
    import cli
    import numpy as np
    from services.frame_embeddings import commit_frame_artifacts
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media["filename"], "movie", registry)
    video = project / "media/videos/movie/film.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"inert resolver fixture")
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args, **kwargs: None)
    received = []
    def precomputed(**kwargs):
        received.append(kwargs)
        commit_frame_artifacts(project, kwargs["filename"], kwargs["media_type"], np.ones((1, 2), dtype="float32"), np.ones(1, dtype=bool),
                               registry=kwargs["registry"], approved=kwargs["approved"], expected_revision=kwargs["expected_revision"], expected_hashes=kwargs["expected_hashes"])
        return {"status": "ok", "valid_count": 1, "item_count": 1}
    monkeypatch.setattr("services.frame_embeddings.build_frame_embeddings", precomputed)
    parsed = cli.build_parser().parse_args(["index", "frame-embeddings", "--title", "film.mp4", "--resource-registry", str(registry), "--approved-resource-edit"])
    parsed.func(parsed)
    assert received[0]["expected_hashes"] == commitment["artifacts"]
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 2
    assert np.load(locations.resolve_annotation(project, "film.mp4", "movie", ".frames.npy", registry=registry)).shape == (1, 2)


def test_simultaneous_registered_annotation_writers_conflict(writable):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from data.annotate import write_annotation_aggregate
    project, registry, instance, content, image = writable
    commitment = locations.annotation_commitment(project, locations.find_media(project, 'movie', filename='film.mp4')['filename'], 'movie', registry)
    barrier = Barrier(2)
    def write(description):
        entries = [{"shot": {"shot_id": content["shot_id"], "annotation": {"objects": ["field"], "description": description}}}]
        barrier.wait(timeout=10)
        try:
            write_annotation_aggregate(project, "film.mp4", "movie", entries, registry=registry, approved=True,
                                       expected_revision=1, expected_hashes=commitment["artifacts"])
            return "committed"
        except ValueError as exc:
            assert "conflict" in str(exc).lower()
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(write, description) for description in ("first", "second")]
        assert sorted(future.result(timeout=20) for future in futures) == ["committed", "conflict"]
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 2
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT count(*) FROM publication_operations WHERE kind='annotation-collection'").fetchone()[0] == 1


def _annotation_producer_fixture(request, media_type, monkeypatch):
    from PIL import Image
    from data.shotlist import write_shotlist
    import cli
    if media_type == "movie":
        project, registry, instance, content, image = request.getfixturevalue("writable")
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
        annotation = locations.annotation_path(project, content["filename"], media_type)
        entries = json.loads(annotation.read_text())
        entries[0]["shot"]["best_frame"] = {"frame": 12, "score": 0.8, "method": "semantic"}
        assert json.loads(annotation.read_text()) == entries
    else:
        project, registry, instance, content, annotation = request.getfixturevalue("registered_gameplay")
    filename = content["filename"]
    video = project / "media/videos" / media_type / filename
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"inert resolver fixture")
    write_shotlist(project, filename, media_type, [{'shot_id': content['shot_id'], 'start_frame': 10, 'end_frame': 20, 'start_time': '00:00:00', 'end_time': '00:00:01', 'Scene': '1'}], registry=registry, approved=True)
    frame = project / "sample.png"
    Image.new("RGB", (4, 4), (30, 60, 90)).save(frame)
    mapping = project / "preferences/data/mapping.yaml"
    mapping.parent.mkdir(parents=True, exist_ok=True)
    mapping.write_text("mapping:\n  fields: [objects]\n  include_labels: true\n")
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args, **kwargs: None)
    monkeypatch.setattr("data.annotate.load_system_prompt", lambda *args: ("fixture system", "fixture-prompt"))
    monkeypatch.setattr("data.annotate.load_user_prompt", lambda *args: ("$title $shot_index", "fixture-user"))
    monkeypatch.setattr("data.annotate._find_prebaked_frames", lambda *args: [str(frame)])
    monkeypatch.setattr("data.annotate._load_text_generation_pipeline", lambda *args: object())
    monkeypatch.setattr(cli, "_auto_index_and_motif", lambda *args, **kwargs: pytest.fail("Registered CLI fell through to legacy follow-ups"))
    monkeypatch.setattr("services.frame_match.annotate_best_frames", lambda *args, **kwargs: pytest.fail("Annotation CLI recalculated BEST"))
    return project, registry, instance, content, annotation


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
@pytest.mark.parametrize("mode", ["manual", "generate", "batch"])
def test_actual_registered_annotation_cli_body(request, monkeypatch, media_type, mode):
    import cli
    manual = mode == "manual"
    all_files = mode == "batch"
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, media_type, monkeypatch)
    previous = json.loads(annotation.read_text())[0]["shot"]["best_frame"]
    response = {"description": "generated description", "objects": [content["label"]],
                "classification": {"field": "objects", "label": content["label"]}}
    calls = []
    def model(*args, **kwargs):
        calls.append(kwargs)
        return json.dumps(response), json.dumps(response), "fixture device"
    monkeypatch.setattr("data.annotate._call_model", model)
    arguments = ["annotate", "shot", content["filename"], "0", "--media", media_type, "--resource-registry", str(registry), "--approved-resource-edit"]
    if manual:
        arguments += ["--manual", "manual description"]
    if all_files and not manual:
        arguments += ["--all"]
    parsed = cli.build_parser().parse_args(arguments)
    result = parsed.func(parsed)
    if all_files and not manual:
        result = result[0]["commitment"]
    current = json.loads(annotation.read_text())[0]
    assert current["shot"]["annotation"]["description"] == ("manual description" if manual else "generated description")
    assert current["shot"]["best_frame"] == previous and current["shot"]["shot_id"] == content["shot_id"]
    assert result["revision"] == 2 and result["artifacts"][".annotations.json"] == digest(annotation)
    assert len(calls) == int(not manual)
    if manual:
        assert current["annotation"]["edit_service"] == "manual"
    if not manual:
        assert current["annotation"]["generation_parameters"]["do_sample"] is False
        assert current["annotation"]["sampled_frame_count"] == 1
    assert resolve_silhouette(project, instance, registry=registry)["record"]["source_validation"]["dirty"]
    assert locations.annotation_path(project, content["filename"], media_type, layout="media-first-v1") == annotation
    assert not (project / "data/annotations/shots" / media_type / annotation.name).exists()


@pytest.mark.parametrize("classification", [{"label": "field"}, {"field": "objects"}, {"field": "animals", "label": "field"}])
def test_generation_body_rejects_invalid_classification(request, monkeypatch, classification):
    from data.annotate import annotate_file_shots
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    before = annotation.read_bytes()
    response = json.dumps({"description": "bad result", "objects": ["field"], "classification": classification})
    monkeypatch.setattr("data.annotate._call_model", lambda *args, **kwargs: (response, response, "fixture"))
    commitment = locations.annotation_commitment(project, content["filename"], "movie", registry)
    with pytest.raises(RuntimeError, match="no successful annotations"):
        annotate_file_shots(project, content["filename"], registry=registry, approved=True,
                            expected_revision=1, expected_hashes=commitment["artifacts"])
    assert annotation.read_bytes() == before
    assert locations.annotation_commitment(project, content["filename"], "movie", registry)["revision"] == 1


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
@pytest.mark.parametrize("all_files", [False, True])
def test_actual_grouped_annotation_index_cli(request, monkeypatch, media_type, all_files):
    import cli
    import numpy as np
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, media_type, monkeypatch)
    source = annotation.read_bytes()
    monkeypatch.setattr("data.index.embed_texts", lambda lines, *args: np.full((len(lines), 3), 0.5, dtype="float32"))
    arguments = ["index", "process", "--media", media_type, "--resource-registry", str(registry), "--approved-resource-edit"]
    arguments += ["--all"] if all_files else ["--title", content["filename"]]
    parsed = cli.build_parser().parse_args(arguments)
    parsed.func(parsed)
    commitment = locations.annotation_commitment(project, content["filename"], media_type, registry)
    assert commitment["revision"] == 2 and annotation.read_bytes() == source
    manifest_path = locations.resolve_annotation(project, content["filename"], media_type, ".annotations.manifest.json", registry=registry)
    manifest = json.loads(manifest_path.read_text())
    for section, suffix in (("json", ".annotations.json"), ("txt", ".annotations.txt"), ("npy", ".annotations.npy")):
        path = locations.resolve_annotation(project, content["filename"], media_type, suffix, registry=registry)
        assert manifest[section]["hash"] == "sha256:" + digest(path)
    assert manifest["npy"]["shape"] == [1, 3] and ".frames.npy" not in commitment["artifacts"]
    parsed.func(parsed)
    assert locations.annotation_commitment(project, content["filename"], media_type, registry)["revision"] == 2


def test_annotation_index_dirty_updates_match_full_rebuild(request, monkeypatch, capsys):
    import cli
    import numpy as np
    from data.annotate import write_annotation_aggregate
    from data.index import annotation_index_states

    project, registry, _, content, _ = _annotation_producer_fixture(request, "movie", monkeypatch)
    names = [content["filename"], "second.mp4", "third.mp4"]
    metadata = project / "data/metadata/movie.json"
    metadata.write_text(json.dumps({"media": [
        {"filename": name, "media_id": f"tmdb_{i}"} for i, name in enumerate(names, 1)
    ]}))

    def commitment(name):
        return locations.annotation_commitment(project, name, "movie", registry)

    def edit(i, label):
        name = names[i - 1]
        before = commitment(name)
        write_annotation_aggregate(
            project, name, "movie",
            [{"shot": {"shot_id": f"tmdb_{i}@f000010-f000020", "annotation": {"objects": [label]}}}],
            registry=registry, approved=True, expected_revision=before["revision"] if before else 0,
            expected_hashes=before["artifacts"] if before else {},
        )

    calls = []

    def fake_embed(lines, *_):
        calls.extend(lines)
        return np.array([[len(line), sum(line.encode())] for line in lines], dtype=np.float32)

    def run(*args, approved=True):
        flags = ["--approved-resource-edit"] if approved else []
        parsed = cli.build_parser().parse_args(["index", "annotation-embeddings", *args, *flags])
        parsed.func(parsed)

    def artifacts():
        return {name: tuple(locations.resolve_annotation(project, name, "movie", suffix, registry=registry).read_bytes()
                            for suffix in (".annotations.txt", ".annotations.npy")) for name in names}

    monkeypatch.setattr("data.index.embed_texts", fake_embed)
    edit(2, "obsolete")
    edit(3, "unchanged")
    run("--dirty")
    assert len(calls) == 3
    clean_third = commitment(names[2])
    edit(1, "new\nlabel")
    edit(2, "replacement")
    state = {names[0]: "dirty", names[1]: "dirty", names[2]: "current"}
    assert annotation_index_states(project, "movie", registry=registry) == state
    capsys.readouterr()
    run("--state", approved=False)
    assert json.loads(capsys.readouterr().out) == state
    calls.clear()
    run("--title", names[0])
    assert calls == ["objects: new label"]
    edit(1, "latest")
    calls.clear()
    run("--dirty")
    assert calls == ["objects: latest", "objects: replacement"]
    assert commitment(names[2]) == clean_third
    incremental = artifacts()
    assert b"obsolete" not in incremental[names[1]][0]
    calls.clear()
    run("--dirty")
    assert not calls
    run("--all", "--force")
    assert len(calls) == 3 and artifacts() == incremental

    edit(2, "initial concurrent value")

    def concurrent_embed(lines, *args):
        edit(2, "newer concurrent value")
        return fake_embed(lines, *args)

    monkeypatch.setattr("data.index.embed_texts", concurrent_embed)
    with pytest.raises(SystemExit) as failure:
        run("--dirty")
    assert failure.value.code == 1
    assert annotation_index_states(project, "movie", registry=registry)[names[1]] == "dirty"
    monkeypatch.setattr("data.index.embed_texts", fake_embed)
    run("--dirty")
    assert artifacts()[names[1]][0] == b"objects: newer concurrent value\n"


def test_illustration_index_refuses_interrupted_annotation_publication(writable):
    from data.annotate import write_annotation_aggregate
    from services.illustration_index import load_index, rebuild_index
    from services.resource_publication import resume_annotation_collection

    project, registry, instance, content, image = writable
    name = content["filename"]
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    rebuild_index(project, "silhouettes", "movie", registry=registry)
    assert load_index(project, "silhouettes", "movie")["status"] == "ready"
    before = locations.annotation_commitment(project, name, "movie", registry)
    path = locations.resolve_annotation(project, name, "movie", registry=registry)
    entries = json.loads(path.read_text())
    entries[0]["shot"]["annotation"]["type"] = "insert"

    def interrupt(step):
        if step == "committed":
            raise RuntimeError("interrupted before dependent invalidation")

    with pytest.raises(RuntimeError, match="interrupted"):
        write_annotation_aggregate(project, name, "movie", entries, registry=registry, approved=True,
                                   expected_revision=before["revision"], expected_hashes=before["artifacts"],
                                   operation_id="manualedit", interrupt=interrupt)
    status = load_index(project, "silhouettes", "movie")
    assert status["status"] == "error" and "recovery required" in status["error"]
    resume_annotation_collection(project, registry, "manualedit", approved=True)
    assert load_index(project, "silhouettes", "movie")["status"] == "stale"


@pytest.mark.parametrize("boundary", [".annotations.txt-installed", ".annotations.npy-installed", ".annotations.manifest.json-installed", "committed"])
def test_grouped_annotation_producer_recovery(request, monkeypatch, boundary):
    import numpy as np
    from data.index import rebuild_annotation_index
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    monkeypatch.setattr("data.index.embed_texts", lambda lines, *args: np.ones((len(lines), 2), dtype="float32"))
    commitment = locations.annotation_commitment(project, content["filename"], "movie", registry)
    def interrupt(stage):
        if stage == boundary:
            raise RuntimeError("interrupted producer")
    with pytest.raises(RuntimeError, match="interrupted producer"):
        rebuild_annotation_index(project, content["filename"], "movie", "fixture", registry=registry, approved=True,
                                 expected_revision=1, expected_hashes=commitment["artifacts"], operation_id="groupedproducer", interrupt=interrupt)
    with pytest.raises(ValueError, match="recovery"):
        locations.resolve_annotation(project, content["filename"], "movie", registry=registry)
    monkeypatch.setattr("data.index.embed_texts", lambda *args: pytest.fail("Retry invoked embedding inference"))
    rebuild_annotation_index(project, content["filename"], "movie", "fixture", registry=registry, approved=True,
                             expected_revision=1, expected_hashes=commitment["artifacts"], operation_id="groupedproducer")
    revision = resolve_silhouette(project, instance, registry=registry)["revision"]
    rebuild_annotation_index(project, content["filename"], "movie", "fixture", registry=registry, approved=True,
                             expected_revision=1, expected_hashes=commitment["artifacts"], operation_id="groupedproducer")
    assert locations.annotation_commitment(project, content["filename"], "movie", registry)["revision"] == 2
    assert resolve_silhouette(project, instance, registry=registry)["revision"] == revision
    manifest = json.loads(locations.resolve_annotation(project, content["filename"], "movie", ".annotations.manifest.json", registry=registry).read_text())
    array = locations.resolve_annotation(project, content["filename"], "movie", ".annotations.npy", registry=registry)
    assert manifest["npy"]["hash"] == "sha256:" + digest(array)


def test_generation_producer_concurrent_conflict(request, monkeypatch):
    from data.annotate import annotate_file_shots, annotate_manual
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    commitment = locations.annotation_commitment(project, content["filename"], "movie", registry)
    def model(*args, **kwargs):
        annotate_manual(project, content["filename"], "movie", [content["shot_id"]], "winning manual edit", registry=registry,
                        approved=True, expected_revision=1, expected_hashes=commitment["artifacts"])
        response = json.dumps({"description": "stale generated edit", "objects": ["field"]})
        return response, response, "fixture"
    monkeypatch.setattr("data.annotate._call_model", model)
    with pytest.raises(RuntimeError, match="conflict"):
        annotate_file_shots(project, content["filename"], registry=registry, approved=True, expected_revision=1, expected_hashes=commitment["artifacts"])
    assert json.loads(annotation.read_text())[0]["shot"]["annotation"]["description"] == "winning manual edit"
    assert locations.annotation_commitment(project, content["filename"], "movie", registry)["revision"] == 2


def test_grouped_producer_rejects_mapping_drift(request, monkeypatch):
    import numpy as np
    from data.index import rebuild_annotation_index
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    commitment = locations.annotation_commitment(project, content["filename"], "movie", registry)
    def embed(lines, *args):
        (project / "preferences/data/mapping.yaml").write_text("mapping:\n  fields: [description]\n")
        return np.ones((len(lines), 2), dtype="float32")
    monkeypatch.setattr("data.index.embed_texts", embed)
    with pytest.raises(ValueError, match="mapping changed"):
        rebuild_annotation_index(project, content["filename"], "movie", "fixture", registry=registry, approved=True,
                                 expected_revision=1, expected_hashes=commitment["artifacts"])
    assert locations.annotation_commitment(project, content["filename"], "movie", registry)["revision"] == 1
    assert not locations.annotation_path(project, content["filename"], "movie", ".annotations.npy", registry=registry).exists()


def test_generation_source_change_makes_grouped_arrays_stale(request, monkeypatch):
    import numpy as np
    from data.index import rebuild_annotation_index, load_embeddings
    from data.annotate import annotate_file_shots
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    commitment = locations.annotation_commitment(project, content["filename"], "movie", registry)
    monkeypatch.setattr("data.index.embed_texts", lambda lines, *args: np.ones((len(lines), 2), dtype="float32"))
    rebuild_annotation_index(project, content["filename"], "movie", "fixture", registry=registry, approved=True,
                             expected_revision=1, expected_hashes=commitment["artifacts"])
    commitment = locations.annotation_commitment(project, content["filename"], "movie", registry)
    response = json.dumps({"description": "new source", "objects": ["field"]})
    monkeypatch.setattr("data.annotate._call_model", lambda *args, **kwargs: (response, response, "fixture"))
    summary = annotate_file_shots(project, content["filename"], registry=registry, approved=True,
                                  expected_revision=2, expected_hashes=commitment["artifacts"])
    assert summary["commitment"]["revision"] == 3
    with pytest.raises(ValueError, match="(?i)stale"):
        load_embeddings(project, content["filename"], "movie", registry=registry)


@pytest.mark.parametrize("option", ["--log", "--with-frame", "--export-csv"])
def test_registered_cli_unsupported_side_effects_refuse_before_mutation(request, monkeypatch, option):
    import cli
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    before = annotation.read_bytes()
    monkeypatch.setattr("data.annotate._load_text_generation_pipeline", lambda *args: pytest.fail("Unsupported option loaded a model"))
    arguments = ["annotate", "shot", content["filename"], "--resource-registry", str(registry), "--approved-resource-edit", option]
    if option == "--export-csv":
        arguments.append(str(project / "data/unsafe.csv"))
    with pytest.raises(SystemExit):
        parsed = cli.build_parser().parse_args(arguments)
        parsed.func(parsed)
    assert annotation.read_bytes() == before and locations.annotation_commitment(project, content["filename"], "movie", registry)["revision"] == 1




@pytest.mark.parametrize("manual", [True, False])
def test_actual_registered_scene_cli(request, monkeypatch, manual):
    import cli
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    response = json.dumps({"description": "scene generated", "objects": ["field"]})
    monkeypatch.setattr("data.annotate._call_model", lambda *args, **kwargs: (response, response, "fixture"))
    arguments = ["annotate", "scene", content["filename"], "1", "--resource-registry", str(registry), "--approved-resource-edit"]
    if manual:
        arguments += ["--manual", "scene manual"]
    parsed = cli.build_parser().parse_args(arguments)
    result = parsed.func(parsed)
    assert result["revision"] == 2
    assert json.loads(annotation.read_text())[0]["shot"]["annotation"]["description"] == ("scene manual" if manual else "scene generated")


def test_generation_body_interrupted_commit_recovers(request, monkeypatch):
    from data.annotate import annotate_file_shots
    project, registry, instance, content, annotation = _annotation_producer_fixture(request, "movie", monkeypatch)
    response = json.dumps({"description": "recoverable generated result", "objects": ["field"]})
    monkeypatch.setattr("data.annotate._call_model", lambda *args, **kwargs: (response, response, "fixture"))
    commitment = locations.annotation_commitment(project, content["filename"], "movie", registry)
    def interrupt(stage):
        if stage == ".annotations.json-installed":
            raise RuntimeError("source interrupted")
    with pytest.raises(RuntimeError, match="source interrupted"):
        annotate_file_shots(project, content["filename"], registry=registry, approved=True, expected_revision=1,
                            expected_hashes=commitment["artifacts"], operation_id="generationproducer", interrupt=interrupt)
    with pytest.raises(ValueError, match="recovery"):
        locations.resolve_annotation(project, content["filename"], "movie", registry=registry)
    monkeypatch.setattr("data.annotate._call_model", lambda *args, **kwargs: pytest.fail("Recovery invoked annotation inference"))
    recover_publication(project, registry, "generationproducer", approved=True)
    recover_publication(project, registry, "generationproducer", approved=True)
    assert json.loads(annotation.read_text())[0]["shot"]["annotation"]["description"] == "recoverable generated result"
    assert locations.annotation_commitment(project, content["filename"], "movie", registry)["revision"] == 2
    assert resolve_silhouette(project, instance, registry=registry)["revision"] == 2




def test_valid_silhouette_publication(writable):
    project, registry, instance, content, image = writable
    assert publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)["revision"] == 1
    result = resolve_silhouette(project, instance, registry=registry)
    assert result["record"]["field"] == "objects" and result["record"]["label"] == "field"


@pytest.mark.parametrize("boundary", [None, "prepared", ".annotations.json-installed", "before-commit", "committed", "invalidated", "image-installed", "metadata-installed", "dependent-completed"])
def test_controlled_annotation_write_and_resume(writable, boundary):
    from data.annotate import write_annotation_aggregate
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    media = locations.find_media(project, "movie", filename="film.mp4")
    before = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    entries = [{"shot": {"shot_id": content["shot_id"], "annotation": {"objects": ["field"], "description": "edited"}}}]
    def interrupt(current):
        if current == boundary:
            raise RuntimeError("interrupted")
    arguments = dict(registry=registry, approved=True, expected_revision=before["revision"],
                     expected_hashes=before["artifacts"], operation_id="sourceedit")
    if boundary:
        with pytest.raises(RuntimeError, match="interrupted"):
            write_annotation_aggregate(project, "film.mp4", "movie", entries, interrupt=interrupt, **arguments)
        if boundary in (".annotations.json-installed", "before-commit"):
            with pytest.raises(ValueError, match="recovery"):
                locations.resolve_annotation(project, "film.mp4", "movie", registry=registry)
    write_annotation_aggregate(project, "film.mp4", "movie", entries, **arguments)
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 2
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["record"]["source_validation"]["dirty"]
    assert current["image"].read_bytes() == image.read_bytes()
    assert current["revision"] == 2


@pytest.mark.parametrize("annotation", [
    {"objects": ["field"], "classification": {"label": "field"}},
    {"objects": ["field"], "classification": {"field": "objects"}},
    {"objects": ["field"], "classification": {"field": "animals", "label": "field"}},
    {"objects": ["field"], "classification": {"field": "objects", "label": "field"}},
])
def test_registered_annotation_classification(writable, annotation):
    from data.annotate import write_annotation_aggregate
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    entries = [{"shot": {"shot_id": content["shot_id"], "annotation": annotation}}]
    arguments = dict(registry=registry, approved=True, expected_revision=1, expected_hashes=commitment["artifacts"])
    valid = annotation["classification"] == {"field": "objects", "label": "field"}
    if valid:
        write_annotation_aggregate(project, "film.mp4", "movie", entries, **arguments)
    else:
        with pytest.raises(ValueError, match="classification"):
            write_annotation_aggregate(project, "film.mp4", "movie", entries, **arguments)
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 1 + int(valid)


@pytest.mark.parametrize("frame", [10, 19, 20, 21, -1, True])
def test_registered_best_frame_owner(writable, frame):
    from services.frame_match import commit_best_frame
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    arguments = dict(registry=registry, approved=True, expected_revision=1, expected_hashes=commitment["artifacts"])
    if type(frame) is int and 10 <= frame <= 20:
        commit_best_frame(project, "film.mp4", "movie", content["shot_id"], {"frame": frame, "source": "user"}, **arguments)
        current = resolve_silhouette(project, instance, registry=registry)
        assert current["instance_id"] == instance
        assert current["record"]["source_validation"]["dirty"]
        assert current["image"].read_bytes() == image.read_bytes()
    else:
        with pytest.raises(ValueError, match="source frame"):
            commit_best_frame(project, "film.mp4", "movie", content["shot_id"], {"frame": frame}, **arguments)


@pytest.mark.parametrize("boundary", [None, ".frames.npy-installed", ".frames.valid.npy-installed", "before-commit", "committed"])
def test_registered_frame_artifacts(writable, monkeypatch, boundary):
    import numpy as np
    from unittest.mock import Mock
    from services.frame_embeddings import commit_frame_artifacts
    from services import vocabulary_index, derived_vocabulary, illustration_index, resource_publication
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media["filename"], "movie", registry)
    vocabulary_index.build_vocabulary_index(project, force=True, registry=registry)
    derived_vocabulary.build_derived_vocabulary(project, force=True, registry=registry)
    index_hash = vocabulary_index.load_vocabulary_index(project, registry=registry)["meta"]["source_hash"]
    invalidation = Mock(wraps=illustration_index.invalidate_index)
    dirtying = Mock(wraps=resource_publication.mark_media_resources_dirty)
    monkeypatch.setattr(illustration_index, "invalidate_index", invalidation)
    monkeypatch.setattr(resource_publication, "mark_media_resources_dirty", dirtying)
    def interrupt(current):
        if current == boundary:
            raise RuntimeError("interrupted")
    arguments = dict(registry=registry, expected_revision=1, expected_hashes=commitment["artifacts"], approved=True)
    if boundary:
        with pytest.raises(RuntimeError):
            commit_frame_artifacts(project, "film.mp4", "movie", np.ones((1, 3), dtype="float32"), np.ones(1, dtype=bool),
                                   interrupt=interrupt, operation_id="frameupdate", **arguments)
        recover_publication(project, registry, "frameupdate", approved=True)
        commit_frame_artifacts(project, "film.mp4", "movie", np.ones((1, 3), dtype="float32"), np.ones(1, dtype=bool),
                       operation_id="frameupdate", **arguments)
    else:
        commit_frame_artifacts(project, "film.mp4", "movie", np.ones((1, 3), dtype="float32"), np.ones(1, dtype=bool), **arguments)
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 2
    path = locations.resolve_annotation(project, "film.mp4", "movie", ".frames.npy", registry=registry)
    assert np.load(path).shape == (1, 3)
    assert vocabulary_index.load_vocabulary_index(project, registry=registry)["meta"]["source_hash"] == index_hash
    assert derived_vocabulary.load_derived_vocabulary(project, registry=registry)["meta"]["source_hash"] == index_hash
    invalidation.assert_not_called()
    dirtying.assert_not_called()


def test_annotation_publication_invalidates_then_index_build_establishes_clean_state(writable, monkeypatch):
    from pathlib import Path
    from unittest.mock import Mock
    from data.annotate import write_annotation_aggregate
    from services import vocabulary_index, derived_vocabulary, illustration_index, resource_publication

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media["filename"], "movie", registry)
    vocabulary_index.build_vocabulary_index(project, force=True, registry=registry)
    derived_vocabulary.build_derived_vocabulary(project, force=True, registry=registry)
    invalidation = Mock(wraps=illustration_index.invalidate_index)
    dirtying = Mock(wraps=resource_publication.mark_media_resources_dirty)
    monkeypatch.setattr(illustration_index, "invalidate_index", invalidation)
    monkeypatch.setattr(resource_publication, "mark_media_resources_dirty", dirtying)
    source = locations.annotation_path(project, "film.mp4", "movie")
    entries = json.loads(source.read_text())
    entries[0]["shot"]["annotation"]["objects"].append("wagon")
    write_annotation_aggregate(project, "film.mp4", "movie", entries, registry=registry, approved=True,
                               expected_revision=commitment["revision"], expected_hashes=commitment["artifacts"])
    assert vocabulary_index.vocabulary_cache_is_stale(project, registry=registry)
    assert derived_vocabulary.derived_vocabulary_is_stale(project, registry=registry)
    assert {(call.args[1], call.args[2]) for call in invalidation.call_args_list} == {
        ("silhouettes", "movie"), ("engravings", "movie")}
    dirtying.assert_called_once()
    vocabulary_index.build_vocabulary_index(project, force=True, registry=registry)
    derived_vocabulary.build_derived_vocabulary(project, force=True, registry=registry)
    assert not vocabulary_index.vocabulary_cache_is_stale(project, registry=registry)
    assert not derived_vocabulary.derived_vocabulary_is_stale(project, registry=registry)


@pytest.mark.parametrize("boundary", [".annotations.json-installed", "committed", "dependent-completed"])
def test_best_frame_retry_reuses_committed_edit(writable, boundary):
    from services.frame_match import commit_best_frame
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    arguments = dict(registry=registry, approved=True, expected_revision=1, expected_hashes=commitment["artifacts"], operation_id="bestframeedit")
    def interrupt(current):
        if current == boundary:
            raise RuntimeError("interrupted")
    assignment = {"frame": 15, "source": "user"}
    with pytest.raises(RuntimeError):
        commit_best_frame(project, "film.mp4", "movie", content["shot_id"], assignment, interrupt=interrupt, **arguments)
    commit_best_frame(project, "film.mp4", "movie", content["shot_id"], assignment, **arguments)
    commit_best_frame(project, "film.mp4", "movie", content["shot_id"], assignment, **arguments)
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 2
    assert resolve_silhouette(project, instance, registry=registry)["revision"] == 2


def test_registered_cli_annotation_repair(writable, monkeypatch):
    import cli
    project, registry, instance, content, image = writable
    video = project / "media/videos/movie/film.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"inert resolver fixture")
    path = locations.annotation_path(project, "film.mp4", "movie")
    publish_fixture_collection(project, registry, {".annotations.json": json.dumps([
        {"shot": {"shot_id": content["shot_id"], "annotation": {"objects": "field, wagon"}}}]).encode()})
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *arguments: None)
    arguments = cli.build_parser().parse_args(["annotate", "validate", "film", "--media", "movie",
                                               "--resource-registry", str(registry), "--approved-resource-edit"])
    arguments.func(arguments)
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 3
    assert json.loads(path.read_text())[0]["shot"]["annotation"]["objects"] == ["field", "wagon"]


def test_shot_best_frame_actual_persistence(writable, monkeypatch):
    from types import SimpleNamespace
    from visualizers.shot_visualizer import ShotlistVisualizer, QMessageBox
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    monkeypatch.setattr(QMessageBox, "critical", lambda *arguments: pytest.fail(str(arguments)))
    fake = SimpleNamespace(project_path=project, filename="film.mp4", media_type="movie", _resource_registry=registry,
                           _resource_edit_approved=True, _annotation_commitment=commitment,
                           _ann_path=locations.annotation_path(project, "film.mp4", "movie"))
    ShotlistVisualizer._persist_best_frame(fake, {"shot_id": content["shot_id"], "best_frame": {"frame": 15, "source": "user"}})
    assert fake._annotation_commitment["revision"] == 2
    assert json.loads(fake._ann_path.read_text())[0]["shot"]["best_frame"]["frame"] == 15


def test_registered_collection_conflict_and_explicit_layout(writable):
    from data.annotate import write_annotation_aggregate
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    entries = [{"shot": {"shot_id": content["shot_id"], "annotation": {"objects": ["field"]}}}]
    target = locations.annotation_path(project, "film.mp4", "movie", layout="media-first-v1")
    optional = locations.annotation_path(project, "film.mp4", "movie", ".log", layout="media-first-v1")
    commitment = publish_fixture_collection(project, registry, {".log": b"retained optional log"})
    entries[0]["shot"]["annotation"]["description"] = "first writer"
    arguments = dict(registry=registry, approved=True, expected_revision=commitment["revision"], expected_hashes=commitment["artifacts"])
    assert write_annotation_aggregate(project, "film.mp4", "movie", entries, **arguments) == target
    assert optional.read_text() == "retained optional log"
    entries[0]["shot"]["annotation"]["description"] = "stale writer"
    with pytest.raises(ValueError, match="conflict"):
        write_annotation_aggregate(project, "film.mp4", "movie", entries, **arguments)
    assert json.loads(target.read_text())[0]["shot"]["annotation"]["description"] == "first writer"


@pytest.mark.parametrize("fault", ["hash", "missing", "expected"])
def test_collection_rejects_source_drift(writable, fault):
    from data.annotate import write_annotation_aggregate
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    path = locations.annotation_path(project, "film.mp4", "movie")
    entries = json.loads(path.read_text())
    if fault == "hash":
        path.write_text(path.read_text() + "\n")
    elif fault == "missing":
        path.unlink()
    else:
        commitment["artifacts"][".annotations.json"] = "0" * 64
    with pytest.raises((ValueError, FileNotFoundError)):
        write_annotation_aggregate(project, "film.mp4", "movie", entries, registry=registry, approved=True,
                                   expected_revision=1, expected_hashes=commitment["artifacts"])
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 1


@pytest.mark.parametrize("fault", ["shape", "dtype", "mask", "partial"])
def test_frame_contract_rejection(writable, fault):
    import io
    import numpy as np
    from services.frame_embeddings import commit_frame_artifacts
    from services.resource_publication import publish_annotation_collection
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    arguments = dict(approved=True, expected_revision=1, expected_hashes=commitment["artifacts"])
    if fault == "partial":
        buffer = io.BytesIO()
        np.save(buffer, np.ones((1, 3), dtype="float32"))
        with pytest.raises(ValueError, match="pair"):
            publish_annotation_collection(project, registry, "film.mp4", "movie", {".frames.npy": buffer.getvalue()}, **arguments)
    else:
        vectors = np.ones((2 if fault == "shape" else 1, 3), dtype="float64" if fault == "dtype" else "float32")
        mask = np.ones(1, dtype="int64" if fault == "mask" else "bool")
        with pytest.raises(ValueError):
            commit_frame_artifacts(project, "film.mp4", "movie", vectors, mask, registry=registry, **arguments)
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 1


@pytest.mark.parametrize("change_best_frame", [False, True])
def test_source_edit_invalidates_frame_readback_only_when_frame_rows_change(writable, change_best_frame):
    import numpy as np
    from data.annotate import write_annotation_aggregate
    from services.frame_embeddings import commit_frame_artifacts
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", filename="film.mp4")
    commitment = locations.annotation_commitment(project, media['filename'], 'movie', registry)
    commit_frame_artifacts(project, "film.mp4", "movie", np.ones((1, 3), dtype="float32"), np.ones(1, dtype=bool),
                           registry=registry, approved=True, expected_revision=1, expected_hashes=commitment["artifacts"])
    commitment = locations.annotation_commitment(project, "film.mp4", "movie", registry)
    token = locations.annotation_context_token(project, registry)
    frame_path = locations.annotation_path(project, "film.mp4", "movie", ".frames.npy", registry=registry)
    before = frame_path.read_bytes()
    entries = json.loads(locations.resolve_annotation(project, "film.mp4", "movie", registry=registry).read_text())
    entries[0]["shot"]["annotation"]["description"] = "edited"
    if change_best_frame:
        entries[0]["shot"]["best_frame"]["frame"] += 1
    write_annotation_aggregate(project, "film.mp4", "movie", entries, registry=registry, approved=True,
                               expected_revision=2, expected_hashes=commitment["artifacts"])
    assert token != locations.annotation_context_token(project, registry)
    assert frame_path.read_bytes() == before
    if change_best_frame:
        with pytest.raises(ValueError, match="Stale"):
            locations.resolve_annotation(project, "film.mp4", "movie", ".frames.npy", registry=registry)
    else:
        assert locations.resolve_annotation(project, "film.mp4", "movie", ".frames.npy", registry=registry) == frame_path


@pytest.mark.parametrize("layout", ["media-first-v1"])
def test_gameplay_collection_without_instance_and_optional_members(writable, layout):
    import io
    import numpy as np
    from services.resource_publication import publish_annotation_collection
    project, registry, instance, content, image = writable
    media_id = "game_rdr2_ce5e0bba"
    metadata = project / "data/metadata/gameplay.json"
    metadata.write_text(json.dumps({"media": [{"filename": "recording.mp4", "media_id": media_id}]}))
    media = locations.find_media(project, "gameplay", filename="recording.mp4")
    path = locations.annotation_path(project, "recording.mp4", "gameplay", layout=layout)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps([{"shot": {"shot_id": media_id + "@f000010-f000020", "annotation": {"objects": ["field"]}}}]))
    commitment = ResourceStore(project, registry, approved=True).commit_annotation_layout(media, "gameplay", layout)
    buffer = io.BytesIO()
    np.save(buffer, np.ones((1, 2), dtype="float32"))
    changes = {".annotations.npy": buffer.getvalue(), ".annotations.txt": b"field\n", ".log": b"explicit optional log\n"}
    result = publish_annotation_collection(project, registry, "recording.mp4", "gameplay", changes, approved=True,
                                          expected_revision=1, expected_hashes=commitment["artifacts"])
    assert result["revision"] == 2
    assert locations.resolve_annotation(project, "recording.mp4", "gameplay", ".log", registry=registry).read_bytes() == changes[".log"]
    assert locations.annotation_commitment(project, "recording.mp4", "gameplay", registry)["layout"] == layout
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT COUNT(*) FROM instances WHERE media_id=?", (media_id,)).fetchone()[0] == 0


def test_registered_descriptive_metadata_and_association_refusal(writable):
    from data.metadata import upsert_json_record
    project, registry, instance, content, image = writable
    upsert_json_record(project, {"media_id": "tmdb_1", "filename": "film.mp4", "title": "New title"}, "movie",
                       registry=registry, approved=True)
    path = project / "data/metadata/movie.json"
    before = path.read_bytes()
    with pytest.raises(ValueError, match="association"):
        upsert_json_record(project, {"media_id": "tmdb_1", "filename": "renamed.mp4"}, "movie", registry=registry, approved=True)
    assert path.read_bytes() == before


@pytest.mark.parametrize("stage", ["prepared", "image-installed", "metadata-installed", "before-commit", "committed"])
def test_interrupted_publication_recovery(writable, stage):
    project, registry, instance, content, image = writable
    def interrupt(current):
        if current == stage:
            raise RuntimeError("interrupted")
    with pytest.raises(RuntimeError):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True, interrupt=interrupt)
    operation = pending_id(registry)
    if stage in ("image-installed", "metadata-installed", "before-commit"):
        with pytest.raises(ValueError, match="recovery"):
            resolve_silhouette(project, instance, registry=registry)
    assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    assert resolve_silhouette(project, instance, registry=registry)["record"]["instance_id"] == instance


def test_failed_replacement_retains_previous_pair(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    old = resolve_silhouette(project, instance, registry=registry)
    before = old["metadata"].read_bytes(), old["image"].read_bytes()
    def interrupt(stage):
        if stage == "image-installed":
            raise RuntimeError("interrupted replacement")
    with pytest.raises(RuntimeError):
        publish_resource(project, registry, instance, "silhouettes", {**content, "confidence": 0.9}, image,
                         approved=True, expected_revision=1, interrupt=interrupt)
    recover_publication(project, registry, pending_id(registry), approved=True, action="rollback")
    current = resolve_silhouette(project, instance, registry=registry)
    assert before == (current["metadata"].read_bytes(), current["image"].read_bytes())


@pytest.mark.parametrize("bbox,size,area,valid", [
    ([1308, 483, 170, 34], [1920, 1080], 6260, True),
    ([1346, -2, 124, 690], [1920, 1080], 22240, True),
    ([0, 0, 1, 1], [2, 2], 4, True),
    ([-1, -1, 3, 3], [2, 2], 4, True),
    ([1, 1, 2, 2], [2, 2], 4, True),
    ([-1, -1, 4, 4], [2, 2], 4, True),
    ([1, 0, 2, 2], [2, 2], 1, True),
    ([0, 0, 2, 2], [2, 2], 5, False),
    ([2, 0, 2, 2], [2, 2], 1, False),
    ([0, 2, 2, 2], [2, 2], 1, False),
    ([-2, 0, 2, 2], [2, 2], 1, False),
    ([0, -2, 2, 2], [2, 2], 1, False),
    ([-3, -3, 1, 1], [2, 2], 1, False),
    ([0, 0, 0, 2], [2, 2], 1, False),
    ([0, 0, 2, -1], [2, 2], 1, False),
    ([0, 0, 1.5, 2], [2, 2], 1, False),
    ([0, 0, float("nan"), 2], [2, 2], 1, False),
    ([0, 0, float("inf"), 2], [2, 2], 1, False),
    ([False, 0, 2, 2], [2, 2], 1, False),
    ([0, 0, 2], [2, 2], 1, False),
    ([0, 0, 2, 2], [0, 2], 1, False),
    ([0, 0, 2, 2], None, 1, False),
    ([0, 0, 2, 2], [2, 2], True, False),
    ([0, 0, 2, 2], [2, 2], 0, False),
])
def test_detector_bbox_is_independent_from_segmentation_area(writable, bbox, size, area, valid):
    from services.resource_validation import validate_source_classification
    project, registry, instance, content, image = writable
    binding = locations.registered_instance(project, registry, instance)
    metadata = {**content, "bbox": bbox, "frame_size": size, "mask_area": area}
    result = validate_metadata(project, binding, metadata, "silhouettes")
    assert (result["state"] == "valid") is valid
    assert (validate_source_classification(project, metadata, segmentation=True)["state"] == "valid") is valid
    if not valid:
        assert result["errors"] or result["missing"]


@pytest.mark.parametrize("bbox", [[0, 0, 1, 1], [-1, -1, 3, 3], [1, 1, 2, 2]])
def test_publish_mask_larger_than_detector_bbox(writable, bbox):
    project, registry, instance, content, image = writable
    checksum = digest(image)
    publish_resource(project, registry, instance, "silhouettes", {**content, "bbox": bbox}, image, approved=True)
    published = resolve_silhouette(project, instance, registry=registry)
    assert published["record"]["bbox"] == bbox
    assert published["record"]["mask_area"] == 4
    assert digest(published["image"]) == checksum


@pytest.mark.parametrize("missing", ["field", "label", "bbox", "mask_area", "sam_model"])
def test_incomplete_metadata_cannot_publish(writable, missing):
    project, registry, instance, content, image = writable
    content.pop(missing)
    binding = locations.registered_instance(project, registry, instance)
    assert validate_metadata(project, binding, content, "silhouettes")["state"] == "incomplete"
    with pytest.raises(ValueError, match="rejected"):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)


def test_both_mode_publications_and_runs(writable):
    project, registry, instance, silhouette, image = writable
    publish_resource(project, registry, instance, "silhouettes", silhouette, image, approved=True)
    source = resolve_silhouette(project, instance, registry=registry)
    media = locations.find_media(project, "movie", media_id="tmdb_1")
    for number, mode in enumerate(("frame", "isolated"), 1):
        generation = {"service": "qwen-local", "model": "fixture-model", "model_version": "v1", "prompt": "fixture prompt", "parameters": {}, "seed": 42,
                  "software": {"crossing": "fixture-v1", "pipeline": "fixture-v1"}}
        run = locations.generation_run_destination(project, media, "movie", instance, "objects", "field", "local", number) / "run.json"
        source_info = {"image_sha256": digest(source["image"]), "mask_association": "silhouette-alpha",
                   "evidence": [{"media_id": "tmdb_1", "frame": 12, "image_sha256": digest(image)}]}
        publish_generation_run(project, registry, instance, "objects", "field", "local", number,
                       {"source_instance_id": instance, "mode": mode, "generation": generation, "source": source_info},
                       {"input.png": image}, approved=True)
        metadata = {**silhouette, "resource_kind": "engravings", "source_instance_id": instance, "mode": mode,
                    "status": "generated", "generation": generation,
                    "source": source_info,
                    "published_run": {"provider": "local", "number": number, "sha256": digest(run)}}
        publish_resource(project, registry, instance, "engravings", metadata, image, mode=mode, approved=True)
    assert resolve_engraving(project, instance, "frame", registry=registry)["metadata"].name == "engraving-frame.json"
    assert resolve_engraving(project, instance, "isolated", registry=registry)["metadata"].name == "engraving-isolated.json"


def test_registered_run_requires_explicit_selection_and_preserves_dependents(writable):
    from services.resource_publication import complete_registered_engraving_run, publish_registered_engraving_run
    from PIL import Image
    project, registry, instance, silhouette, image = writable
    publish_resource(project, registry, instance, "silhouettes", silhouette, image, approved=True)
    source = resolve_silhouette(project, instance, registry=registry)
    generation = {"service": "qwen-local", "model": "fixture-model", "model_version": "v1", "prompt": "fixture prompt",
                  "parameters": {}, "seed": 42, "software": {"pipeline": "fixture-v1"}}
    source_info = {"image_sha256": digest(source["image"]), "mask_association": "silhouette-alpha", "evidence": []}
    reservation = ResourceStore(project, registry, approved=True).reserve_generation_run(instance, "objects", "field", "local", "isolated")
    result = complete_registered_engraving_run(project, registry, reservation, generation, source_info, {"result.png": image}, approved=True)
    with pytest.raises(FileNotFoundError):
        resolve_engraving(project, instance, "isolated", registry=registry)
    publish_registered_engraving_run(project, registry, instance, "local", reservation["number"], approved=True)
    assert not publish_registered_engraving_run(project, registry, instance, "local", reservation["number"], approved=True)["published"]
    before = resolve_engraving(project, instance, "isolated", registry=registry)
    replacement = project / "replacement.png"
    Image.new("RGBA", (20, 20), (10, 10, 10, 255)).save(replacement)
    publish_resource(project, registry, instance, "silhouettes", silhouette, replacement, approved=True, expected_revision=1)
    after = resolve_engraving(project, instance, "isolated", registry=registry)
    assert after["image"].read_bytes() == before["image"].read_bytes()
    assert after["record"]["review_state"] == before["record"]["review_state"] == "needs_review"
    assert after["record"]["source_validation"]["dirty"]
    assert "silhouette_content_changed" in after["record"]["source_validation"]["reasons"]
    assert result["run"].is_file()
    from services.engraving_local_publish import set_review_state
    reviewed = set_review_state(after["metadata"], "accepted", project_path=project, registry=registry, approved=True, expected_revision=after["revision"])
    assert reviewed["source_validation"] == after["record"]["source_validation"]
    assert reviewed["review_state"] == "accepted"
    assert reviewed["generation"] == after["record"]["generation"]
    assert resolve_engraving(project, instance, "isolated", registry=registry)["image"].read_bytes() == before["image"].read_bytes()
    with pytest.raises(ValueError, match="revision"):
        set_review_state(after["metadata"], "rejected", project_path=project, registry=registry, approved=True, expected_revision=after["revision"])
    reservation = ResourceStore(project, registry, approved=True).reserve_generation_run(instance, "objects", "field", "local", "isolated")
    source_info["image_sha256"] = digest(replacement)
    complete_registered_engraving_run(project, registry, reservation, generation, source_info, {"result.png": replacement}, approved=True,
                                     publish_selected=True, expected_revision=3)
    regenerated = resolve_engraving(project, instance, "isolated", registry=registry)
    assert regenerated["source_dirty"] and regenerated["record"]["source_validation"] == reviewed["source_validation"]
    assert regenerated["record"]["review_state"] == "needs_review"
    assert regenerated["record"]["prior_review"]["review_state"] == "accepted"


@pytest.mark.parametrize("mode", [None, "isolated", "frame"])
@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_registered_openai_actual_adapter(request, monkeypatch, mode, media_type):
    import services.engraving_generate_openai as provider
    import services.resource_publication as publication
    project, registry, instance, content, image = request.getfixturevalue("writable" if media_type == "movie" else "registered_gameplay")
    if media_type == "movie":
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    else:
        image = resolve_silhouette(project, instance, registry=registry)["image"]
    source = resolve_silhouette(project, instance, registry=registry)
    monkeypatch.setattr(provider, "load_engraving_prompt", lambda *args: ("fixture.txt", "Redraw $label"))
    monkeypatch.setattr(provider, "get_key", lambda *args: "fixture-key")
    calls = []
    def api(*args):
        calls.append(args)
        return image.read_bytes()
    monkeypatch.setattr(provider, "_call_openai_api", api)
    monkeypatch.setattr(provider, "_call_openai_api_dual", api)
    def frame(project, source, output):
        assert source["record"]["frame"] == content["frame"]
        output.write_bytes(image.read_bytes())
        return output
    monkeypatch.setattr(publication, "prepare_registered_frame", frame)
    import cli
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, *args: str(project) if key == "path" else (args[0] if args else None))
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    generated = []
    original = provider.generate_engraving_openai
    def capture(*args, **kwargs):
        generated.append(original(*args, **kwargs))
        return generated[-1]
    monkeypatch.setattr(provider, "generate_engraving_openai", capture)
    arguments = [
        "engraving", "generate", "--source", str(source["metadata"]),
        "--provider", "openai", "--model", "fixture-api",
        "--resource-registry", str(registry), "--link",
    ]
    if mode is not None:
        arguments += ["--mode", mode]
    args = cli.build_parser(read_preferences=False).parse_args(arguments)
    args.func(args)
    result = generated[0]
    expected_mode = mode or "isolated"
    current = resolve_engraving(project, instance, expected_mode, registry=registry)
    run = json.loads(result["run"].read_text())
    assert len(calls) == 1
    assert run["generation"]["seed_policy"] == "provider-managed"
    assert content["label"] in run["generation"]["prompt"]
    assert run["artifacts"]["input.png"] == digest(source["image"])
    assert bool(run["source"]["evidence"]) == (expected_mode == "frame")
    assert current["record"]["published_run"]["number"] == 1
    assert not (project / "data/engravings/catalog").exists()


@pytest.mark.parametrize("frame_mode", [False, True])
@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_registered_local_actual_stages(request, monkeypatch, frame_mode, media_type, capsys):
    import services.engraving_local_pipeline as provider
    import services.engraving_local_validate as validation
    import services.resource_publication as publication
    from services.engraving_local_config import resolve_config
    from PIL import Image, ImageDraw
    project, registry, instance, content, image = request.getfixturevalue("writable" if media_type == "movie" else "registered_gameplay")
    if media_type == "movie":
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    else:
        image = resolve_silhouette(project, instance, registry=registry)["image"]
    source = resolve_silhouette(project, instance, registry=registry)
    config = resolve_config()
    config["evidence"].update(working_size=256, use_source_frame=frame_mode, max_context_frames=0)
    config["alpha"].update(seal_size=1, max_island_area=16 if frame_mode else 0,
                           boundary_unmatting=frame_mode)
    monkeypatch.setattr(provider, "_environment", lambda: {"python": "fixture-python", "device": "fixture"})
    monkeypatch.setattr(validation, "validate_result", lambda *args: {"status": "needs_review", "reasons": []})
    def frame(project, source, output):
        output.write_bytes(image.read_bytes())
        return output
    monkeypatch.setattr(publication, "prepare_registered_frame", frame)
    class Model:
        def __init__(self):
            self.calls = []
        def edit(self, **kwargs):
            self.calls.append(kwargs)
            if self.progress:
                self.progress("Steps 1/1")
            output = Image.new("RGB", (32, 32), "white")
            ImageDraw.Draw(output).rectangle((8, 8, 23, 23), fill="black")
            output.putpixel((2, 2), (0, 0, 0))
            output.putpixel((8, 10), (120, 135, 150))
            return {"image": output, "seconds": 0.01, "peak_vram_bytes": 0}
        def provenance(self):
            return {"pipeline_repo": "fixture/local-release", "model_version": "fixture-v1"}
    model = Model()
    import cli
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, *args: str(project) if key == "path" else (args[0] if args else None))
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    config_path = project / "local-config.json"
    config_path.write_text(json.dumps(config))
    generated = []
    original = provider.convert_one
    with pytest.raises(ValueError, match="Explicit storage write approval required"):
        original(project, source["metadata"], config=config, model=model, registry=registry)
    assert model.calls == []
    def capture(*args, **kwargs):
        assert kwargs["approved"] is True
        generated.append(original(*args, model=model, **kwargs))
        return generated[-1]
    monkeypatch.setattr(provider, "convert_one", capture)
    arguments = ["engraving", "generate", "--source", str(source["metadata"]),
                 "--seed", "17", "--config", str(config_path),
                 "--evidence", "contextual" if frame_mode else "silhouette", "--verbose"]
    if frame_mode:
        arguments.append("--link")
    if media_type == "gameplay":
        arguments += ["--resource-registry", str(registry)]
    parsed = cli.build_parser().parse_args(arguments)
    parsed.func(parsed)
    output = capsys.readouterr().out
    for stage in ("Evidence:", "Repair: Steps 1/1", "Engrave: Steps 1/1", "Alpha:", "Validation:", "Complete"):
        assert stage in output
    result = generated[0]
    run_path = result["registered_run"]["run"]
    run = json.loads(run_path.read_text())
    if not frame_mode:
        parsed = cli.build_parser().parse_args([
            "engraving", "link-run", "--instance-id", instance, "--provider", "local",
            "--run-number", str(result["generation_run"]["number"]),
        ])
        parsed.func(parsed)
    current = resolve_engraving(project, instance, "frame" if frame_mode else "isolated", registry=registry)
    assert len(model.calls) == 2 and all(call["seed"] == 17 for call in model.calls)
    assert len(model.calls[0]["images"]) == (2 if frame_mode else 1)
    assert len(model.calls[1]["images"]) == 1
    assert run["mode"] == ("frame" if frame_mode else "isolated")
    assert run["generation"]["seed"] == 17
    assert run["generation"]["model_version"] == "fixture-v1"
    postprocess = next(stage for stage in run["generation"]["parameters"]["stages"]
                       if stage["stage"] == "postprocess")
    assert postprocess["alpha"]["island_cleanup"] == {
        "max_component_area": 16 if frame_mode else 0,
        "removed_pixels": int(frame_mode),
    }
    assert postprocess["alpha"]["boundary_unmatting"] == {
        "enabled": frame_mode,
        "boundary_pixels": 60 if frame_mode else 0,
        "changed_pixels": int(frame_mode),
        "removed_pixels": 0,
        "partial_alpha_pixels": int(frame_mode),
    }
    retained = json.loads((run_path.parent / "provider-run.json").read_text())
    assert next(stage for stage in retained["stages"]
                if stage["stage"] == "postprocess")["alpha"] == postprocess["alpha"]
    assert run["artifacts"]["input.png"] == digest(source["image"])
    assert bool(run["source"]["evidence"]) == frame_mode
    assert current["record"]["review_state"] == "needs_review"
    assert (run_path.parent / "provider-run.json").is_file()
    assert not (project / "data/engravings/catalog").exists()
    from services.engraving_local_publish import publish_run
    assert not publish_run(project, result, config, registry=registry, approved=True, expected_revision=current["revision"])["published"]

    parsed = cli.build_parser().parse_args([
        "engraving", "publish-run", "--instance-id", instance, "--provider", "local",
        "--run-number", str(result["generation_run"]["number"]),
        "--expected-publication-revision", str(current["revision"]),
    ])
    parsed.func(parsed)
    parsed = cli.build_parser().parse_args([
        "engraving", "review", "--source", str(current["metadata"]), "--state", "accepted",
        "--expected-publication-revision", str(current["revision"]), "--approved-resource-edit",
    ])
    parsed.func(parsed)
    reviewed = resolve_engraving(project, instance, current["record"]["mode"])
    assert reviewed["record"]["review_state"] == "accepted"
    assert reviewed["image_bytes"] == current["image_bytes"]


@pytest.fixture
def local_reprocess_resource(writable, request):
    from PIL import Image, ImageDraw
    from services.engraving_local_alpha import postprocess_file
    from services.resource_publication import complete_registered_engraving_run
    project, registry, instance, content, source_image = writable
    publish_resource(project, registry, instance, "silhouettes",
                     {**content, "human_best": True}, source_image, approved=True)
    source = resolve_silhouette(project, instance, registry=registry)
    raw = project / "raw.png"
    image = Image.new("RGB", (64, 64), "white")
    ImageDraw.Draw(image).rectangle((16, 16, 47, 47), outline="black", width=4)
    image.putpixel((16, 24), (120, 135, 150))
    image.putpixel((8, 8), (0, 0, 0))
    image.save(raw)
    mask = project / "mask.png"
    image = Image.new("L", (64, 64))
    ImageDraw.Draw(image).rectangle((16, 16, 47, 47), fill=255)
    image.save(mask)
    final = project / "old-final.png"
    postprocess_file(raw, final, max_island_area=0, boundary_unmatting=False)
    provider = project / "provider.json"
    provider.write_text(json.dumps({"evidence_review": {"reasons": ["fixture-review"]}}))
    generation = {
        "service": "qwen-local", "model": "fixture-qwen", "model_version": "fixture-v1",
        "seed": 17, "prompt": "original repair and engrave prompts",
        "parameters": {"config": {"repair": {"num_inference_steps": 30}}, "model": {"backend": "q8"}},
        "software": {"python": "fixture-python"}, "created": "2026-09-21T00:00:00Z",
    }
    source_info = {"image_sha256": digest(source["image"]), "mask_association": "silhouette-alpha",
                   "evidence": [{"media_id": "tmdb_1", "frame": 12, "image_sha256": digest(source_image)}]}
    reservation = ResourceStore(project, registry, approved=True).reserve_generation_run(
        instance, "objects", "field", "local", "frame",
    )
    run = complete_registered_engraving_run(
        project, registry, reservation, generation, source_info,
        {"result.png": final, "02-engraving-raw.png": raw,
         "evidence-mask.png" if getattr(request, "param", False) else "mask.png": mask,
         "provider-run.json": provider, "input.png": source["image"]},
        approved=True, publish_selected=True,
    )
    return project, registry, instance, run


def test_engraving_replacement_keeps_unrelated_project_statistics(local_reprocess_resource, monkeypatch):
    from PIL import Image
    from services import corpus_stats, vocabulary_index, illustration_index
    project, registry, instance, _run = local_reprocess_resource
    source_hash = vocabulary_index._compute_source_hash(project, "movie", registry=registry)
    vocabulary_path = vocabulary_index._vocab_path(project, "movie")
    vocabulary_path.parent.mkdir(parents=True, exist_ok=True)
    vocabulary_path.write_text(json.dumps({
        "meta": {"total_tokens": 1, "source_hash": source_hash,
                 "canonicalization": vocabulary_index.CANONICALIZATION_VERSION},
        "fields": {"objects": {"field": 1}},
    }))
    monkeypatch.setattr(corpus_stats, "get_corpus_stats", lambda *args, **kwargs: {
        "annotated_shots": 1, "annotated_shot_types": [
            {"name": "<untyped>", "count": 1, "synthetic": True},
        ],
    })
    corpus_stats.refresh_corpus_stats_cache(project, registry=registry)
    before = corpus_stats.get_cached_project_columns(project, registry=registry)
    current = resolve_engraving(project, instance, registry=registry)
    replacement = project / "replacement.png"
    Image.new("RGBA", (16, 16), (0, 0, 0, 255)).save(replacement)
    publish_resource(project, registry, instance, "engravings", current["record"], replacement,
                     mode="frame", expected_revision=current["revision"], approved=True)
    assert resolve_engraving(project, instance, registry=registry)["revision"] == current["revision"] + 1
    assert illustration_index.load_index(project, "engravings", "movie")["count"] == 1
    assert corpus_stats.get_corpus_stats_state(project, registry=registry)["state"] == "ready"
    after = corpus_stats.get_cached_project_columns(project, registry=registry)
    assert after == before
    assert all(c.state == "ready" for c in after)


@pytest.mark.parametrize("selected", [False, True])
@pytest.mark.parametrize("identity_selector", [False, True])
@pytest.mark.parametrize("local_reprocess_resource", [False, True], indirect=True)
def test_local_reprocess_cli_is_deterministic_and_preserves_links(
    local_reprocess_resource, monkeypatch, capsys, selected, identity_selector,
):
    import cli
    import numpy as np
    from PIL import Image
    import services.engraving_local_alpha as alpha
    import services.engraving_local_pipeline as pipeline
    import services.engraving_local_model as model
    import services.engraving_local_stages as stages
    import services.engraving_local_validate as validation
    import services.illustration_index as index
    from services.silhouette_curation import set_human_best
    from services.resource_publication import publish_registered_engraving_run
    project, registry, instance, original_run = local_reprocess_resource
    current = resolve_engraving(project, instance, registry=registry)
    set_human_best(current["metadata"], project_path=project, human_best=selected, approved=True)
    current = resolve_engraving(project, instance, registry=registry)
    original_files = {path: path.read_bytes() for path in original_run["run"].parent.iterdir()}
    before = (current["metadata"].read_bytes(), current["image"].read_bytes(), current["revision"])
    def forbidden(*args, **kwargs):
        pytest.fail("Reprocessing must not initialize a model, infer, assemble evidence or rebuild an index")
    monkeypatch.setattr(model, "LocalEngravingModel", forbidden)
    monkeypatch.setattr(pipeline, "_environment", forbidden)
    monkeypatch.setattr(pipeline, "convert_one", forbidden)
    monkeypatch.setattr(stages, "run_repair", forbidden)
    monkeypatch.setattr(stages, "run_engrave", forbidden)
    import services.engraving_local_evidence as evidence
    monkeypatch.setattr(evidence, "assemble_evidence", forbidden)
    monkeypatch.setattr(index, "rebuild_index", forbidden)
    monkeypatch.setattr(index, "rebuild_all", forbidden)
    calls = []
    def track(module, name):
        original = getattr(module, name)
        def wrapper(*args, **kwargs):
            calls.append(name)
            return original(*args, **kwargs)
        monkeypatch.setattr(module, name, wrapper)
    for name in ("white_to_alpha", "remove_alpha_islands", "unmatte_exterior_boundary"):
        track(alpha, name)
    track(validation, "validate_result")
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, *args: str(project) if key == "path" else (args[0] if args else None))
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    results = []
    original = pipeline.reprocess_one
    def capture(*args, **kwargs):
        assert kwargs["approved"] is True
        results.append(original(*args, **kwargs))
        return results[-1]
    monkeypatch.setattr(pipeline, "reprocess_one", capture)
    selector = (["--instance-id", instance, "--mode", "frame"] if identity_selector
                else ["--source", str(current["metadata"])])
    arguments = ["engraving", "reprocess", *selector, "--verbose"]
    for link in (False, True):
        args = cli.build_parser().parse_args(arguments + (["--link"] if link else []))
        args.func(args)
        result = results[-1]
        assert result["status"] == "needs_review"
        assert calls == ["white_to_alpha", "remove_alpha_islands",
                         "unmatte_exterior_boundary", "validate_result"]
        calls.clear()
        retained = json.loads(result["registered_run"]["run"].read_text())
        original_payload = json.loads(original_run["run"].read_text())
        new_generation = retained["generation"]
        processing = new_generation["parameters"].pop("reprocessing")
        assert new_generation == original_payload["generation"]
        assert retained["source"] == original_payload["source"]
        assert processing["alpha"]["island_cleanup"]["removed_pixels"] == 1
        assert processing["alpha"]["boundary_unmatting"]["changed_pixels"] > 0
        assert processing["validation"]["evidence_review_reasons"] == ["fixture-review"]
        if not link:
            untouched = resolve_engraving(project, instance)
            assert (untouched["metadata"].read_bytes(), untouched["image"].read_bytes(),
                    untouched["revision"]) == before
            assert index.load_index(project, "engravings", "movie")["status"] == "ready"
            assert index.query_page(project, "engravings", "movie")["total"] == 1
    assert "model" not in capsys.readouterr().out.lower()
    with Image.open(results[0]["outputs"]["final_png"]) as first, Image.open(results[1]["outputs"]["final_png"]) as second:
        np.testing.assert_array_equal(np.asarray(first), np.asarray(second))
    linked = resolve_engraving(project, instance)
    assert linked["record"].get("human_best", False) is selected
    assert linked["record"]["source_instance_id"] == instance
    assert linked["revision"] == before[2] + 1
    assert linked["image"].read_bytes() != before[1]
    page = index.query_page(project, "engravings", "movie")
    assert page["total"] == 1
    assert page["records"][0]["location_revision"] == linked["revision"]
    assert page["records"][0].get("human_best", False) is selected
    assert index.load_index(project, "engravings", "movie")["count"] == 1
    assert all(path.read_bytes() == data for path, data in original_files.items())
    # Reprocessing the replacement must still consume its retained raw, not RGBA.
    again = original(project, instance_id=instance, approved=True)
    with Image.open(again["outputs"]["final_png"]) as third, Image.open(results[0]["outputs"]["final_png"]) as first:
        np.testing.assert_array_equal(np.asarray(third), np.asarray(first))
    # The unlinked inspection run can still be explicitly linked using the same API.
    publish_registered_engraving_run(
        project, registry, instance, "local", results[0]["generation_run"]["number"],
        approved=True, expected_revision=linked["revision"],
    )
    assert resolve_engraving(project, instance)["record"].get("human_best", False) is selected


@pytest.mark.parametrize("failure", ["missing-raw", "changed-raw", "rejected", "stale-revision", "unapproved"])
def test_local_reprocess_failures_preserve_link(local_reprocess_resource, monkeypatch, failure):
    import services.engraving_local_pipeline as pipeline
    import services.engraving_local_validate as validation
    project, registry, instance, original = local_reprocess_resource
    current = resolve_engraving(project, instance)
    before = current["metadata"].read_bytes(), current["image"].read_bytes()
    raw = original["run"].parent / "02-engraving-raw.png"
    if failure == "missing-raw":
        raw.unlink()
    elif failure == "changed-raw":
        raw.write_bytes(b"corrupt")
    if failure == "rejected":
        monkeypatch.setattr(validation, "validate_result", lambda *args: {"status": "rejected"})
        result = pipeline.reprocess_one(project, instance_id=instance, approved=True, publish_selected=True)
        assert result["status"] == "rejected"
        assert "publication" not in result["registered_run"]
    else:
        with pytest.raises((ValueError, OSError)):
            pipeline.reprocess_one(
                project, instance_id=instance, approved=failure != "unapproved", publish_selected=True,
                expected_revision=0 if failure == "stale-revision" else None,
            )
    after = resolve_engraving(project, instance)
    assert (after["metadata"].read_bytes(), after["image"].read_bytes()) == before


def test_local_reprocess_config_and_source_guards(local_reprocess_resource, tmp_path):
    from services.engraving_local_config import resolve_config
    from services.engraving_local_pipeline import reprocess_one
    from services.resource_publication import complete_registered_engraving_run
    project, registry, instance, original = local_reprocess_resource
    current = resolve_engraving(project, instance)
    config = resolve_config(overrides={"alpha": {"max_island_area": 0, "boundary_unmatting": False}})
    result = reprocess_one(project, current["metadata"], config=config, approved=True)
    assert result["reprocessing"]["alpha"]["island_cleanup"]["removed_pixels"] == 0
    assert not result["reprocessing"]["alpha"]["boundary_unmatting"]["enabled"]
    assert (original["run"].parent / "result.png").read_bytes() == (
        result["registered_run"]["run"].parent / "result.png").read_bytes()
    copied = tmp_path / "copied.json"
    copied.write_bytes(current["metadata"].read_bytes())
    with pytest.raises(ValueError, match="exact committed"):
        reprocess_one(project, copied, approved=True)
    with pytest.raises(ValueError, match="mode differs"):
        reprocess_one(project, current["metadata"], mode="isolated", approved=True)
    # A valid retained run without the raw artifact must not use its result PNG.
    payload = json.loads(original["run"].read_text())
    reservation = ResourceStore(project, registry, approved=True).reserve_generation_run(
        instance, "objects", "field", "local", "frame",
    )
    complete_registered_engraving_run(
        project, registry, reservation, payload["generation"], payload["source"],
        {"result.png": original["run"].parent / "result.png"}, approved=True,
        publish_selected=True, expected_revision=current["revision"],
    )
    with pytest.raises(ValueError, match="raw engraving.*unavailable"):
        reprocess_one(project, instance_id=instance, approved=True)


def test_local_reprocess_cli_requires_source():
    import cli
    parser = cli.build_parser()
    for arguments in (
        ["engraving", "reprocess"],
        ["engraving", "reprocess", "--source", "engraving.json", "--instance-id", "fixture"],
    ):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(arguments)
        assert exc.value.code == 2


def test_registered_openai_failure_retains_number(writable, monkeypatch):
    import services.engraving_generate_openai as provider
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    source = resolve_silhouette(project, instance, registry=registry)
    monkeypatch.setattr(provider, "load_engraving_prompt", lambda *args: ("fixture.txt", "$label"))
    monkeypatch.setattr(provider, "get_key", lambda *args: "fixture-key")
    def fail(*args):
        raise RuntimeError("fixture provider failure")
    monkeypatch.setattr(provider, "_call_openai_api", fail)
    with pytest.raises(RuntimeError, match="fixture provider"):
        provider.generate_engraving_openai(str(project), source["metadata"], registry=registry, approved=True)
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT number,state FROM generation_runs").fetchone() == (1, "failed")
    assert ResourceStore(project, registry, approved=True).reserve_generation_run(instance, "objects", "field", "openai", "isolated")["number"] == 2


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_registered_actual_extraction_uses_shotwide_keys_and_replacement_cas(request, monkeypatch, media_type):
    import numpy as np
    from PIL import Image
    import services.silhouette as engine
    import services.frame_match as matching
    from services.silhouette_catalog import extract_objects_for_shot
    project, registry, instance, content, image = request.getfixturevalue("writable" if media_type == "movie" else "registered_gameplay")
    media = locations.find_media(project, media_type, media_id=content["media_id"])
    video = project / "media/videos" / media_type / content["filename"]
    video.parent.mkdir(parents=True)
    video.write_bytes(b"fixture video decoded by stub")
    monkeypatch.setattr(matching, "_get_video_fps", lambda *args: 24.0)
    monkeypatch.setattr(matching, "find_query_best_frame_for_shot", lambda **kwargs: (12, 0.95))
    monkeypatch.setattr(engine, "extract_frame_as_pil", lambda *args: Image.new("RGB", (100, 100), "black"))
    masks = []
    for offset in (20, 60):
        segmentation = np.zeros((100, 100), dtype=bool)
        segmentation[20:40, offset:offset + 20] = True
        masks.append({"segmentation": segmentation, "area": 400, "bbox": [offset, 20, 20, 20]})
    monkeypatch.setattr(engine, "rank_masks_by_clip", lambda candidates, *args: [(candidate, 0.95) for candidate in candidates])
    monkeypatch.setattr(engine, "rerank_by_tight_crop", lambda candidates, *args: [(candidate, score, score) for candidate, score in candidates])
    class Segmenter:
        def segment_concept(self, *args):
            return masks
    kwargs = {"project_path": str(project), "label": content["label"], "field": "objects", "shot_id": content["shot_id"],
              "filename": content["filename"], "media_id": content["media_id"], "media_type": media_type, "sam_model_name": "fixture-sam",
              "frame_model_name": "fixture-clip", "clip_model": object(), "mask_generator": Segmenter(), "registry": registry, "approved": True}
    from services.silhouette_catalog import extract_registered_plan
    before = digest(registry)
    preview = extract_registered_plan(str(project), {content["shot_id"]: {"registration_keys": ["b" * 64, "a" * 64]}}, content["label"], "objects", media_type,
                                      registry=registry, dry_run=True)
    assert preview["dry_run"] and preview["total_saved"] == 0 and digest(registry) == before
    result = extract_objects_for_shot(**kwargs, registration_keys=["b" * 64, "a" * 64])
    assert len(result["saved"]) == 2
    assert result["instance_ids"][0].endswith("#0003")
    assert result["instance_ids"][1].endswith("#0002")
    assert all(resolve_silhouette(project, identity, registry=registry)["record"]["source_frame"] == "frame:12" for identity in result["instance_ids"])
    before_count = len(locations.registered_instance(project, registry, result["instance_ids"][0])["locations"])
    replacement = extract_objects_for_shot(**kwargs, instance_ids=result["instance_ids"], force=True)
    assert replacement["instance_ids"] == result["instance_ids"]
    assert all(publication["revision"] == 2 for publication in replacement["publications"])
    assert len(locations.registered_instance(project, registry, result["instance_ids"][0])["locations"]) == before_count
    assert not (project / "data/silhouettes/catalog/movie/film/objects").exists()
    import cli
    from argparse import Namespace
    monkeypatch.setattr(cli.prefs, "get", lambda key, *args: str(project) if key == "path" else (args[0] if args else None))
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    monkeypatch.setattr(matching, "_load_clip_model", lambda *args: (object(), None, None))
    monkeypatch.setattr(engine, "load_sam_model", lambda *args: (Segmenter(), "fixture-sam", "fixture-device"))
    cli._silhouette_catalog_extract_unlocked(Namespace(label=content["label"], field="objects", media=media_type, shot=content["shot_id"],
                                                      instance_ids=result["instance_ids"], registration_keys=None, resource_registry=registry,
                                                      approved_resource_edit=True, force=True))
    assert all(resolve_silhouette(project, identity, registry=registry)["revision"] == 3 for identity in result["instance_ids"])


@pytest.mark.parametrize("stage", ["run-prepared", "run-installed", "image-installed", "committed"])
def test_registered_attempt_resume_and_selection_do_not_duplicate(writable, stage):
    from services.resource_publication import complete_registered_engraving_run, publish_registered_engraving_run
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    source = resolve_silhouette(project, instance, registry=registry)
    reservation = ResourceStore(project, registry, approved=True).reserve_generation_run(instance, "objects", "field", "local", "isolated")
    generation = {"service": "qwen-local", "model": "fixture", "model_version": "fixture-v1", "prompt": "fixture", "parameters": {}, "seed": 5, "software": {"python": "fixture"}}
    source_info = {"image_sha256": digest(source["image"]), "mask_association": "silhouette-alpha", "evidence": []}
    def interrupt(current):
        if current == stage:
            raise RuntimeError("fixture interruption")
    with pytest.raises(RuntimeError, match="fixture interruption"):
        complete_registered_engraving_run(project, registry, reservation, generation, source_info, {"result.png": image}, approved=True, publish_selected=True, interrupt=interrupt)
    publish_registered_engraving_run(project, registry, instance, "local", 1, approved=True)
    assert resolve_engraving(project, instance, "isolated", registry=registry)["revision"] == 1
    assert not publish_registered_engraving_run(project, registry, instance, "local", 1, approved=True)["published"]
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT number,state FROM generation_runs").fetchall() == [(1, "complete")]


def test_registered_reclassification_plan_preserves_pairs_and_runs(writable):
    from services.resource_corrections import plan_registered_reclassification
    project, registry, instance, silhouette, image = writable
    annotation = locations.annotation_path(project, "film.mp4", "movie")
    publish_fixture_collection(project, registry, {".annotations.json": json.dumps([
        {"shot": {"shot_id": silhouette["shot_id"], "annotation": {"objects": ["field"], "setting": ["wagon"]}}}]).encode()})
    engraving = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", engraving, image, mode="frame", approved=True)
    binding = locations.registered_instance(project, registry, instance)
    paths = [registry] + [project / row[key] for row in binding["locations"] for key in ("record_path", "image_path")] + [project / row["run_path"] for row in binding["runs"]]
    before = {path: digest(path) for path in paths}
    plan = plan_registered_reclassification(project, registry, instance, "setting", "wagon")
    assert not plan["execution_supported"]
    assert len(plan["pairs"]) == 2 and len(plan["runs"]) == 1
    assert all("/setting/wagon/" in pair["destination"]["metadata"] for pair in plan["pairs"])
    assert plan["runs"][0]["number"] == 1
    assert {path: digest(path) for path in paths} == before
    with pytest.raises(ValueError, match="classification"):
        plan_registered_reclassification(project, registry, instance, "animals", "wagon")


def test_registered_word_renderer_uses_existing_identity_owner(registered_gameplay, monkeypatch):
    from PIL import Image
    from pathlib import Path
    import services.silhouette as engine
    project, registry, original, content, annotation = registered_gameplay
    calls = []
    def process(*args, **kwargs):
        calls.append((args, kwargs))
        return {"accepted": True, "reason": "ok", "image": Image.new("RGBA", (2, 2), "black"),
                "payload": {"word": "wagon", "field": "objects", "frame_index": 12, "bbox": [0, 0, 2, 2], "frame_size": [2, 2],
                            "mask_area": 4, "sam_model": "fixture-sam", "frame_match_model": "fixture-clip", "polygon": [[0, 0], [1, 0], [1, 1]]}}
    monkeypatch.setattr(engine, "process_shot_silhouette", process)
    result = engine.build_silhouette(str(project), "wagon", "objects", "shot", content["shot_id"], "gameplay", registry=registry, approved=True, registration_key="c" * 64)
    identity = result["payload"]["instance_id"]
    assert identity.endswith("#0002") and identity != original
    assert resolve_silhouette(project, identity, registry=registry)["metadata"] == Path(result["output_path"])
    assert "/gameplay/" + content["media_id"] + "/objects/wagon/" in result["output_path"]
    with pytest.raises(ValueError, match="force"):
        engine.build_silhouette(str(project), "wagon", "objects", "shot", content["shot_id"], "gameplay", registry=registry, approved=True, registration_key="c" * 64)
    assert len(calls) == 1
    assert not (project / "data/silhouettes/gameplay/manifest.json").exists()


def test_registered_human_best_scan_uses_current_pair(writable):
    from services.engraving_batch import scan_best_silhouettes
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", {**content, "human_best": True}, image, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    targets = scan_best_silhouettes(str(project), registry=registry)
    assert len(targets) == 1 and targets[0]["path"] == current["metadata"]
    assert targets[0]["meta"]["instance_id"] == instance


def test_registered_extraction_allocator_is_concurrent_nonrecycling_and_readonly(writable):
    from concurrent.futures import ThreadPoolExecutor
    project, registry, original, content, image = writable
    media = locations.find_media(project, "movie", media_id="tmdb_1")
    store = ResourceStore(project, registry, approved=True)
    locations.annotation_commitment(project, media['filename'], 'movie', registry)
    def register(key):
        return store.register_extractions([{**content, "registration_key": key}])[0][1]
    with ThreadPoolExecutor(max_workers=2) as executor:
        identities = list(executor.map(register, ["a" * 64, "b" * 64]))
    assert {identity.rsplit("#", 1)[1] for identity in identities} == {"0002", "0003"}
    before = digest(registry)
    with pytest.raises(ValueError, match="location missing"):
        resolve_silhouette(project, identities[0], registry=registry)
    assert digest(registry) == before
    with store.transaction() as database:
        allocator = object.__new__(InstanceRegistry)
        allocator.database = database
        allocator.retire("a" * 64)
    assert register("a" * 64) == identities[0]
    assert register("c" * 64).endswith("#0004")


def test_actual_registered_openai_batch_modes_and_unselected_attempts(writable, monkeypatch, capsys):
    from unittest.mock import Mock

    import cli
    import services.engraving_generate_openai as provider
    import services.resource_publication as publication
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", {**content, "human_best": True}, image, approved=True)
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, *args: str(project) if key == "path" else (args[0] if args else None))
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    monkeypatch.setattr(provider, "load_engraving_prompt", lambda *args: ("fixture.txt", "$label"))
    monkeypatch.setattr(provider, "get_key", lambda *args: "fixture-key")
    monkeypatch.setattr(provider, "_call_openai_api", lambda *args: image.read_bytes())
    monkeypatch.setattr(provider, "_call_openai_api_dual", lambda *args: image.read_bytes())
    notify = Mock()
    monkeypatch.setattr("services.notify.discord_notify", notify)
    def frame(project, source, output):
        output.write_bytes(image.read_bytes())
        return output
    monkeypatch.setattr(publication, "prepare_registered_frame", frame)
    args = cli.build_parser(read_preferences=False).parse_args([
        "engraving", "batch", "--provider", "openai", "--mode", "both",
        "--resource-registry", str(registry), "--link", "--verbose", "--notify", "--notify-each",
    ])
    args.func(args)
    assert notify.call_count == 2
    assert "batch complete" in notify.call_args.args[0]
    assert "mode=both" in capsys.readouterr().out
    assert all(resolve_engraving(project, instance, mode, registry=registry)["revision"] == 1 for mode in ("frame", "isolated"))
    args.publish_selected = False
    args.func(args)
    assert all(resolve_engraving(project, instance, mode, registry=registry)["revision"] == 1 for mode in ("frame", "isolated"))
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT number,mode,state FROM generation_runs ORDER BY number").fetchall() == [(1, "isolated", "complete"), (2, "frame", "complete"), (3, "isolated", "complete"), (4, "frame", "complete")]


def test_actual_registered_local_batch_reuses_one_model(writable, monkeypatch):
    from unittest.mock import Mock
    from PIL import Image, ImageDraw
    import services.engraving_local_pipeline as provider
    import services.engraving_local_model as model_module
    import services.engraving_local_validate as validation
    from services.engraving_local_config import resolve_config
    project, registry, instance, content, image = writable
    media = locations.find_media(project, "movie", media_id="tmdb_1")
    store = ResourceStore(project, registry, approved=True)
    locations.annotation_commitment(project, media['filename'], 'movie', registry)
    second = store.register_extractions([{**content, "registration_key": "d" * 64}])[0][1]
    for identity in (instance, second):
        publish_resource(project, registry, identity, "silhouettes",
                         {**content, "instance_id": identity, "human_best": True}, image, approved=True)
    sources = [resolve_silhouette(project, identity, registry=registry)["metadata"] for identity in (instance, second)]
    config = resolve_config()
    config["evidence"].update(working_size=32, use_source_frame=False, max_context_frames=0)
    model = Mock()
    def edit(**kwargs):
        output = Image.new("RGB", (32, 32), "white")
        ImageDraw.Draw(output).rectangle((8, 8, 23, 23), fill="black")
        return {"image": output, "seconds": 0.01, "peak_vram_bytes": 0}
    model.edit.side_effect = edit
    model.provenance.return_value = {"pipeline_repo": "fixture/local", "model_version": "fixture-v1"}
    factory = Mock(return_value=model)
    monkeypatch.setattr(model_module, "LocalEngravingModel", factory)
    monkeypatch.setattr(provider, "_environment", lambda: {"python": "fixture-python"})
    monkeypatch.setattr(validation, "validate_result", lambda *args: {"status": "needs_review"})
    monkeypatch.setattr("services.engraving_local_batch.preflight", lambda *args, **kwargs: {"ok": True})
    monkeypatch.setattr("services.engraving_local_batch.model_commitment", lambda *args: {"fixture": "weights"})
    import cli
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    monkeypatch.setattr(cli, "_local_engraving_config", lambda args: config)
    parsed = cli.build_parser().parse_args([
        "engraving", "batch", "--media", "movie", "--label", "field",
        "--publish-selected",
    ])
    parsed.func(parsed)
    parsed.func(parsed)
    assert factory.call_count == model.release.call_count == 1 and model.edit.call_count == 4
    assert all(resolve_engraving(project, identity, "isolated")["revision"] == 1 for identity in (instance, second))
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT number,state FROM generation_runs").fetchall() == [(1, "complete"), (1, "complete")]


@pytest.mark.parametrize("arguments", [
    ["review", "--source", "engraving-frame.json", "--state", "accepted",
     "--expected-publication-revision", "1"],
    ["review", "--source", "engraving-frame.json", "--state", "accepted",
     "--approved-resource-edit"],
])
def test_review_cli_requires_explicit_write_approval_and_review_revision(arguments):
    import cli
    with pytest.raises(SystemExit) as error:
        cli.build_parser(read_preferences=False).parse_args(["engraving", *arguments])
    assert error.value.code == 2


def test_registered_local_failure_retains_attempt(registered_gameplay, monkeypatch):
    from unittest.mock import Mock
    import services.engraving_local_pipeline as provider
    from services.engraving_local_config import resolve_config
    project, registry, instance, content, annotation = registered_gameplay
    source = resolve_silhouette(project, instance, registry=registry)
    config = resolve_config()
    config["evidence"].update(working_size=32, use_source_frame=False, max_context_frames=0)
    model = Mock()
    model.edit.side_effect = RuntimeError("fixture model failure")
    model.provenance.return_value = {"pipeline_repo": "fixture/local", "model_version": "fixture-v1"}
    monkeypatch.setattr(provider, "_environment", lambda: {"python": "fixture-python"})
    with pytest.raises(provider.EngravingRunError, match="fixture model failure"):
        provider.convert_one(project, source["metadata"], config=config, model=model, registry=registry, approved=True)
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT number,state FROM generation_runs").fetchall() == [(1, "failed")]
    assert ResourceStore(project, registry, approved=True).reserve_generation_run(instance, "objects", "wagon", "local", "isolated")["number"] == 2


@pytest.fixture
def local_pilot(writable, monkeypatch):
    from unittest.mock import Mock
    from PIL import Image, ImageDraw
    import services.engraving_local_pipeline as pipeline
    from services.engraving_local_config import resolve_config

    project, registry, instance, content, image = writable
    store = ResourceStore(project, registry, approved=True)
    second = store.register_extractions([{**content, "registration_key": "d" * 64}])[0][1]
    for identity in (instance, second):
        publish_resource(project, registry, identity, "silhouettes",
                         {**content, "instance_id": identity, "human_best": True}, image, approved=True)
    sources = [resolve_silhouette(project, identity, registry=registry)["metadata"]
               for identity in (instance, second)]
    config = resolve_config(overrides={"evidence": {"use_source_frame": False, "max_context_frames": 0}})
    model = Mock()

    def edit(**kwargs):
        output = Image.new("RGB", (256, 256), "white")
        ImageDraw.Draw(output).rectangle((32, 32, 223, 223), outline="black", width=5)
        return {"image": output, "seconds": 0.01, "peak_vram_bytes": 0}

    model.edit.side_effect = edit
    model.provenance.return_value = {"pipeline_repo": "fixture/local", "model_version": "fixture"}
    factory = Mock(return_value=model)
    monkeypatch.setattr("services.engraving_local_model.LocalEngravingModel", factory)
    monkeypatch.setattr(pipeline, "_environment", lambda: {"python": "fixture-python"})
    monkeypatch.setattr("services.engraving_local_validate.validate_result",
                        lambda *args: {"status": "needs_review", "automatic_failures": []})
    monkeypatch.setattr("services.engraving_local_batch.preflight", lambda *args, **kwargs: {"ok": True})
    monkeypatch.setattr("services.engraving_local_batch.model_commitment", lambda *args: {"fixture": "weights"})
    return project, registry, sources, config, model, factory


def _pilot_call(pilot, **kwargs):
    from services.engraving_local_pipeline import convert_batch
    project, registry, sources, config, model, factory = pilot
    return convert_batch(project, sources, config=config, registry=registry, approved=True,
                         manifest_path=project / "outputs/pilot/manifest.json", **kwargs)


def test_local_pilot_resume_authenticates_without_discovery_or_model(local_pilot):
    project, registry, sources, config, model, factory = local_pilot
    first = _pilot_call(local_pilot)
    second = _pilot_call(local_pilot, resume=True)
    assert first["converted"] == second["reused"] == 2
    assert second["converted"] == 0 and factory.call_count == 1
    assert len(second["runs"][0]["attempts"]) == 1
    review = json.loads((project / "outputs/pilot/manifest-review.json").read_text())
    assert all(item["result"] and item["silhouette"] and item["human_decision"] == "pending"
               for item in review["items"])
    assert all(item["stage_seconds"]["repair"] == 0.01 for item in review["items"])
    with sqlite3.connect(registry) as db:
        assert db.execute("SELECT COUNT(*) FROM resource_locations WHERE kind='engravings'").fetchone()[0] == 0


@pytest.fixture
def recipe_pilot(local_pilot, monkeypatch):
    """The local pilot with a style reference, frame crop, own canvas and subject notes."""
    from PIL import Image
    from services.engraving_local_config import resolve_config
    project, registry, sources, _, model, factory = local_pilot
    style = project / "outputs/styles/reference.png"
    style.parent.mkdir(parents=True)
    Image.new("RGB", (40, 24), (10, 20, 30)).save(style)

    def frame(project, source, output):
        Image.new("RGB", (400, 300), (90, 80, 70)).save(output)
        return output
    monkeypatch.setattr("services.resource_publication.prepare_registered_frame", frame)
    record = resolve_silhouette(project, json.loads(sources[1].read_text())["instance_id"], registry=registry)["record"]
    video = project / "media/videos" / record["media_type"] / record["filename"]
    video.parent.mkdir(parents=True, exist_ok=True)
    video.touch()
    config = resolve_config(overrides={
        "evidence": {"max_context_frames": 0, "frame_crop_padding": [0, 0, 0.5, 0.5]},
        "repair": {"prompt_template": "Prepare the $label. $note", "true_cfg_scale": 4.0},
        "engrave": {"prompt_template": "Engrave the $label. $note", "output_size": 512, "negative_prompt": " ",
                    "fit_margin_fraction": 0.1, "shadow_lift": {"floor": 70, "gamma": 0.7},
                    "style_reference": {"path": "outputs/styles/reference.png", "sha256": digest(style)}},
        "alpha": {"ink_levels": [20, 225], "clip_to_object": True},
        "subjects": {"*": {"note": "generic"}, record["instance_id"]: {"note": "own note"}},
    })
    return project, registry, sources, config, model, factory


def test_recipe_batch_orders_object_before_style_and_retains_provenance(recipe_pilot):
    from PIL import Image
    from services.engraving_local_review import render_review
    from services.resource_publication import read_generation_run
    project, registry, sources, config, model, factory = recipe_pilot
    summary = _pilot_call(recipe_pilot)
    assert summary["needs_review"] == 2
    repair, engrave = (call.kwargs for call in model.edit.call_args_list[:2])
    assert repair["prompt"].endswith("generic") and engrave["prompt"].endswith("generic")
    assert model.edit.call_args_list[3].kwargs["prompt"].endswith("own note")
    assert len(repair["images"]) == 2 and repair["height"] == 1024
    assert [image.size for image in engrave["images"]] == [(256, 256), (40, 24)]
    assert engrave["images"][1].getpixel((0, 0)) == (10, 20, 30)
    assert (engrave["height"], engrave["width"], engrave["negative_prompt"]) == (512, 512, " ")
    with sqlite3.connect(registry) as db:
        db.row_factory = sqlite3.Row
        row = dict(db.execute("SELECT * FROM generation_runs ORDER BY rowid").fetchone())
        assert db.execute("SELECT COUNT(*) FROM resource_locations WHERE kind='engravings'").fetchone()[0] == 0
    _, _, artifacts = read_generation_run(project, row)
    run = json.loads(artifacts["provider-run.json"].read_text())
    ordered = [[(i["picture"], i["artifact"]) for i in stage["ordered_inputs"]] for stage in run["stages"][:2]]
    assert ordered == [[(1, "subject.png"), (2, "frame-crop.png")], [(1, "engraving-input.png"), (2, "style-reference.png")]]
    for stage in run["stages"][:2]:
        for entry in stage["ordered_inputs"]:
            with Image.open(artifacts[entry["artifact"]]) as image:
                assert hashlib.sha256(image.convert("RGB").tobytes()).hexdigest() == entry["rgb_sha256"]
    assert digest(artifacts["style-reference.png"]) == config["engrave"]["style_reference"]["sha256"]
    sheets = render_review(summary["manifest"])
    assert [sheet.name for sheet in sheets] == [
        "manifest-review-01.png", "manifest-review-02.png", "manifest-contact-01.png", "manifest-index.html"]
    assert "2 of 2 finished" in sheets[-1].read_text()
    assert _pilot_call(recipe_pilot, resume=True)["reused"] == 2 and factory.call_count == 1


def test_recipe_style_change_fails_before_inference_or_reservation(recipe_pilot):
    from services.engraving_local_pipeline import convert_one
    project, registry, sources, config, model, factory = recipe_pilot
    (project / "outputs/styles/reference.png").write_bytes(b"different")
    with pytest.raises(ValueError, match="not the configured digest"):
        convert_one(project, sources[0], config=config, model=model, registry=registry, approved=True)
    assert model.edit.call_count == 0
    with sqlite3.connect(registry) as db:
        assert db.execute("SELECT COUNT(*) FROM generation_runs").fetchone()[0] == 0


def test_recipe_resume_retries_engraving_failure_and_reuses_reviewed_preparation(recipe_pilot):
    import copy
    from services.engraving_local_pipeline import convert_batch
    project, registry, sources, config, model, factory = recipe_pilot
    working, calls = model.edit.side_effect, []

    def fail_second_call(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise RuntimeError("fixture engraving failure")
        return working(**kwargs)
    model.edit.side_effect = fail_second_call
    first = _pilot_call(recipe_pilot)
    assert (first["failed"], first["needs_review"]) == (1, 1)
    assert first["runs"][0]["attempts"][0]["stage"] == "engrave"
    resumed = _pilot_call(recipe_pilot, resume=True)
    assert (resumed["converted"], resumed["reused"], resumed["failed"]) == (1, 1, 0)

    item = resumed["runs"][0]
    number = item["attempts"][-1]["reservation"]["number"]
    reuse = copy.deepcopy(config)
    reuse["repair"]["reuse_runs"] = {item["instance_id"]: number}
    before = model.edit.call_count
    arguments = {"config": reuse, "registry": registry, "approved": True,
                 "manifest_path": project / "outputs/reuse/manifest.json"}
    reused = convert_batch(project, sources[:1], **arguments)
    assert reused["needs_review"] == 1 and model.edit.call_count == before + 1
    assert Path(reused["runs"][0]["preparation"]).read_bytes() == Path(item["preparation"]).read_bytes()
    assert reused["runs"][0]["input"]["preparation"]["number"] == number
    assert convert_batch(project, sources[:1], resume=True, **arguments)["reused"] == 1
    reuse["repair"]["reuse_runs"] = {item["instance_id"]: 99}
    with pytest.raises(ValueError, match="No local run 99"):
        convert_batch(project, sources[:1], **{**arguments, "manifest_path": project / "outputs/bad/manifest.json"})


def test_supplied_preparation_is_authenticated_engraved_unchanged_and_recorded(recipe_pilot):
    import copy
    from PIL import Image
    from services.engraving_local_pipeline import convert_batch
    project, registry, sources, config, model, factory = recipe_pilot
    identity = json.loads(sources[0].read_text())["instance_id"]
    image = project / "outputs/matte.png"
    Image.new("RGB", (1024, 1024), "white").save(image)
    with Image.open(image) as opened:
        opened.paste((90, 90, 90), (200, 200, 800, 800))
        opened.save(image)
    supplied = {"path": "outputs/matte.png", "sha256": digest(image), "origin": "tone edit of run 1"}
    config = copy.deepcopy(config)
    config["repair"]["preparation_images"] = {identity: supplied}
    arguments = {"config": config, "registry": registry, "approved": True,
                 "manifest_path": project / "outputs/matte/manifest.json"}
    summary = convert_batch(project, sources[:1], **arguments)
    assert summary["needs_review"] == 1 and model.edit.call_count == 1
    item = summary["runs"][0]
    assert Path(item["preparation"]).read_bytes() == image.read_bytes()
    assert item["input"]["preparation"] == supplied
    record = json.loads((Path(item["run_path"]).parent / "provider-run.json").read_text())
    assert record["stages"][0]["reused_from"] == supplied
    assert convert_batch(project, sources[:1], resume=True, **arguments)["reused"] == 1
    image.write_bytes(image.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="configured digest"):
        convert_batch(project, sources[:1], **{**arguments, "manifest_path": project / "outputs/again/manifest.json"})
    assert model.edit.call_count == 1


def _identity(source):
    return json.loads(Path(source).read_text())["instance_id"]


def _run_row(registry, instance, number):
    with sqlite3.connect(registry) as db:
        db.row_factory = sqlite3.Row
        return dict(db.execute("SELECT * FROM generation_runs WHERE instance_id=? AND number=?", (instance, number)).fetchone())


def _staged(pilot, first, last=None, *, source=0, config=None, **kwargs):
    from services.engraving_local_workflow import run_stages
    project, registry, sources, recipe, model, factory = pilot
    return run_stages(project, _identity(sources[source]), first=first, last=last, registry=registry, approved=True,
                      config=recipe if first == "extract" else config, **kwargs)


def test_staged_run_keeps_every_stage_and_reruns_from_a_retained_one(recipe_pilot):
    from PIL import Image
    from services.engraving_local_workflow import OUTPUT, load_run
    from services.resource_publication import publish_registered_engraving_run
    project, registry, sources, config, model, factory = recipe_pilot
    instance = _identity(sources[0])
    first = _staged(recipe_pilot, "extract", "transparency")
    assert first["status"] == "needs_review" and model.edit.call_count == 2
    loaded = load_run(project, instance, 1, registry=registry)
    assert set(OUTPUT.values()) <= set(loaded["files"]) and "01-frame.png" in loaded["files"]
    engraved = model.edit.call_args_list[1].kwargs["images"]
    with Image.open(loaded["files"]["04-reference.png"]) as reference:
        assert engraved[0].tobytes() == reference.convert("RGB").tobytes()
    assert engraved[1].size == (40, 24)
    before = _run_row(registry, instance, 1)

    second = _staged(recipe_pilot, "reference", from_run=1,
                     overrides={"engrave": {"shadow_lift": {"floor": 120, "gamma": 0.5}}})
    assert second["status"] == "partial" and model.edit.call_count == 2
    files = load_run(project, instance, 2, registry=registry)["files"]
    assert "05-engraving-raw.png" not in files
    assert digest(files["03-reconstruction-clean.png"]) == digest(loaded["files"]["03-reconstruction-clean.png"])
    assert digest(files["04-reference.png"]) != digest(loaded["files"]["04-reference.png"])
    with pytest.raises(ValueError, match="stopped before its final engraving"):
        publish_registered_engraving_run(project, registry, instance, "local", 2, approved=True)

    third = _staged(recipe_pilot, "engrave", "transparency", from_run=2)
    assert model.edit.call_count == 3
    stages = {stage["stage"]: stage for stage in third["stages"]}
    assert stages["reconstruct"]["made_in_run"] == 1 and stages["reconstruct"]["carried_from"]["number"] == 2
    assert stages["reference"]["made_in_run"] == 2 and stages["engrave"]["made_in_run"] == 3
    assert stages["engrave"]["inputs"]["04-reference.png"] == digest(files["04-reference.png"])
    assert stages["engrave"]["settings"]["seed"] == 42 and stages["engrave"]["model"]["pipeline_repo"] == "fixture/local"
    assert _run_row(registry, instance, 1) == before
    with sqlite3.connect(registry) as db:
        assert db.execute("SELECT COUNT(*) FROM resource_locations WHERE kind='engravings'").fetchone()[0] == 0
    linked = publish_registered_engraving_run(project, registry, instance, "local", 3, approved=True)
    assert digest(linked["image"]) == stages["transparency"]["outputs"]["08-engraving.png"]


def test_staged_stages_from_older_run_and_hand_edited_reference(recipe_pilot, tmp_path):
    from PIL import Image
    from services.engraving_local_pipeline import convert_one
    from services.engraving_local_workflow import load_run
    project, registry, sources, config, model, factory = recipe_pilot
    instance = _identity(sources[0])
    convert_one(project, sources[0], config=config, model=model, registry=registry, approved=True)
    loaded = load_run(project, instance, 1, registry=registry)
    status = {stage["stage"]: stage["status"] for stage in loaded["record"]["stages"]}
    assert [name for name, state in status.items() if state == "not retained"] == [
        "clean-reconstruction", "clean-engraving", "segment"]
    with pytest.raises(ValueError, match="start at 'clean-engraving'"):
        _staged(recipe_pilot, "segment", from_run=1)
    finished = _staged(recipe_pilot, "clean-engraving", "transparency", from_run=1)
    assert model.edit.call_count == 2 and finished["status"] == "needs_review"

    edited = tmp_path / "edited.png"
    with Image.open(loaded["files"]["04-reference.png"]) as reference:
        reference.convert("RGB").point(lambda value: min(255, value + 40)).save(edited)
    with pytest.raises(ValueError, match="needs a note"):
        _staged(recipe_pilot, "reference", from_run=1, image=edited)
    run = _staged(recipe_pilot, "reference", "engrave", from_run=1, image=edited, note="lightened by hand")
    stage = next(stage for stage in run["stages"] if stage["stage"] == "reference")
    assert (stage["status"], stage["supplied"]["note"], stage["supplied"]["sha256"]) == (
        "supplied", "lightened by hand", digest(edited))
    with Image.open(edited) as image:
        assert model.edit.call_args.kwargs["images"][0].tobytes() == image.tobytes()


@pytest.mark.parametrize("failure", [RuntimeError("out of memory"), KeyboardInterrupt()])
def test_staged_batch_resumes_after_last_finished_stage(recipe_pilot, failure):
    from services.engraving_local_review import render_review
    project, registry, sources, config, model, factory = recipe_pilot
    working = model.edit.side_effect
    calls = []

    def fail_first_engraving(**kwargs):
        calls.append(kwargs["prompt"].split()[0])
        if calls == ["Prepare", "Engrave"]:
            raise failure
        return working(**kwargs)
    model.edit.side_effect = fail_first_engraving
    if isinstance(failure, KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            _pilot_call(recipe_pilot, staged=True)
        expected = ["Prepare", "Engrave", "Engrave", "Prepare", "Engrave"]
    else:
        assert _pilot_call(recipe_pilot, staged=True)["failed"] == 1
        expected = ["Prepare", "Engrave", "Prepare", "Engrave", "Engrave"]
    summary = _pilot_call(recipe_pilot, resume=True)
    assert calls == expected and summary["needs_review"] == 2
    item = summary["runs"][0]
    assert [attempt["reservation"]["number"] for attempt in item["attempts"]] == [1, 2]
    record = json.loads((Path(item["run_path"]).parent / "provider-run.json").read_text())
    assert record["stages"][3]["carried_from"]["number"] == 1
    assert Path(item["reference"]).name == "04-reference.png" and Path(item["foreground_mask"]).is_file()
    assert "2 of 2 finished" in render_review(summary["manifest"])[-1].read_text()
    assert _pilot_call(recipe_pilot, resume=True)["reused"] == 2 and len(calls) == 5


def test_staged_batch_does_not_reuse_a_changed_stage_file(recipe_pilot):
    project, registry, sources, config, model, factory = recipe_pilot
    working = model.edit.side_effect
    model.edit.side_effect = [working(), RuntimeError("stop"), working(), working()]
    summary = _pilot_call(recipe_pilot, staged=True)
    attempt = Path(summary["runs"][0]["attempts"][0]["run_path"]).parent
    (attempt / "02-reconstruction.png").write_bytes(b"changed")
    model.edit.side_effect = working
    _pilot_call(recipe_pilot, resume=True)
    assert [call.kwargs["prompt"].split()[0] for call in model.edit.call_args_list[-2:]] == ["Prepare", "Engrave"]


def test_stage_cli_review_page_and_decision_change_no_link(recipe_pilot, monkeypatch, capsys):
    import cli
    project, registry, sources, config, model, factory = recipe_pilot
    instance = _identity(sources[0])
    recipe = project / "outputs/recipe.json"
    recipe.write_text(json.dumps(config))
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)

    def crossing(*arguments):
        args = cli.build_parser(read_preferences=False).parse_args(["engraving", *arguments])
        args.func(args)
        return capsys.readouterr().out
    common = ("--instance-id", instance, "--resource-registry", str(registry))
    out = crossing("extract", *common, "--config", "outputs/recipe.json", "--through", "reconstruct")
    assert "clean-reconstruction --instance-id" in out and model.edit.call_count == 1
    crossing("clean-reconstruction", *common, "--from-run", "1", "--through", "transparency")
    before = _run_row(registry, instance, 2)
    out = crossing("review", *common, "--run-number", "2", "--state", "rejected", "--note", "sole <lost>")
    page = Path(out.strip().rsplit(": ", 1)[1])
    text = page.read_text()
    assert all(f"{number}. " in text for number in range(1, 10)) and "sole &lt;lost&gt;" in text
    assert {"03-clean-reconstruction-check.png", "06-clean-engraving-check.png", "07-segment-check.png"} <= {
        path.name for path in page.parent.iterdir()}
    crossing("review", *common, "--run-number", "2", "--state", "accepted")
    decisions = json.loads((page.parent / "decisions.json").read_text())["decisions"]
    assert [row["state"] for row in decisions] == ["rejected", "accepted"]
    assert _run_row(registry, instance, 2) == before
    with sqlite3.connect(registry) as db:
        assert db.execute("SELECT COUNT(*) FROM resource_locations WHERE kind='engravings'").fetchone()[0] == 0
    with pytest.raises(SystemExit):
        crossing("segment", *common, "--from-run", "1")
    assert "start at 'clean-engraving'" in capsys.readouterr().err


@pytest.mark.parametrize("arguments,message", [
    (["review", "--source", "x.json", "--state", "accepted"], "require --approved-resource-edit"),
    (["review", "--instance-id", "x"], "needs --run-number"),
    (["review", "--manifest", "m.json", "--state", "accepted"], "only renders review pages"),
    (["reference", "--instance-id", "x", "--from-run", "1", "--image", "a.png"], "must be used together"),
    (["batch", "--provider", "openai", "--staged"], "--staged"),
])
def test_stage_cli_rejects_ambiguous_arguments(arguments, message, capsys):
    import cli
    with pytest.raises(SystemExit):
        cli.build_parser(read_preferences=False).parse_args(["engraving", *arguments])
    assert message in capsys.readouterr().err


def test_review_marks_removed_shadow_kept_outside_ink_and_blank_areas():
    from PIL import Image, ImageDraw
    from services.engraving_local_review import _engraving_cleanup, _mask_view
    reference = Image.new("RGB", (400, 400), "white")
    ImageDraw.Draw(reference).rectangle((100, 60, 300, 260), fill=(120, 120, 120))
    raw = Image.new("RGB", (400, 400), "white")
    draw = ImageDraw.Draw(raw)
    draw.rectangle((100, 60, 300, 260), outline="black", width=4)
    draw.line((120, 240, 280, 240), fill="black", width=3)
    clean = raw.copy()
    draw.line((150, 320, 260, 320), fill="black", width=5)
    for image in (draw, ImageDraw.Draw(clean)):
        image.line((340, 100, 340, 160), fill="black", width=5)
    marked = _engraving_cleanup(raw, clean, reference).convert("RGB")
    assert marked.getpixel((200, 320)) == (220, 0, 0) and marked.getpixel((340, 130)) == (255, 140, 0)
    assert len(set(marked.getpixel((200, 240)))) == 1
    mask = Image.new("L", (400, 400), 0)
    ImageDraw.Draw(mask).rectangle((100, 60, 300, 260), fill=255)
    view, blanks = _mask_view(clean, mask)
    assert blanks == 1 and view.convert("RGB").getpixel((200, 150)) == (0, 110, 255)
    assert view.convert("RGB").getpixel((20, 20)) == (150, 60, 200)


def test_batch_cli_explicit_instances_are_unlinked_and_reprocessable(recipe_pilot, monkeypatch):
    import cli
    project, registry, sources, config, model, factory = recipe_pilot
    identity = json.loads(sources[1].read_text())["instance_id"]
    recipe = project / "recipe.json"
    recipe.write_text(json.dumps(config))
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    monkeypatch.setattr("services.engraving_batch.scan_best_silhouettes",
                        lambda *args, **kwargs: pytest.fail("Exact selection must not run discovery"))

    def run(*arguments):
        args = cli.build_parser(read_preferences=False).parse_args(
            ["engraving", *arguments, "--resource-registry", str(registry)])
        args.func(args)
    run("batch", "--instance-id", identity, "--config", str(recipe), "--manifest", "outputs/exact/manifest.json")
    manifest = json.loads((project / "outputs/exact/manifest.json").read_text())
    assert [item["instance_id"] for item in manifest["items"]] == [identity]
    assert (project / "outputs/exact/manifest-review-01.png").is_file()
    calls = model.edit.call_count
    run("reprocess", "--instance-id", identity, "--run-number", "1")
    with pytest.raises(SystemExit):
        run("reprocess", "--instance-id", identity, "--run-number", "1", "--link")
    run("generate", "--source", str(sources[1]), "--config", str(recipe), "--preparation-run", "1")
    assert model.edit.call_count == calls + 1
    with sqlite3.connect(registry) as db:
        assert db.execute("SELECT number,state FROM generation_runs WHERE instance_id=? ORDER BY number",
                          (identity,)).fetchall() == [(1, "complete"), (2, "complete"), (3, "complete")]
        assert db.execute("SELECT COUNT(*) FROM resource_locations WHERE kind='engravings'").fetchone()[0] == 0


def test_batch_cli_selection_file_preflight_is_read_only_then_runs_in_order(recipe_pilot, monkeypatch, capsys):
    import cli
    project, registry, sources, config, model, factory = recipe_pilot
    identities = [json.loads(source.read_text())["instance_id"] for source in reversed(sources)]
    (project / "recipe.json").write_text(json.dumps(config))
    selection = project / "outputs/selection.txt"
    selection.write_text("# ordered\n" + "".join(f"{identity}  note\n" for identity in identities))
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)

    def run(*arguments):
        args = cli.build_parser(read_preferences=False).parse_args(
            ["engraving", "batch", "--config", "recipe.json", "--instance-file", "outputs/selection.txt",
             "--resource-registry", str(registry), *arguments])
        args.func(args)
    run("--preflight")
    report = json.loads(capsys.readouterr().out)
    assert report["selection"] == {"requested": 2, "eligible": 2, "already_linked": 0, "errors": []}
    assert factory.call_count == 0 and not list((project / "outputs").rglob("manifest*"))
    run("--manifest", "outputs/run/manifest.json", "--max-hours", "8", "--min-free-gib", "0.001")
    manifest = json.loads((project / "outputs/run/manifest.json").read_text())
    assert [item["instance_id"] for item in manifest["items"]] == identities
    assert manifest["sessions"][0]["limits"] == {"max_hours": 8.0, "min_free_gib": 0.001}
    selection.write_text(identities[0] + "\ntmdb_9@f000001-f000002#0001\n")
    with pytest.raises(ValueError, match="preflight failed"):
        run("--preflight")


def test_batch_time_limit_finishes_current_item_and_resumes_the_rest(local_pilot, monkeypatch):
    import services.engraving_local_batch as batch
    project, registry, sources, config, model, factory = local_pilot
    clock = [1000.0]
    monkeypatch.setattr(batch.time, "time", lambda: clock[0])
    working = model.edit.side_effect

    def slow(**kwargs):
        clock[0] += 1800
        return working(**kwargs)
    model.edit.side_effect = slow
    first = _pilot_call(local_pilot, max_hours=0.75)
    assert (first["state"], first["stop_reason"]) == ("stopped", "time limit reached")
    assert (first["needs_review"], first["pending"], first["failed"]) == (1, 1, 0)
    assert first["runs"][1]["attempts"] == []
    second = _pilot_call(local_pilot, resume=True)
    assert (second["state"], second["converted"], second["reused"]) == ("complete", 1, 1)


@pytest.mark.parametrize("cause", ["storage", "readiness", "failures"])
def test_batch_stops_safely_without_consuming_remaining_items(local_pilot, monkeypatch, cause):
    from types import SimpleNamespace
    import services.engraving_local_batch as batch
    project, registry, sources, config, model, factory = local_pilot
    limits = {}
    if cause == "storage":
        monkeypatch.setattr(batch.shutil, "disk_usage", lambda path: SimpleNamespace(free=1 << 30))
        limits["min_free_gib"] = 2
    else:
        model.edit.side_effect = RuntimeError("fixture device lost")
        if cause == "failures":
            monkeypatch.setattr(batch, "MAX_CONSECUTIVE_FAILURES", 1)
        else:
            reports = iter([{"ok": True}, {"ok": False, "errors": ["CUDA unavailable"]}])
            monkeypatch.setattr(batch, "preflight", lambda *args, **kwargs: next(reports))
    summary = _pilot_call(local_pilot, **limits)
    expected = {"storage": "free storage below", "readiness": "CUDA unavailable", "failures": "consecutive"}
    assert summary["state"] == "stopped" and expected[cause] in summary["stop_reason"]
    assert summary["pending"] == (2 if cause == "storage" else 1)
    with sqlite3.connect(registry) as db:
        assert db.execute("SELECT COUNT(*) FROM generation_runs").fetchone()[0] == (0 if cause == "storage" else 1)


def test_local_pilot_partial_failure_retries_only_failed_new_ordinal(local_pilot):
    project, registry, sources, config, model, factory = local_pilot
    normal = model.edit.side_effect
    calls = 0

    def edit(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("fixture inference failure")
        return normal(**kwargs)

    model.edit.side_effect = edit
    first = _pilot_call(local_pilot)
    assert first["failed"] == 1 and first["converted"] == 1
    failed = first["runs"][1]["attempts"][0]
    assert failed["stage"] == "repair" and "fixture inference failure" in failed["error"]
    model.edit.side_effect = normal
    second = _pilot_call(local_pilot, resume=True)
    assert second["converted"] == second["reused"] == 1
    assert second["runs"][1]["attempts"][-1]["reservation"]["number"] == 2
    assert second["runs"][0]["run_sha256"] == first["runs"][0]["run_sha256"]


def test_local_pilot_interrupt_abandons_reserved_attempt_without_recycling(local_pilot):
    project, registry, sources, config, model, factory = local_pilot
    normal = model.edit.side_effect
    model.edit.side_effect = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        _pilot_call(local_pilot)
    state = json.loads((project / "outputs/pilot/manifest.json").read_text())
    assert state["state"] == state["items"][0]["status"] == "interrupted"
    model.edit.side_effect = normal
    result = _pilot_call(local_pilot, resume=True)
    assert result["converted"] == 2
    with sqlite3.connect(registry) as db:
        assert db.execute("SELECT state FROM generation_runs WHERE number=1 ORDER BY instance_id").fetchall() == [
            ("abandoned",), ("complete",)]


def test_local_pilot_recovers_prepared_run_without_new_inference(local_pilot, monkeypatch):
    from services.resource_publication import complete_registered_engraving_run
    original = complete_registered_engraving_run

    def interrupted(*args, **kwargs):
        def stop(stage):
            if stage == "run-installed":
                raise KeyboardInterrupt()
        return original(*args, **kwargs, interrupt=stop)

    monkeypatch.setattr("services.resource_publication.complete_registered_engraving_run", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _pilot_call(local_pilot)
    count = local_pilot[4].edit.call_count
    monkeypatch.setattr("services.resource_publication.complete_registered_engraving_run", original)
    result = _pilot_call(local_pilot, resume=True)
    assert result["reused"] == 1 and result["converted"] == 1
    assert local_pilot[4].edit.call_count == count + 2


@pytest.mark.parametrize("changed", ["artifact", "prompt", "model", "config"])
def test_local_pilot_resume_rejects_changed_evidence(local_pilot, monkeypatch, changed):
    project, registry, sources, config, model, factory = local_pilot
    first = _pilot_call(local_pilot)
    count = model.edit.call_count
    if changed == "artifact":
        Path(first["runs"][0]["result"]).write_bytes(b"corrupt")
    elif changed == "prompt":
        prompt = project / "prompts/engravings-local/engrave-test.txt"
        prompt.parent.mkdir(parents=True)
        prompt.write_text("changed prompt")
    elif changed == "model":
        monkeypatch.setattr("services.engraving_local_batch.model_commitment", lambda *args: {"fixture": "changed"})
    else:
        config["run"]["seed"] = 43
    with pytest.raises(ValueError):
        _pilot_call(local_pilot, resume=True)
    assert model.edit.call_count == count


def test_local_pilot_startup_failure_is_durable_and_retryable(local_pilot):
    project, registry, sources, config, model, factory = local_pilot
    factory.side_effect = RuntimeError("fixture load failure")
    with pytest.raises(RuntimeError, match="fixture load failure"):
        _pilot_call(local_pilot)
    manifest = json.loads((project / "outputs/pilot/manifest.json").read_text())
    assert all(item["status"] == "failed" and item["attempts"][-1]["stage"] == "model_initialization"
               for item in manifest["items"])
    assert manifest["elapsed_seconds"] > 0
    factory.side_effect = None
    assert _pilot_call(local_pilot, resume=True)["converted"] == 2


def test_local_pilot_evidence_failure_keeps_run_identity(local_pilot, monkeypatch):
    from services.engraving_local_evidence import assemble_evidence
    monkeypatch.setattr("services.engraving_local_evidence.assemble_evidence",
                        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("fixture evidence error")))
    result = _pilot_call(local_pilot)
    assert result["failed"] == 2
    assert all(item["attempts"][-1]["stage"] == "evidence" and
               item["attempts"][-1]["reservation"]["number"] == 1 for item in result["runs"])
    monkeypatch.setattr("services.engraving_local_evidence.assemble_evidence", assemble_evidence)
    assert _pilot_call(local_pilot, resume=True)["converted"] == 2


def test_local_pilot_rejected_run_is_reviewed_not_retried(local_pilot, monkeypatch):
    monkeypatch.setattr("services.engraving_local_validate.validate_result",
                        lambda *args: {"status": "rejected", "automatic_failures": ["fixture"]})
    assert _pilot_call(local_pilot)["rejected"] == 2
    assert _pilot_call(local_pilot, resume=True)["reused"] == 2
    assert local_pilot[5].call_count == 1


def test_batch_notification_failure_and_transport_errors_do_not_leak_secrets(tmp_path, monkeypatch, capsys):
    import urllib.error
    from services.notify import _post_chunk
    from services.engraving_local_batch import notify_batch
    secret = "https://discord.invalid/secret-token"
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda *args, **kwargs: (_ for _ in ()).throw(urllib.error.URLError(secret)))
    assert not _post_chunk(secret, "test")
    monkeypatch.setattr("services.notify.discord_notify", lambda *args: False)
    assert not notify_batch(tmp_path, "test", tmp_path / "outputs/pilot.json")
    assert not json.loads((tmp_path / "outputs/pilot-notification.json").read_text())["delivered"]
    assert secret not in capsys.readouterr().out


def test_local_pilot_cli_resume_uses_frozen_selection_and_notifies(local_pilot, monkeypatch):
    import cli
    project, registry, sources, config, model, factory = local_pilot
    first = _pilot_call(local_pilot)
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    monkeypatch.setattr("services.engraving_batch.scan_best_silhouettes",
                        lambda *args, **kwargs: pytest.fail("Resume must not rediscover"))
    delivered = []
    monkeypatch.setattr("services.notify.discord_notify", lambda message, project: delivered.append(message) or True)
    args = cli.build_parser(read_preferences=False).parse_args([
        "engraving", "batch", "--resume", first["manifest"], "--notification",
    ])
    args.func(args)
    assert factory.call_count == 1
    assert "reused=2" in delivered[0] and "Elapsed active time" in delivered[0]
    monkeypatch.setattr("services.notify.discord_notify", lambda *args: False)
    with pytest.raises(SystemExit) as exc:
        args.func(args)
    assert exc.value.code == 1


def test_local_pilot_cli_notifies_early_initialization_failure(local_pilot, monkeypatch):
    import cli
    project, registry, sources, config, model, factory = local_pilot
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    monkeypatch.setattr(cli, "_local_engraving_config", lambda args: config)
    delivered = []
    monkeypatch.setattr("services.notify.discord_notify", lambda message, project: delivered.append(message) or True)
    factory.side_effect = RuntimeError("fixture initialization")
    args = cli.build_parser(read_preferences=False).parse_args([
        "engraving", "batch", "--manifest", str(project / "outputs/cli/manifest.json"),
        "--limit", "1", "--notify",
    ])
    with pytest.raises(RuntimeError, match="fixture initialization"):
        args.func(args)
    assert len(delivered) == 1 and "failed/interrupted" in delivered[0]
    state = json.loads((project / "outputs/cli/manifest.json").read_text())
    assert len(state["items"]) == 1 and state["state"] == "failed"


def test_local_preflight_reports_cuda_unavailable_without_model_load(tmp_path, monkeypatch):
    from services.engraving_local_batch import preflight
    from services.engraving_local_config import resolve_config
    monkeypatch.setattr("services.engraving_local_model.validate_model", lambda *args: tmp_path)
    monkeypatch.setattr("services.engraving_local_model.describe_device", lambda: {"cuda_available": False})
    monkeypatch.setattr("services.engraving_local_model.LocalEngravingModel",
                        lambda *args: pytest.fail("Preflight must not load weights"))
    report = preflight(tmp_path, resolve_config())
    assert report["free_storage_bytes"] > 0 and not report["ok"]
    assert "permissions may differ" in report["errors"][0]
    assert preflight(tmp_path, resolve_config(), require_cuda=False)["ok"]


def test_local_pilot_preflight_failure_is_recorded_for_every_selected_item(local_pilot, monkeypatch):
    monkeypatch.setattr("services.engraving_local_batch.preflight",
                        lambda *args, **kwargs: {"ok": False, "errors": ["fixture unavailable"]})
    with pytest.raises(ValueError, match="fixture unavailable"):
        _pilot_call(local_pilot)
    state = json.loads((local_pilot[0] / "outputs/pilot/manifest.json").read_text())
    assert len(state["items"]) == 2
    assert all(item["attempts"][-1]["stage"] == "preflight" for item in state["items"])
    local_pilot[5].assert_not_called()


def test_local_model_commitment_hashes_selected_weights_not_other_backends(tmp_path, monkeypatch):
    from services.engraving_local_batch import model_commitment
    from services.engraving_local_config import resolve_config
    monkeypatch.setattr("services.engraving_local_model.validate_model", lambda *args: tmp_path)
    weight = tmp_path / "qwen-image-edit-2511-Q8_0.gguf"
    weight.write_bytes(b"first")
    (tmp_path / "qwen-image-edit-2511-Q4_K_M.gguf").write_bytes(b"unused")
    before = model_commitment(tmp_path, resolve_config())
    assert len(before["files"]) == 1
    weight.write_bytes(b"other")
    assert model_commitment(tmp_path, resolve_config()) != before


@pytest.mark.parametrize("arguments", [
    ["--limit", "0"], ["--limit", "-1"],
    ["--provider", "openai", "--resume", "outputs/batch.json"],
])
def test_local_batch_rejects_unbounded_or_unsupported_options(arguments):
    import cli
    with pytest.raises(SystemExit) as exc:
        cli.build_parser(read_preferences=False).parse_args(["engraving", "batch", *arguments])
    assert exc.value.code == 2




def test_annotation_enumeration_and_commit(writable):
    project, registry, instance, content, image = writable
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    collection = locations.annotation_artifacts(project, record, "movie", registry=registry)
    assert collection["layout"] == "media-first-v1" and len(collection["expected"]) == 8
    assert not collection["missing_required"] and ".log" in collection["optional"]
    target = locations.annotation_destination(project, record, "movie")
    assert locations.resolve_annotation(project, "film.mp4", "movie", registry=registry) == target
    store = ResourceStore(project, registry, approved=True)
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 1
    assert locations.resolve_annotation(project, "film.mp4", "movie", registry=registry) == target
    with pytest.raises(ValueError):
        store.commit_annotation_layout(record, "movie", "media-first-v1", expected_revision=0)


@pytest.mark.parametrize("stage", [None, "prepared", "metadata-written"])
def test_missing_field_correction_contract(writable, stage):
    project, registry, instance, content, image = writable
    reference = "data/silhouettes/catalog/movie/film/field/object_0009.json"
    path = project / reference
    historical = {key: content[key] for key in ("media_id", "media_type", "shot_id", "filename", "label")}
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(historical))
    with sqlite3.connect(registry) as database:
        database.execute("INSERT INTO adoption_exceptions VALUES(?,?,?)", (reference, "missing field", json.dumps({"reference": reference})))
    before = path.read_bytes()
    proposal = propose_missing_field(project, reference, "objects", "field")
    assert path.read_bytes() == before and "field" not in historical
    with pytest.raises(ValueError):
        apply_missing_field(project, registry, proposal, approval="unapproved", approved=True)
    def interrupt(current):
        if current == stage:
            raise RuntimeError("interrupted")
    if stage:
        with pytest.raises(RuntimeError):
            apply_missing_field(project, registry, proposal, approval=proposal["approval_token"], approved=True, interrupt=interrupt)
        assert correction_status(project, registry, reference)[0]["state"] == "prepared"
    assert apply_missing_field(project, registry, proposal, approval=proposal["approval_token"], approved=True)["state"] == "applied"
    assert json.loads(path.read_text()) == {**historical, "field": "objects"}
    assert not apply_missing_field(project, registry, proposal, approval=proposal["approval_token"], approved=True)["changed"]


@pytest.mark.parametrize("change", ["identity", "field", "frame", "bbox", "media", "mode"])
def test_contradictory_metadata_rejected(writable, change):
    project, registry, instance, content, image = writable
    changes = {"identity": {"instance_id": instance.replace("#0001", "#0002")}, "field": {"field": "settings"},
               "frame": {"frame": 999}, "bbox": {"bbox": [2, 0, 5, 5]}, "media": {"media_id": "tmdb_2"},
               "mode": {"resource_kind": "engravings"}}
    content.update(changes[change])
    with pytest.raises(ValueError, match="rejected"):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    assert publication_status(project, registry) == []


def test_dirty_and_historical_validation(writable):
    project, registry, instance, content, image = writable
    binding = locations.registered_instance(project, registry, instance)
    historical = {key: value for key, value in content.items() if key not in ("publication_contract", "instance_id")}
    assert validate_metadata(project, binding, historical, "silhouettes")["state"] == "historical"
    dirty = locations.source_validation(instance, content["shot_id"], registered_frame=12, current_frame=13)
    content["source_validation"] = dirty
    assert validate_metadata(project, binding, content, "silhouettes")["dirty"]
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    assert resolve_silhouette(project, instance, registry=registry)["record"]["source_validation"] == dirty


def test_reader_detects_committed_pair_tampering(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    result = resolve_silhouette(project, instance, registry=registry)
    result["image"].write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        resolve_silhouette(project, instance, registry=registry)


def test_concurrent_publishers_require_revision(writable):
    from concurrent.futures import ThreadPoolExecutor
    project, registry, instance, content, image = writable
    def attempt():
        try:
            return publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)["revision"]
        except ValueError as error:
            return str(error)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(attempt), executor.submit(attempt)]
        results = [future.result(timeout=10) for future in futures]
    assert results.count(1) == 1 and any("revision changed" in str(result) for result in results)
    assert resolve_silhouette(project, instance, registry=registry)["revision"] == 1


def test_commit_failure_is_explicitly_recoverable(writable, monkeypatch):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    original = resolve_silhouette(project, instance, registry=registry)
    before = original["metadata"].read_bytes(), original["image"].read_bytes()
    def fail(*args, **kwargs):
        raise RuntimeError("commit failure")
    monkeypatch.setattr(ResourceStore, "commit_location", fail)
    with pytest.raises(RuntimeError, match="commit failure"):
        publish_resource(project, registry, instance, "silhouettes", {**content, "confidence": 0.75}, image, approved=True, expected_revision=1)
    status = publication_status(project, registry, instance_id=instance)
    pending = next(row for row in status if row["state"] == "files_published")
    recover_publication(project, registry, pending["operation_id"], approved=True, action="rollback")
    restored = resolve_silhouette(project, instance, registry=registry)
    assert before == (restored["metadata"].read_bytes(), restored["image"].read_bytes())


def test_wrong_png_and_missing_pair_rejected(writable):
    project, registry, instance, content, image = writable
    image.write_bytes(b"not a png")
    with pytest.raises(OSError):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    assert publication_status(project, registry) == []
    image.unlink()
    with pytest.raises(FileNotFoundError):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)


def test_foreign_destination_is_not_overwritten(writable):
    project, registry, instance, content, image = writable
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    target = locations.silhouette_destination(project, record, "movie", instance, "objects", "field")["image"]
    target.parent.mkdir(parents=True)
    target.write_bytes(b"foreign")
    with pytest.raises(ValueError, match="destination"):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    assert target.read_bytes() == b"foreign"






def test_annotation_commitment_detects_changed_or_uncommitted_artifacts(writable):
    project, registry, instance, content, image = writable
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    store = ResourceStore(project, registry, approved=True)
    locations.annotation_commitment(project, record['filename'], 'movie', registry)
    path = locations.resolve_annotation(project, "film.mp4", "movie", registry=registry)
    before = path.read_bytes()
    path.write_bytes(before + b" ")
    with pytest.raises(ValueError, match="checksum"):
        locations.resolve_annotation(project, "film.mp4", "movie", registry=registry)
    assert locations.annotation_artifacts(project, record, "movie", registry=registry)["changed"] == [".annotations.json"]
    log = locations.annotation_path(project, "film.mp4", "movie", ".log")
    log.write_text("uncommitted log")
    with pytest.raises(ValueError, match="not been committed"):
        locations.resolve_annotation(project, "film.mp4", "movie", ".log", registry=registry)


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_complete_annotation_collection_preserves_every_suffix(tmp_path, media_type):
    media_id = "tmdb_7" if media_type == "movie" else "game_fixture_123"
    filename = "Example {tmdb-0007}.mp4" if media_type == "movie" else "descriptive gameplay.mp4"
    record = {"media_id": media_id, "filename": filename}
    metadata = tmp_path / "data/metadata" / (media_type + ".json")
    metadata.parent.mkdir(parents=True)
    metadata.write_text(json.dumps({"media": [record]}))
    collection = locations.annotation_artifacts(tmp_path, record, media_type, layout="media-first-v1")
    assert collection["missing_required"] == [".annotations.json"]
    payloads = {}
    for suffix, path in collection["expected"].items():
        path.parent.mkdir(parents=True, exist_ok=True)
        payloads[suffix] = ("unchanged-" + suffix).encode()
        path.write_bytes(payloads[suffix])
    result = locations.annotation_artifacts(tmp_path, record, media_type, layout="media-first-v1", required=(".annotations.json", ".frames.npy"))
    assert not result["missing_required"] and len(result["existing"]) == 8
    assert {suffix: path.read_bytes() for suffix, path in result["existing"].items()} == payloads
    assert all(path.parent.name == ("Example {tmdb-0007}" if media_type == "movie" else media_id) for path in result["existing"].values())




def test_dirty_cannot_be_cleared_by_incidental_republication(writable):
    project, registry, instance, content, image = writable
    content["source_validation"] = locations.source_validation(instance, content["shot_id"], registered_frame=12, current_frame=13)
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    content.pop("source_validation")
    with pytest.raises(ValueError, match="clear"):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True, expected_revision=1)


def _engraving_draft(writable, provider="openai", mode="frame"):
    project, registry, instance, silhouette, image = writable
    publish_resource(project, registry, instance, "silhouettes", silhouette, image, approved=True)
    source = resolve_silhouette(project, instance, registry=registry)
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    generation = {"service": provider, "model": "fixture-model", "prompt": "fixture prompt", "parameters": {},
                  "software": {"crossing": "fixture-v1", "backend": "fixture-v1"}}
    if provider == "openai":
        generation.update(seed_policy="provider-managed", version_policy="provider-managed")
    else:
        generation.update(seed=42, model_version="v1")
    run = locations.generation_run_destination(project, record, "movie", instance, "objects", "field", provider, 1) / "run.json"
    source_info = {"image_sha256": digest(source["image"]), "mask_association": "silhouette-alpha",
                   "evidence": [{"media_id": "tmdb_1", "frame": 12, "image_sha256": digest(image)}]}
    publish_generation_run(project, registry, instance, "objects", "field", provider, 1,
                           {"source_instance_id": instance, "mode": mode, "generation": generation, "source": source_info},
                           {"input.png": image}, approved=True)
    content = {**silhouette, "resource_kind": "engravings", "source_instance_id": instance, "mode": mode, "status": "generated",
               "source": source_info,
               "generation": generation, "published_run": {"provider": provider, "number": 1, "sha256": digest(run)}}
    return content


def test_openai_explicit_provider_managed_applicability(writable):
    project, registry, instance, content, image = writable
    content = _engraving_draft(writable)
    assert "seed" not in content["generation"]
    publish_resource(project, registry, instance, "engravings", content, image, mode="frame", approved=True)
    assert resolve_engraving(project, instance, registry=registry)["record"]["generation"]["seed_policy"] == "provider-managed"


@pytest.mark.parametrize("fault", ["mode", "source", "seed_policy", "prompt", "parameters", "software", "run", "evidence", "obsolete_path"])
def test_reproducibility_or_source_mismatch_cannot_publish(writable, fault):
    project, registry, instance, content, image = writable
    content = _engraving_draft(writable)
    if fault == "mode":
        content["mode"] = "isolated"
    elif fault == "source":
        content["source"]["image_sha256"] = "0" * 64
    elif fault in ("seed_policy", "prompt", "parameters", "software"):
        content["generation"].pop(fault)
    elif fault == "run":
        content["published_run"]["sha256"] = "0" * 64
    elif fault == "evidence":
        content["source"]["evidence"] = []
    else:
        content["source"]["silhouette_json"] = "/obsolete/source.json"
    with pytest.raises(ValueError, match="rejected"):
        publish_resource(project, registry, instance, "engravings", content, image, mode="frame", approved=True)
    with pytest.raises(FileNotFoundError):
        resolve_engraving(project, instance, registry=registry)


def test_publication_does_not_resurrect_inactive_source(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    publish_resource(project, registry, instance, "silhouettes",
                     {**current["record"], "assignment": {"state": "inactive"}}, current["image"],
                     approved=True, expected_revision=1, _assignment_only=True)
    before = publication_status(project, registry)
    with pytest.raises(ValueError, match="active"):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True, expected_revision=2)
    assert publication_status(project, registry) == before


def test_reclassification_keeps_identity_and_authoritative_location(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    original = resolve_silhouette(project, instance, registry=registry)
    annotation = locations.annotation_path(project, "film.mp4", "movie")
    entries = json.loads(annotation.read_text())
    entries[0]["shot"]["annotation"]["places"] = ["field"]
    annotation.write_text(json.dumps(entries))
    publish_resource(project, registry, instance, "silhouettes", {**content, "field": "places"}, image, approved=True, expected_revision=1)
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["instance_id"] == instance and current["revision"] == 2
    assert current["metadata"] != original["metadata"] and original["metadata"].exists()
    assert current["record"]["field"] == "places"


def test_coherent_read_snapshot_survives_later_replacement(writable):
    from PIL import Image
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    snapshot = resolve_silhouette(project, instance, registry=registry)
    original = snapshot["image_bytes"]
    Image.new("RGBA", (2, 2), (80, 70, 60, 255)).save(image)
    publish_resource(project, registry, instance, "silhouettes", {**content, "confidence": 0.8}, image, approved=True, expected_revision=1)
    assert snapshot["image_bytes"] == original
    assert resolve_silhouette(project, instance, registry=registry)["image_bytes"] != original


@pytest.mark.parametrize("invalid", ["mode", "revision"])
def test_invalid_publication_controls_fail_before_install(writable, invalid):
    project, registry, instance, content, image = writable
    controls = {"mode": "frame"} if invalid == "mode" else {"expected_revision": False}
    with pytest.raises(ValueError):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True, **controls)
    assert publication_status(project, registry) == []


def test_corrupt_prepared_pair_is_not_recovered_as_publication(writable):
    project, registry, instance, content, image = writable
    def interrupt(stage):
        if stage == "prepared":
            raise RuntimeError("interrupted")
    with pytest.raises(RuntimeError):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True, interrupt=interrupt)
    row = publication_status(project, registry)[0]
    stage = project / row["details"]["stage"]
    (stage / "new.png").write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="checksum"):
        recover_publication(project, registry, row["operation_id"], approved=True)
    assert recover_publication(project, registry, row["operation_id"], approved=True, action="rollback")["state"] == "rolled_back"
    with pytest.raises(ValueError, match="location missing"):
        resolve_silhouette(project, instance, registry=registry)


@pytest.mark.parametrize("stage", ["run-prepared", "run-installed"])
def test_run_publication_interruption_and_identical_retry(writable, stage):
    project, registry, instance, content, image = writable
    draft = _engraving_draft(writable)
    payload = {key: draft[key] for key in ("source_instance_id", "mode", "generation", "source")}
    def interrupt(current):
        if current == stage:
            raise RuntimeError("interrupted run")
    with pytest.raises(RuntimeError):
        publish_generation_run(project, registry, instance, "objects", "field", "openai", 2, payload,
                               {"input.png": image}, approved=True, interrupt=interrupt)
    binding = locations.registered_instance(project, registry, instance)
    assert next(run for run in binding["runs"] if run["number"] == 2)["state"] == "prepared"
    result = publish_generation_run(project, registry, instance, "objects", "field", "openai", 2, payload, {"input.png": image}, approved=True)
    assert result["published"]
    assert not publish_generation_run(project, registry, instance, "objects", "field", "openai", 2, payload, {"input.png": image}, approved=True)["published"]
    payload["generation"] = {**payload["generation"], "prompt": "different run"}
    with pytest.raises(ValueError, match="reserved"):
        publish_generation_run(project, registry, instance, "objects", "field", "openai", 2, payload, {"input.png": image}, approved=True)


def test_generation_run_cannot_contain_publication_sidecar(writable):
    project, registry, instance, content, image = writable
    draft = _engraving_draft(writable)
    payload = {key: draft[key] for key in ("source_instance_id", "mode", "generation", "source")}
    with pytest.raises(ValueError, match="cannot become"):
        publish_generation_run(project, registry, instance, "objects", "field", "openai", 2, payload, {"engraving-frame.json": image}, approved=True)


def test_concurrent_next_run_reservation_never_recycles(writable):
    from concurrent.futures import ThreadPoolExecutor
    project, registry, instance, content, image = writable
    store = ResourceStore(project, registry, approved=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(store.reserve_generation_run, instance, "objects", "field", "local", "frame") for _ in range(4)]
        reservations = [job.result(timeout=10) for job in jobs]
    assert sorted(item["number"] for item in reservations) == [1, 2, 3, 4]
    store.finish_generation_attempt(reservations[0], "failed")
    store.finish_generation_attempt(reservations[1], "abandoned")
    assert store.reserve_generation_run(instance, "objects", "field", "local", "isolated")["number"] == 5


@pytest.mark.parametrize("change", [{"field": ""}, {"label": ""}, {"field": "animals"}, {"frame": 21}])
def test_legacy_publication_rejects_invalid_new_active_pair(writable, change):
    from services.resource_publication import publish_silhouette
    project, registry, instance, content, image = writable
    path = project / "data/silhouettes/catalog/movie/film/field/object_0002.json"
    with pytest.raises(ValueError):
        publish_silhouette(project, {**content, **change}, image)
    assert not path.exists() and not path.with_suffix(".png").exists()
    assert publication_status(project, registry) == []


def test_registered_source_lookup_is_exact_and_does_not_allocate(writable):
    from services.resource_resolution import resolve_source_silhouette
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    before = registry.read_bytes()
    old_path = project / "data/silhouettes/catalog/movie/film/field/object_0001.json"
    with pytest.raises(ValueError, match="exact unique registered binding"):
        resolve_source_silhouette(project, old_path, registry=registry)
    source = resolve_source_silhouette(project, instance_id=instance, registry=registry)
    assert source["instance_id"] == instance and source["layout"] == "media-first-v1"
    assert registry.read_bytes() == before


def test_registered_annotation_loader_preserves_committed_arrays_and_json(writable):
    import io
    import hashlib
    import numpy as np
    from data.index import load_annotation_items, load_embeddings, load_manifest
    from services.frame_match import load_best_frame_lookup
    project, registry, instance, content, image = writable
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    array = locations.annotation_path(project, "film.mp4", "movie", ".annotations.npy")
    buffer = io.BytesIO()
    np.save(buffer, np.ones((1, 2), dtype=np.float32))
    manifest = locations.annotation_path(project, "film.mp4", "movie", ".annotations.manifest.json")
    source = locations.annotation_path(project, "film.mp4", "movie")
    text_path = locations.annotation_path(project, "film.mp4", "movie", ".annotations.txt")
    text = b"field\n"
    payload = {"version": 1, "index_type": "annotation-embeddings", "media_type": "movie",
               "json": {"filename": source.name, "path": source.relative_to(project).as_posix(),
                        "hash": "sha256:" + digest(source), "item_count": 1},
               "npy": {"filename": array.name, "path": array.relative_to(project).as_posix(),
                       "hash": "sha256:" + hashlib.sha256(buffer.getvalue()).hexdigest(),
                       "shape": [1, 2], "dtype": "float32"},
               "txt": {"filename": text_path.name, "path": text_path.relative_to(project).as_posix(),
                       "hash": "sha256:" + hashlib.sha256(text).hexdigest(), "line_count": 1}}
    from services.resource_publication import publish_annotation_collection
    commitment = locations.annotation_commitment(project, "film.mp4", "movie", registry)
    publish_annotation_collection(project, registry, "film.mp4", "movie",
                                  {".annotations.npy": buffer.getvalue(), ".annotations.manifest.json": json.dumps(payload).encode(), ".annotations.txt": text},
                                  expected_revision=commitment["revision"], expected_hashes=commitment["artifacts"], approved=True)
    before = array.read_bytes(), manifest.read_bytes(), registry.read_bytes()
    assert load_annotation_items(project, "film.mp4", "movie", registry=registry)[0]["shot"]["annotation"]["objects"] == ["field"]
    assert load_embeddings(project, "film.mp4", "movie", registry=registry).shape == (1, 2)
    assert load_manifest(project, "film.mp4", "movie", registry=registry) == payload
    assert load_best_frame_lookup(project, "film.mp4", registry=registry)[content["shot_id"]]["frame"] == 12
    assert before == (array.read_bytes(), manifest.read_bytes(), registry.read_bytes())


def test_reserved_run_requires_ownership_and_completed_run_is_immutable(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    store = ResourceStore(project, registry, approved=True)
    reservation = store.reserve_generation_run(instance, "objects", "field", "local", "isolated")
    generation = {"service": "fixture", "model": "fixture", "model_version": "1", "prompt": "field", "parameters": {}, "software": {"fixture": "1"}, "seed": 1}
    payload = {"source_instance_id": instance, "mode": "isolated", "generation": generation,
               "source": {"image_sha256": digest(resolve_silhouette(project, instance, registry=registry)["image"])}}
    with pytest.raises(ValueError, match="ownership"):
        publish_generation_run(project, registry, instance, "objects", "field", "local", reservation["number"], payload, {"image.png": image}, approved=True)
    result = publish_generation_run(project, registry, instance, "objects", "field", "local", reservation["number"], payload, {"image.png": image}, approved=True, reservation_token=reservation["token"])
    before = result["run"].read_bytes()
    with pytest.raises(ValueError):
        store.finish_generation_attempt(reservation, "failed")
    assert result["run"].read_bytes() == before


def test_engraving_status_is_pure_even_for_interrupted_metadata(writable):
    from services.engraving_paths import engraving_paths, engraving_status
    project, registry, instance, content, image = writable
    source = project / "data/silhouettes/catalog/movie/film/field/object_0001.json"
    paths = engraving_paths(project, source, content, "frame")
    paths["dir"].mkdir(parents=True)
    paths["metadata"].write_text(json.dumps({"status": "generating", "mode": "frame"}))
    before = paths["metadata"].read_bytes()
    assert engraving_status(project, source, content, "frame") == "generating"
    assert paths["metadata"].read_bytes() == before


def test_annotation_commitment_rejects_missing_declared_field_without_repair(writable):
    project, registry, instance, content, image = writable
    path = locations.annotation_path(project, "film.mp4", "movie")
    entries = json.loads(path.read_text())
    entries[0]["shot"]["annotation"]["classified"] = [{"label": "field"}]
    path.write_text(json.dumps(entries))
    before = path.read_bytes()
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    with pytest.raises(ValueError, match="classification validation failed"):
        ResourceStore(project, registry, approved=True).commit_annotation_layout(record, "movie", "media-first-v1")
    assert locations.annotation_commitment(project, "film.mp4", "movie", registry)["revision"] == 1
    assert path.read_bytes() == before


def test_registered_index_resolves_only_committed_publications_and_reports_drift(writable, monkeypatch):
    from services.illustration_index import rebuild_index, query_page
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    assert rebuild_index(project, "silhouettes", "movie", registry=registry)["count"] == 1
    before = registry.read_bytes()
    connections = []
    connect = sqlite3.connect
    def track_connection(database, *args, **kwargs):
        connections.append((str(database), kwargs))
        return connect(database, *args, **kwargs)
    monkeypatch.setattr(sqlite3, "connect", track_connection)
    page = query_page(project, "silhouettes", "movie")
    assert connections and all(path.endswith("?mode=ro") and kwargs.get("uri") for path, kwargs in connections)
    assert "image_bytes" not in page["records"][0]
    assert page["records"][0]["instance_id"] == instance
    assert page["records"][0]["output_png"] == resolve_silhouette(project, instance, registry=registry)["image"]
    assert registry.read_bytes() == before
    source = resolve_silhouette(project, instance, registry=registry)
    source["image"].unlink()
    stale = query_page(project, "silhouettes", "movie")
    assert stale["status"] == "error" and stale["records"] == []


def test_registered_candidate_summary_uses_current_image_and_stable_identity(writable):
    from services.illustration_index import rebuild_index
    from services.silhouette_discovery import list_active_candidate_references
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    rebuild_index(project, "silhouettes", "movie", registry=registry)
    before = registry.read_bytes()
    page = list_active_candidate_references(project)
    reference = page["entries"][0]
    assert reference["instance_id"] == instance
    assert reference["silhouette_path"].endswith("/silhouette.png")
    assert registry.read_bytes() == before


def test_dirty_assessment_survives_classification_edit_without_reallocation(writable):
    from services.resource_publication import mark_media_resources_dirty
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    original = resolve_silhouette(project, instance, registry=registry)
    before_image = original["image"].read_bytes()
    annotation = locations.annotation_path(project, "film.mp4", "movie")
    annotation.write_text(json.dumps([{"shot": {"shot_id": content["shot_id"], "annotation": {"objects": ["different"]}}}]))
    result = mark_media_resources_dirty(project, "film.mp4", "movie", "annotation_classification_edit", registry=registry, approved=True)
    assert result["updated"] == 1
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["record"]["instance_id"] == instance and current["image"].read_bytes() == before_image
    assert current["record"]["source_validation"]["dirty"] is True
    assert current["record"].get("assignment", {}).get("state", "active") == "active"


def test_shotlist_commit_hook_marks_registered_resources_dirty(writable):
    from data.shotlist import write_shotlist
    project, registry, instance, content, image = writable
    rows = [{"start_frame": 10, "end_frame": 20, "shot_id": content["shot_id"]}]
    write_shotlist(project, 'film.mp4', 'movie', rows, registry=registry, approved=True)
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    rows[0]["end_frame"] = 19
    write_shotlist(project, "film.mp4", "movie", rows, registry=registry, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["record"]["source_validation"]["reasons"] == ["committed_shotlist_edit"]
    assert current["record"]["instance_id"] == instance


def test_dirty_assessment_cannot_change_classification_or_create_resource(writable):
    from services.resource_publication import mark_media_resources_dirty
    project, registry, instance, content, image = writable
    assert mark_media_resources_dirty(project, "film.mp4", "movie", "edit")["activated"] is False
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    assessment = {"dirty": True, "reasons": ["edit"], "instance_id": instance,
                  "registered_shot_id": content["shot_id"], "current_shot_id": content["shot_id"]}
    with pytest.raises(ValueError, match="cannot change"):
        publish_resource(project, registry, instance, "silhouettes", {**content, "label": "different", "source_validation": assessment}, image,
                         expected_revision=1, approved=True, _assessment_only=True)


def test_cli_explicit_index_and_committed_search_use_shared_services(writable, monkeypatch, capsys):
    import cli
    from services.search import SearchCorpus, search_shots
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    canonical = locations.annotation_path(project, "film.mp4", "movie", layout="media-first-v1")
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args, **kwargs: pytest.fail("CLI read changed preferences"))
    before = registry.read_bytes(), canonical.read_bytes()
    parser = cli.build_parser()
    args = parser.parse_args(["index", "illustration", "--resource-registry", str(registry)])
    args.func(args)
    assert "Silhouettes: 1 indexed" in capsys.readouterr().out
    args = parser.parse_args(["search", "field", "--field", "objects", "--all", "--resource-registry", str(registry)])
    args.func(args)
    assert json.loads(capsys.readouterr().out)["results"][0]["shot_id"] == content["shot_id"]
    assert before == (registry.read_bytes(), canonical.read_bytes())
    with pytest.raises(ValueError, match="registry context"):
        search_shots("field", None, "objects", None, None, True, project_path=str(project), corpus=SearchCorpus(str(project)), registry=registry)
    canonical.write_text("[]")
    with pytest.raises(ValueError):
        search_shots("field", None, "objects", None, None, True, project_path=str(project), registry=registry)


@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_mcp_registered_candidates_use_service_and_report_stale_commitment(request, monkeypatch, media_type):
    import asyncio
    from mcp_server import mcp_server as server
    from services.illustration_index import rebuild_index
    project, registry, instance, content, path = request.getfixturevalue(
        "writable" if media_type == "movie" else "registered_gameplay"
    )
    if media_type == "movie":
        publish_resource(project, registry, instance, "silhouettes", content, path, approved=True)
    rebuild_index(project, "silhouettes", media_type, registry=registry)
    monkeypatch.setenv("CROSSING_PROJECT", str(project))
    word = content["label"]
    before = registry.read_bytes()
    response = json.loads(server.list_silhouette_candidates(word, media_type=media_type))
    assert response["entries"][0]["instance_id"] == instance
    assert json.loads(server.summarize_silhouette_catalog(word, media_type=media_type))["active_candidate_count"] == 1
    assert json.loads(server.rank_silhouette_candidates(word, media_type=media_type))["candidates"][0]["instance_id"] == instance
    stats = json.loads(server.get_archive_stats(media_type))
    assert stats["silhouette_entries"] == stats["silhouette_physical_index_records"] == 1
    assert stats["annotated_shots"] == 1
    assert registry.read_bytes() == before
    from PIL import Image
    from data.shotlist import write_shotlist

    write_shotlist(project, content["filename"], media_type, [{
        "shot_id": content["shot_id"], "start_frame": 10, "end_frame": 20,
        "start_time": "00:00:00", "end_time": "00:00:01",
    }], registry=registry, approved=True)
    video = project / "media/videos" / media_type / content["filename"]
    video.parent.mkdir(parents=True)
    video.touch()
    other_media = "gameplay" if media_type == "movie" else "movie"
    wrong_video = project / "media/videos" / other_media / content["filename"]
    wrong_video.parent.mkdir(parents=True, exist_ok=True)
    wrong_video.touch()
    monkeypatch.setattr("services.frame_match._get_video_fps", lambda *_: 24)
    def extract_frame(path, *_args, **_kwargs):
        assert path == video
        return Image.new("RGB", (8, 6))

    monkeypatch.setattr("generators.mosaic.extract_frame_pil", extract_frame)
    packet = server.get_silhouette_reference_packet(
        content["media_id"], content["shot_id"], content["frame"], word, content["field"],
        candidate_id=response["entries"][0]["candidate_id"], media_type=media_type,
    )
    assert len(packet) >= 3, packet
    assert [item.to_image_content().mimeType for item in packet[1:3]] == ["image/png", "image/jpeg"]
    from services.illustration_index import invalidate_index

    invalidate_index(project, "silhouettes", media_type)
    stale = json.loads(server.list_silhouette_candidates(word, media_type=media_type))["error"]
    assert stale["details"]["index_status"] == "stale"
    assert stale["details"]["physical_record_count"] == 1
    rebuild_index(project, "silhouettes", media_type, registry=registry)
    before = registry.read_bytes()
    names = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert "list_silhouette_candidates" in names
    assert not names.intersection({"adopt_registry", "repair_resource", "publish_resource"})
    resolve_silhouette(project, instance, registry=registry)["image"].unlink()
    response = json.loads(server.list_silhouette_candidates(word, media_type=media_type))
    assert not response.get("entries") and "STALE_RESOURCE" in json.dumps(response)
    assert registry.read_bytes() == before


def test_registered_both_modes_navigation_and_dirty_propagation(writable):
    from services.illustration_index import rebuild_all, query_page
    from services.resource_publication import mark_media_resources_dirty
    from visualizers.components.illustration_source import EngravingSource
    project, registry, instance, silhouette, image = writable
    frame = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", frame, image, mode="frame", approved=True)
    generation = {**frame["generation"], "service": "local", "seed": 42, "model_version": "v1"}
    isolated = {**frame, "mode": "isolated", "generation": generation}
    run = publish_generation_run(project, registry, instance, "objects", "field", "local", 1,
                                 {"source_instance_id": instance, "mode": "isolated", "generation": generation, "source": frame["source"]},
                                 {"input.png": image}, approved=True)
    isolated["published_run"] = {"provider": "local", "number": 1, "sha256": digest(run["run"])}
    publish_resource(project, registry, instance, "engravings", isolated, image, mode="isolated", approved=True)
    assert rebuild_all(project, "movie", registry=registry)["engravings"]["count"] == 2
    origin = query_page(project, "silhouettes", "movie")["records"][0]
    source = EngravingSource(str(project))
    destination = source.resolve_destination({"origin": origin}, 50)
    assert {choice["mode"] for choice in destination["choices"]} == {"frame", "isolated"}
    before = {mode: resolve_engraving(project, instance, registry=registry, mode=mode)["image"].read_bytes() for mode in ("frame", "isolated")}
    assert mark_media_resources_dirty(project, "film.mp4", "movie", "source_frame_edit", registry=registry, approved=True)["updated"] == 3
    for mode in before:
        current = resolve_engraving(project, instance, registry=registry, mode=mode)
        assert current["record"]["source_validation"]["reasons"] == ["source_frame_edit"]
        assert current["record"]["instance_id"] == instance and current["image"].read_bytes() == before[mode]


@pytest.mark.parametrize("stage", ["prepared", "image-installed", "metadata-installed", "before-commit", "committed"])
def test_dirty_assessment_recovery_preserves_invalidated_source_and_image(writable, stage):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    original = current["image"].read_bytes()
    annotation = locations.annotation_path(project, "film.mp4", "movie")
    annotation.write_text("[]")
    metadata = {**current["record"], "source_validation": {"dirty": True, "reasons": ["annotation_classification_edit"],
                "instance_id": instance, "registered_shot_id": content["shot_id"], "current_shot_id": content["shot_id"]}}
    def interrupt(current_stage):
        if current_stage == stage:
            raise RuntimeError("interrupted")
    with pytest.raises(RuntimeError, match="interrupted"):
        publish_resource(project, registry, instance, "silhouettes", metadata, current["image"], expected_revision=1,
                         approved=True, _assessment_only=True, interrupt=interrupt)
    operation = pending_id(registry)
    assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    recovered = resolve_silhouette(project, instance, registry=registry)
    assert recovered["record"]["source_validation"]["reasons"] == ["annotation_classification_edit"]
    assert recovered["record"]["instance_id"] == instance and recovered["image"].read_bytes() == original
    assert annotation.read_text() == "[]"


def test_registered_consumers_cache_revision_and_paired_arrays(writable):
    import numpy as np
    from services import corpus_stats, vocabulary_index, sync_frame_match, scene_detection
    from generators.cloud import extract_annotation_words
    project, registry, instance, content, image = writable
    record = locations.find_media(project, "movie", media_id="tmdb_1")
    canonical = locations.annotation_path(project, "film.mp4", "movie", layout="media-first-v1")
    from services.frame_embeddings import commit_frame_artifacts
    commitment = locations.annotation_commitment(project, "film.mp4", "movie", registry)
    commit_frame_artifacts(project, "film.mp4", "movie", np.zeros((1, 2), dtype="float32"), np.array([False]),
                           registry=registry, approved=True, expected_revision=commitment["revision"],
                           expected_hashes=commitment["artifacts"])
    assert corpus_stats._aggregate_annotated_shots(project, registry=registry)["total"] == 1
    assert corpus_stats._count_frame_embeddings(project, registry=registry) == {"movie": 1}
    first = corpus_stats._annotations_fingerprint(project, registry=registry)
    source_hash = vocabulary_index._compute_source_hash(project, "movie", registry=registry)
    catalog = sync_frame_match.load_frame_catalog(project, "movie", all_items=True, registry=registry)
    assert catalog.valid_mask.tolist() == [False] and catalog.vectors.shape == (1, 2)
    assert extract_annotation_words(project, field="objects", registry=registry)["field"] == 1
    assert scene_detection._load_annotations(project, "film.mp4", "movie", registry=registry)[0]["shot"]["shot_id"] == content["shot_id"]
    from services.resource_publication import publish_annotation_collection
    commitment = locations.annotation_commitment(project, "film.mp4", "movie", registry)
    publish_annotation_collection(project, registry, "film.mp4", "movie", {".log": b"controlled cache revision"},
                                  expected_revision=commitment["revision"], expected_hashes=commitment["artifacts"], approved=True)
    assert corpus_stats._annotations_fingerprint(project, registry=registry) == first
    assert vocabulary_index._compute_source_hash(project, "movie", registry=registry) == source_hash
    assert sync_frame_match.load_frame_catalog(project, "movie", all_items=True, registry=registry) is not catalog
    canonical.write_text("[]")
    assert vocabulary_index._compute_source_hash(project, "movie", registry=registry) == source_hash
    for call in (lambda: sync_frame_match.load_frame_catalog(project, "movie", all_items=True, registry=registry),
                 lambda: extract_annotation_words(project, registry=registry)):
        with pytest.raises(ValueError):
            call()


@pytest.mark.parametrize("stage", ["dependent-completed", "image-installed"])
def test_multi_resource_dirty_resume_tracks_children_and_is_idempotent(writable, stage):
    from services.resource_publication import mark_media_resources_dirty, resume_dirty_propagation
    project, registry, instance, content, image = writable
    engraving = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", engraving, image, mode="frame", approved=True)
    original = image.read_bytes()
    def interrupt(current_stage):
        if current_stage == stage:
            raise RuntimeError("interrupted propagation")
    with pytest.raises(RuntimeError):
        mark_media_resources_dirty(project, "film.mp4", "movie", "committed_edit", registry=registry, approved=True,
                                   edit_id="fixture-edit", interrupt=interrupt)
    with sqlite3.connect(registry) as database:
        parent = database.execute("SELECT state,details FROM publication_operations WHERE operation_id='fixture-edit'").fetchone()
        assert parent[0] == "prepared"
        if stage == "dependent-completed":
            assert len(json.loads(parent[1])["completed"]) == 1
    assert resume_dirty_propagation(project, registry, "fixture-edit", approved=True)["updated"] == 2
    revisions = [resolve_silhouette(project, instance, registry=registry)["revision"], resolve_engraving(project, instance, registry=registry)["revision"]]
    assert resume_dirty_propagation(project, registry, "fixture-edit", approved=True)["state"] == "finished"
    assert revisions == [resolve_silhouette(project, instance, registry=registry)["revision"], resolve_engraving(project, instance, registry=registry)["revision"]]
    assert resolve_silhouette(project, instance, registry=registry)["image"].read_bytes() == original


def test_registered_lifecycle_plans_exact_pair_and_protects_runs(writable):
    from services.engraving_lifecycle import scan_engravings, plan_removal, apply_removal
    from services.silhouette_catalog import clear_catalog
    from data.annotate import remove_file_annotations
    project, registry, instance, content, image = writable
    engraving = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", engraving, image, mode="frame", approved=True)
    entries = scan_engravings(project, registry=registry)
    assert len(entries) == 1 and entries[0]["instance_id"] == instance
    plan = plan_removal(project, entries)
    current = resolve_engraving(project, instance, registry=registry)
    book = project / "outputs/books/fragile"
    book.mkdir(parents=True)
    (book / "layers.json").write_text(json.dumps([{"id": "image_1", "output_png": str(current["image"])}]))
    referenced = plan_removal(project, entries)
    assert referenced["book_dependencies"] and not referenced["safe"]
    assert plan["metadata_files"] == [current["metadata"]] and plan["canonical_assets"] == [current["image"]]
    assert not plan["provenance_files"] and not plan_removal(project, entries, include_provenance=True)["safe"]
    before = registry.read_bytes(), current["image"].read_bytes()
    from services.engraving_local_publish import set_review_state, PublicationError
    original_record = current["metadata"].read_bytes()
    with pytest.raises(PublicationError, match="lifecycle commits"):
        set_review_state(current["metadata"], "accepted", project_path=project, registry=registry)
    assert current["metadata"].read_bytes() == original_record
    with pytest.raises(ValueError, match="approval"):
        apply_removal(project, plan, force=True)
    assert clear_catalog(project, "movie", dry_run=True, registry=registry)["resources"][0]["instance_id"] == instance
    with pytest.raises(ValueError, match="retirement"):
        clear_catalog(project, "movie", registry=registry)
    assert remove_file_annotations(project, "film.mp4", registry=registry, dry_run=True)
    with pytest.raises(ValueError, match="deletion"):
        remove_file_annotations(project, "film.mp4", registry=registry)
    assert before == (registry.read_bytes(), current["image"].read_bytes())


def test_registered_catalog_discovery_filters_and_audit(writable):
    from services.silhouette_catalog import scan_catalog, audit_catalog, clear_catalog

    project, registry, instance, content, image = writable
    assert scan_catalog(project) == []
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    records = scan_catalog(project, label=content["label"], filename_stem="film")
    assert len(records) == 1 and records[0]["instance_id"] == instance
    assert scan_catalog(project, label="unmatched") == []
    assert scan_catalog(project, filename_stem="another-film") == []
    report = audit_catalog(project)
    assert report["total_objects"] == 1 and report["labels"] == {content["label"]: 1}
    plan = clear_catalog(project, dry_run=True)
    assert plan["deleted_files"] == 2 and plan["deleted_dirs"] == 0
    assert all(resource["metadata"].is_file() and resource["image"].is_file() for resource in plan["resources"])


@pytest.fixture
def registered_gameplay(tmp_path):
    from PIL import Image
    from tool.project_access import enroll, canonical_registry
    from services.resource_publication import publish_annotation_collection
    enroll(tmp_path, approved=True)
    registry = canonical_registry(tmp_path)
    media = {"media_id": "game_rdr2_ce5e0bba", "filename": "recording.mp4"}
    record = {**media, "media_type": "gameplay", "filename_stem": "recording",
              "shot_id": media["media_id"] + "@f000010-f000020", "frame": 12, "field": "objects", "label": "wagon"}
    metadata = tmp_path / "data/metadata/gameplay.json"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(json.dumps({"media": [media]}))
    annotation = locations.annotation_destination(tmp_path, media, "gameplay")
    annotation.parent.mkdir(parents=True)
    annotation.write_text(json.dumps([{"shot": {"shot_id": record["shot_id"],
        "annotation": {"objects": ["wagon"]}, "best_frame": {"frame": 12}}}]))
    ResourceStore(tmp_path, registry, approved=True).commit_annotation_layout(media, "gameplay", "media-first-v1")
    instance = ResourceStore(tmp_path, registry, approved=True).register_extractions(
        [{**record, "registration_key": "2" * 64}])[0][1]
    image = tmp_path / "input.png"
    Image.new("RGBA", (2, 2), (20, 30, 40, 255)).save(image)
    content = {**record, "publication_contract": "media-first-v1", "resource_kind": "silhouettes", "instance_id": instance,
               "bbox": [0, 0, 2, 2], "frame_size": [2, 2], "mask_area": 4, "sam_model": "fixture-sam",
               "frame_match_model": "fixture-clip", "source_frame": "frame:12"}
    publish_resource(tmp_path, registry, instance, "silhouettes", content, image, approved=True)
    return tmp_path, registry, instance, content, locations.annotation_destination(tmp_path, media, "gameplay")


_resource_qt_application = None


@pytest.fixture
def resource_app():
    from PyQt5.QtWidgets import QApplication
    global _resource_qt_application
    _resource_qt_application = QApplication.instance() or QApplication([])
    return _resource_qt_application


def test_registered_gameplay_mcp_and_segmentation_consume_current_annotations(registered_gameplay, monkeypatch, resource_app):
    from mcp_server import mcp_server as server
    from visualizers.segmentation_visualizer import SAMExplorer
    from data.shotlist import write_shotlist
    from tool import prefs
    project, registry, instance, content, annotation = registered_gameplay
    monkeypatch.setattr(server, "_ctx", lambda: (str(project), "gameplay"))
    response = json.loads(server.search_shots("wagon", media_type="gameplay", resource_registry=str(registry)))
    assert response["results"][0]["shot_id"] == content["shot_id"]
    assert resolve_silhouette(project, instance, registry=registry)["record"]["media_type"] == "gameplay"
    store = {"path": str(project)}
    monkeypatch.setattr(prefs, "get", lambda key, default=None, **kwargs: store.get(key, default))
    monkeypatch.setattr(prefs, "set", lambda key, value, *args, **kwargs: store.__setitem__(key, value))
    write_shotlist(project, 'recording.mp4', 'gameplay', [{'shot_id': content['shot_id'], 'start_frame': 10, 'end_frame': 20, 'Scene': '1'}], approved=True, registry=registry)
    window = SAMExplorer(str(project), "gameplay", registry=registry)
    try:
        window._films = [locations.find_media(project, "gameplay", filename="recording.mp4")]
        window._film_idx = 0
        window._filename = "recording.mp4"
        window._load_shots()
        assert window._shots[0]["best_frame"]["frame"] == 12
        annotation.unlink()
        window._load_shots()
        assert "committed annotations" in window._status_lbl.text()
    finally:
        window.close()
        window.deleteLater()
        from PyQt5.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        resource_app.processEvents()


def test_real_book_insertion_resolves_registered_bytes_at_copy_boundary(writable, monkeypatch, resource_app):
    import fitz
    from visualizers.book_visualizer import BookVisualizerWindow
    from services.illustration_index import rebuild_index, query_page
    from data.book import book_dir
    from tool import prefs
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    rebuild_index(project, "silhouettes", "movie", registry=registry)
    record = query_page(project, "silhouettes", "movie")["records"][0]
    store = {"path": str(project)}
    monkeypatch.setattr(prefs, "get", lambda key, default=None, **kwargs: store.get(key, default))
    monkeypatch.setattr(prefs, "set", lambda key, value, *args, **kwargs: store.__setitem__(key, value))
    window = BookVisualizerWindow(str(project))
    window._doc = fitz.open()
    window._doc.new_page()
    window._slug = "registered-book"
    monkeypatch.setattr(window, "_on_layer_committed", lambda layer: None)
    monkeypatch.setattr(window._overlay, "_visible_page_rects", lambda: {})
    try:
        window._insert_silhouette_at(str(project / "stale-selection.png"), record, 0, 0.5, 0.5)
        layer = window._overlay.current_layers()[-1]
        copied = book_dir(project, window._slug) / layer["source"]
        assert not copied.is_relative_to(project / "data") and copied.read_bytes() == image.read_bytes()
        assert not __import__("pathlib").Path(layer["source"]).is_absolute()
        resolve_silhouette(project, instance, registry=registry)["image"].unlink()
        count = len(window._overlay.current_layers())
        with pytest.raises((OSError, ValueError)):
            window._insert_silhouette_at(str(image), record, 0, 0.5, 0.5)
        assert len(window._overlay.current_layers()) == count and copied.exists()
    finally:
        window.close()
        window.deleteLater()
        from PyQt5.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        resource_app.processEvents()


def test_registered_metadata_association_write_is_explicitly_deferred(writable):
    from data.metadata import save_json_metadata
    project, registry, instance, content, image = writable
    path = project / "data/metadata/movie.json"
    before = path.read_bytes(), registry.read_bytes()
    with pytest.raises(ValueError, match="association edits"):
        save_json_metadata(project, "movie", [{"media_id": "tmdb_1", "filename": "renamed.mp4"}], registry=registry, approved=True)
    assert before == (path.read_bytes(), registry.read_bytes())


def test_shotlist_retry_resumes_pending_postcommit_propagation(writable, monkeypatch):
    from data.shotlist import write_shotlist, read_shotlist
    from services import resource_publication
    project, registry, instance, content, image = writable
    rows = [{"shot_id": content["shot_id"], "start_frame": 10, "end_frame": 20}]
    write_shotlist(project, 'film.mp4', 'movie', rows, registry=registry, approved=True)
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    resume = resource_publication.resume_dirty_propagation
    monkeypatch.setattr(resource_publication, "resume_dirty_propagation", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("after CSV commit")))
    rows[0]["end_frame"] = 19
    with pytest.raises(RuntimeError, match="CSV commit"):
        write_shotlist(project, "film.mp4", "movie", rows, registry=registry, approved=True)
    assert read_shotlist(project, "film.mp4", "movie")[0]["end_frame"] == "19"
    monkeypatch.setattr(resource_publication, "resume_dirty_propagation", resume)
    with sqlite3.connect(registry) as database:
        operation = database.execute("SELECT operation_id FROM publication_operations WHERE kind='dirty-propagation' AND state!='finished'").fetchone()[0]
    assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    write_shotlist(project, "film.mp4", "movie", rows, registry=registry, approved=True)
    assert resolve_silhouette(project, instance, registry=registry)["record"]["source_validation"]["dirty"] is True
    with sqlite3.connect(registry) as database:
        assert database.execute("SELECT count(*) FROM publication_operations WHERE kind='dirty-propagation' AND state!='finished'").fetchone()[0] == 0


def test_actual_shot_save_handler_uses_opt_in_dirty_hook(writable):
    from types import SimpleNamespace
    from visualizers.shot_visualizer import ShotlistVisualizer
    from data.shotlist import write_shotlist
    project, registry, instance, content, image = writable
    rows = [{"shot_id": content["shot_id"], "start_frame": 10, "end_frame": 20}]
    write_shotlist(project, 'film.mp4', 'movie', rows, registry=registry, approved=True)
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    rows[0]["end_frame"] = 18
    handler = SimpleNamespace(project_path=project, filename="film.mp4", media_type="movie", shots=rows,
                              _resource_registry=registry, _resource_edit_approved=True, modified=True,
                              save_button=SimpleNamespace(setEnabled=lambda enabled: None))
    ShotlistVisualizer.save_changes(handler)
    assert handler.modified is False
    assert resolve_silhouette(project, instance, registry=registry)["record"]["source_validation"]["reasons"] == ["committed_shotlist_edit"]


def test_registered_live_preprocessing_ignores_stale_selected_png(writable):
    from services.engraving_preprocess import preprocess_engraving_source
    from services.illustration_index import rebuild_index, query_page
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    rebuild_index(project, "silhouettes", "movie", registry=registry)
    record = query_page(project, "silhouettes", "movie")["records"][0]
    arguments = dict(source_png=project / "stale.png", engraving_id="fixture", parent_layer_id="layer", source_silhouette_id=instance,
                     page_idx=0, x=0.5, y=0.5, width=0.1, height=0.1, rotation=0, flip_h=False, flip_v=False,
                     page_pt_w=72, page_pt_h=72, cache_dir=project / "outputs/agent/preprocess", project_path=project, resource_record=record)
    result = preprocess_engraving_source(**arguments)
    assert __import__("pathlib").Path(result["preprocessing_path"]).is_file()
    resolve_silhouette(project, instance, registry=registry)["image"].unlink()
    with pytest.raises((OSError, ValueError)):
        preprocess_engraving_source(**arguments)


def test_actual_cli_registered_vocabulary_build_preserves_freshness_after_log_update(registered_gameplay, monkeypatch):
    import cli
    from services.vocabulary_index import load_vocabulary_index
    from services.derived_vocabulary import load_derived_vocabulary
    project, registry, instance, content, annotation = registered_gameplay
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args, **kwargs: None)
    monkeypatch.setattr("data.index.load_vocabulary_fields", lambda project: ["objects"])
    monkeypatch.setattr("data.index.load_atomic_fields", lambda project: ["objects"])
    arguments = cli.build_parser().parse_args(["index", "vocabulary", "--media", "gameplay", "--resource-registry", str(registry), "--force"])
    arguments.func(arguments)
    assert load_vocabulary_index(project, "gameplay", registry=registry)["meta"]["files_processed"] == 1
    assert load_derived_vocabulary(project, "gameplay", registry=registry)["meta"]["files_processed"] == 1
    from services.resource_publication import publish_annotation_collection
    filename = locations.find_media(project, "gameplay", media_id=content["media_id"])["filename"]
    commitment = locations.annotation_commitment(project, filename, "gameplay", registry)
    publish_annotation_collection(project, registry, filename, "gameplay", {".log": b"controlled cache revision"},
                                  expected_revision=1, expected_hashes=commitment["artifacts"], approved=True)
    for loader in (load_vocabulary_index, load_derived_vocabulary):
        assert loader(project, "gameplay", registry=registry)["meta"]["files_processed"] == 1


def test_registered_history_is_indexed_but_not_an_active_source(writable):
    from services.resource_resolution import indexed_publications
    from services.illustration_index import rebuild_index, query_page
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    metadata = {**current["record"], "assignment": {"state": "inactive"}}
    from data.annotate import atomic_write_text
    atomic_write_text(current["metadata"], json.dumps(metadata))
    store = ResourceStore(project, registry, approved=True)
    binding = locations.registered_instance(project, registry, instance)
    from data.resource_storage import relative_path
    details = {"metadata": metadata, "record_path": relative_path(project, current["metadata"]), "image_path": relative_path(project, current["image"]),
               "record_sha256": digest(current["metadata"]), "image_sha256": digest(current["image"]), "expected_revision": 1}
    with store.transaction() as database:
        database.execute("INSERT INTO publication_operations VALUES(?,?,?,?,?,?)", ("history-fixture", instance, "silhouettes", "", "files_published", json.dumps(details)))
        store.commit_location(database, binding, "silhouettes", "", current, metadata, 1, operation_id="history-fixture")
        database.execute("UPDATE publication_operations SET state='finished' WHERE operation_id='history-fixture'")
    assert len(indexed_publications(project, "silhouettes", "movie", registry=registry)) == 1
    rebuild_index(project, "silhouettes", "movie", registry=registry)
    assert query_page(project, "silhouettes", "movie")["records"] == []
    assert len(query_page(project, "silhouettes", "movie", assignment_state="inactive")["records"]) == 1
    with pytest.raises(ValueError):
        resolve_silhouette(project, instance, registry=registry)


def test_registered_shot_navigation_context_is_preserved(writable, monkeypatch):
    from visualizers import shot_visualizer
    project, registry, instance, content, image = writable
    assert shot_visualizer._ipc_socket_path(str(project)) != shot_visualizer._ipc_socket_path(str(project), registry=registry)
    delivered = []
    monkeypatch.setattr(shot_visualizer, "ipc_send_load", lambda *args, **kwargs: delivered.append(kwargs) or True)
    shot_visualizer.open_at_shot(str(project), "film.mp4", registry=registry)
    assert delivered[0]["registry"] == registry


@pytest.mark.parametrize("state", ["prepared", "installing", "files_published", "committed", "finished", "rolled_back"])
@pytest.mark.parametrize("kind", ["silhouettes", "engravings", "annotation-collection", "historical-exclusion"])
def test_read_recovery_query_preserves_every_state_and_kind(writable, state, kind):
    from contextlib import closing
    from data.resource_storage import _READ_RECOVERY_QUERY, registry_lock
    project, registry, instance, content, image = writable
    baseline = "SELECT 1 FROM publication_operations WHERE state IN ('installing','files_published') OR (kind IN ('annotation-collection','silhouettes') AND state='committed') LIMIT 1"
    with ResourceStore(project, registry, approved=True).transaction() as database:
        database.execute("INSERT INTO publication_operations VALUES(?,?,?,?,?,?)", ("read-state", instance, kind, "", state, "{}"))
    with closing(sqlite3.connect(registry)) as database:
        expected = database.execute(baseline).fetchone()
        assert database.execute(_READ_RECOVERY_QUERY).fetchone() == expected
    if expected:
        with pytest.raises(ValueError, match="publication recovery"):
            with registry_lock(project, registry):
                pytest.fail("Recovery-required state was hidden")
    else:
        with registry_lock(project, registry):
            pass


def test_read_recovery_query_uses_existing_partial_index(writable):
    from contextlib import closing
    from data.resource_storage import _READ_RECOVERY_QUERY
    project, registry, instance, content, image = writable
    baseline = "SELECT 1 FROM publication_operations WHERE state IN ('installing','files_published') OR (kind IN ('annotation-collection','silhouettes') AND state='committed') LIMIT 1"
    with ResourceStore(project, registry, approved=True).transaction() as database:
        database.executemany("INSERT INTO publication_operations VALUES(?,?,?,'','finished','{}')",
                             (("finished-" + str(number), instance, "silhouettes") for number in range(1000)))
    with closing(sqlite3.connect(registry)) as database:
        before = [row[3] for row in database.execute("EXPLAIN QUERY PLAN " + baseline)]
        after = [row[3] for row in database.execute("EXPLAIN QUERY PLAN " + _READ_RECOVERY_QUERY)]
        assert any("SCAN publication_operations" in detail and "USING" not in detail for detail in before)
        assert any("USING INDEX one_pending_publication" in detail for detail in after)
        assert database.execute(baseline).fetchone() is None
        assert database.execute(_READ_RECOVERY_QUERY).fetchone() is None


def test_read_recovery_mixed_journal_detects_and_clears_pending(writable):
    from data.resource_storage import registry_lock
    project, registry, instance, content, image = writable
    store = ResourceStore(project, registry, approved=True)
    with store.transaction() as database:
        database.executemany("INSERT INTO publication_operations VALUES(?,?,?,?,?,'{}')", [
            ("complete", instance, "silhouettes", "", "finished"),
            ("retired", instance, "silhouettes", "", "rolled_back"),
            ("reserved", instance, "engravings", "frame", "prepared"),
            ("committed", instance, "engravings", "isolated", "committed"),
        ])
    with registry_lock(project, registry):
        pass
    with store.transaction() as database:
        database.execute("UPDATE publication_operations SET state='files_published' WHERE operation_id='reserved'")
    with pytest.raises(ValueError, match="publication recovery"):
        with registry_lock(project, registry):
            pytest.fail("Mixed pending publication was hidden")
    with store.transaction() as database:
        database.execute("UPDATE publication_operations SET state='finished' WHERE operation_id='reserved'")
        assert database.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with registry_lock(project, registry):
        pass


def test_read_recovery_guard_observes_writer_commit_and_rollback(writable):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from data.resource_storage import registry_lock
    project, registry, instance, content, image = writable
    store = ResourceStore(project, registry, approved=True)
    started = Event()
    def reader():
        started.set()
        with registry_lock(project, registry):
            return True
    with ThreadPoolExecutor(max_workers=1) as executor:
        with store.transaction() as database:
            database.execute("INSERT INTO publication_operations VALUES(?,?,?,'','files_published','{}')", ("writer", instance, "silhouettes"))
            future = executor.submit(reader)
            assert started.wait(5)
            assert not future.done()
        with pytest.raises(ValueError, match="publication recovery"):
            future.result(timeout=5)
    with pytest.raises(RuntimeError, match="rollback probe"):
        with store.transaction() as database:
            database.execute("UPDATE publication_operations SET state='finished' WHERE operation_id='writer'")
            raise RuntimeError("rollback probe")
    with pytest.raises(ValueError, match="publication recovery"):
        with registry_lock(project, registry):
            pytest.fail("Rolled-back completion became visible")
    with store.transaction() as database:
        database.execute("UPDATE publication_operations SET state='finished' WHERE operation_id='writer'")
    with registry_lock(project, registry):
        pass


@pytest.mark.parametrize("failure", [None, "body", "query", "pending", "cancel"])
def test_registry_read_connection_closes_before_yield_and_on_failure(writable, monkeypatch, failure):
    import fcntl
    import gc
    from data import resource_storage
    project, registry, instance, content, image = writable
    if failure == "pending":
        with ResourceStore(project, registry, approved=True).transaction() as database:
            database.execute("INSERT INTO publication_operations VALUES(?,?,?,'','files_published','{}')", ("pending-close", instance, "silhouettes"))
    original_connect = sqlite3.connect
    connections = []
    events = []
    class TrackedConnection(sqlite3.Connection):
        def execute(self, query, *arguments, **keywords):
            result = super().execute(query, *arguments, **keywords)
            if failure == "query" and query == resource_storage._READ_RECOVERY_QUERY:
                raise sqlite3.OperationalError("connection query failure")
            return result
        def __exit__(self, exception_type, exception, traceback):
            events.append(("transaction-exit", exception_type))
            return super().__exit__(exception_type, exception, traceback)
        def close(self):
            events.append(("close", None))
            return super().close()
    def connect(*arguments, **keywords):
        connection = original_connect(*arguments, factory=TrackedConnection, **keywords)
        connections.append(connection)
        return connection
    monkeypatch.setattr(resource_storage.sqlite3, "connect", connect)
    expected = {"body": RuntimeError, "query": sqlite3.OperationalError, "pending": ValueError, "cancel": KeyboardInterrupt}
    enabled = gc.isenabled()
    gc.disable()
    try:
        for repeat in range(10):
            def read():
                with resource_storage.registry_lock(project, registry):
                    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
                        connections[-1].execute("SELECT 1")
                    with registry.open("rb") as stream:
                        with pytest.raises(BlockingIOError):
                            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with resource_storage.registry_lock(project, registry):
                        assert len(connections) == repeat + 1
                    if failure == "body":
                        raise RuntimeError("connection body failure")
                    if failure == "cancel":
                        raise KeyboardInterrupt("connection cancellation")
            if failure is None:
                read()
            else:
                with pytest.raises(expected[failure]):
                    read()
            assert len(connections) == repeat + 1
            with pytest.raises(sqlite3.ProgrammingError, match="closed"):
                connections[-1].execute("SELECT 1")
            expected_exit = sqlite3.OperationalError if failure == "query" else ValueError if failure == "pending" else None
            assert events[-2:] == [("transaction-exit", expected_exit), ("close", None)]
        with resource_storage.registry_lock(project, registry, exclusive=True):
            assert len(connections) == 10
    finally:
        for connection in connections:
            connection.close()
        if enabled:
            gc.enable()


def test_registry_resolution_descriptors_stable_without_gc(writable):
    import gc
    import os
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    def descriptor_count():
        count = 0
        for descriptor in os.listdir("/proc/self/fd"):
            try:
                count += os.readlink("/proc/self/fd/" + descriptor) == str(registry)
            except FileNotFoundError:
                pass
        return count
    gc.collect()
    initial = descriptor_count()
    enabled = gc.isenabled()
    gc.disable()
    try:
        for repeat in range(40):
            current = resolve_silhouette(project, instance, registry=registry)
            assert current["record"]["instance_id"] == instance
            assert current["image_bytes"] == image.read_bytes()
            assert descriptor_count() == initial
    finally:
        if enabled:
            gc.enable()


@pytest.mark.parametrize("function,scenario", [
    (function, scenario)
    for function in ("indexed_publications", "annotation_commitment")
    for scenario in ("success", "empty", "sql", "processing", "nested-shared", "nested-exclusive", "pending", "cancel")
] + [("annotation_commitment", "missing-table")])
def test_owned_registry_reads_close_without_gc(writable, monkeypatch, function, scenario):
    from contextlib import closing, nullcontext
    import fcntl
    import gc
    import os
    from data.resource_storage import registry_lock
    from services import resource_resolution
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    media = locations.find_media(project, "movie", filename="film.mp4")
    locations.annotation_commitment(project, media['filename'], 'movie', registry)
    publication = resolve_silhouette(project, instance, registry=registry)
    commitment = locations.annotation_commitment(project, "film.mp4", "movie", registry)
    with closing(sqlite3.connect(registry)) as database, database:
        if scenario == "empty":
            if function == "annotation_commitment":
                database.execute("DELETE FROM annotation_layouts")
        elif scenario == "missing-table":
            database.execute("DROP TABLE annotation_layouts")
        elif scenario == "processing":
            if function == "indexed_publications":
                publication["image"].write_bytes(b"corrupt published image")
            else:
                database.execute("UPDATE annotation_layouts SET artifacts='[]', revision=revision+1")
        elif scenario == "pending":
            database.execute("INSERT INTO publication_operations VALUES(?,?,?,'','files_published','{}')", ("lifetime-pending", instance, "silhouettes"))
    def descriptor_count():
        count = 0
        for descriptor in os.listdir("/proc/self/fd"):
            try:
                count += os.readlink("/proc/self/fd/" + descriptor) == str(registry)
            except FileNotFoundError:
                pass
        return count
    def check_lock(held):
        with registry.open("rb") as stream:
            if held:
                with pytest.raises(BlockingIOError):
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    original_connect = sqlite3.connect
    original_resolve = resource_resolution.resolve_silhouette
    connections = []
    query_prefix = "SELECT l.instance_id,l.mode " if function == "indexed_publications" else "SELECT key,value FROM meta"
    class TrackedConnection(sqlite3.Connection):
        def execute(self, query, *arguments, **keywords):
            if query.startswith(query_prefix):
                self.owned = True
                self.events = []
                connections.append(self)
                assert self.uri.endswith("?mode=ro") and self.options == {"uri": True}
                check_lock(True)
                with pytest.raises(sqlite3.OperationalError, match="readonly"):
                    super().execute("CREATE TABLE lifetime_write_forbidden(value)")
                if scenario == "sql":
                    return super().execute("SELECT missing_lifetime_column FROM meta")
                if scenario == "cancel":
                    raise KeyboardInterrupt("lifetime cancellation")
                return super().execute(query, *arguments, **keywords)
            return super().execute(query, *arguments, **keywords)
        def __exit__(self, exception_type, exception, traceback):
            if getattr(self, "owned", False):
                self.events.append(("transaction-exit", exception_type))
            return super().__exit__(exception_type, exception, traceback)
        def close(self):
            if getattr(self, "owned", False):
                check_lock(True)
                self.events.append(("close", None))
            return super().close()
    def connect(*arguments, **keywords):
        connection = original_connect(*arguments, factory=TrackedConnection, **keywords)
        connection.uri, connection.options = str(arguments[0]), keywords
        return connection
    def resolve(*arguments, **keywords):
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connections[-1].execute("SELECT 1")
        return original_resolve(*arguments, **keywords)
    monkeypatch.setattr(sqlite3, "connect", connect)
    if function == "indexed_publications":
        monkeypatch.setattr(resource_resolution, "resolve_silhouette", resolve)
    failures = {
        "sql": (sqlite3.OperationalError, "missing_lifetime_column"),
        "processing": (ValueError, "checksum" if function == "indexed_publications" else "artifact manifest"),
        "pending": (ValueError, "publication recovery"),
        "cancel": (KeyboardInterrupt, "lifetime cancellation"),
    }
    enabled = gc.isenabled()
    gc.collect()
    initial = descriptor_count()
    gc.disable()
    try:
        for repeat in range(10):
            error = pytest.raises(failures[scenario][0], match=failures[scenario][1]) if scenario in failures else nullcontext()
            nested = registry_lock(project, registry, exclusive=scenario == "nested-exclusive") if scenario.startswith("nested-") else nullcontext()
            with error:
                with nested:
                    if function == "indexed_publications":
                        result = resource_resolution.indexed_publications(project, "silhouettes", "gameplay" if scenario == "empty" else "movie", registry=registry)
                        if scenario == "empty":
                            assert result == []
                        else:
                            assert len(result) == 1 and result[0]["instance_id"] == instance
                            assert all(result[0][key] == value for key, value in publication["record"].items())
                            assert result[0]["output_png"].read_bytes() == image.read_bytes()
                    else:
                        result = locations.annotation_commitment(project, "film.mp4", "movie", registry)
                        if scenario in ("empty", "missing-table"):
                            assert result is None
                        else:
                            assert result == commitment
                            assert digest(locations.annotation_path(project, "film.mp4", "movie")) == result["artifacts"][".annotations.json"]
                    if scenario.startswith("nested-"):
                        check_lock(True)
                        if scenario == "nested-shared":
                            with pytest.raises(ValueError, match="upgraded"):
                                with registry_lock(project, registry, exclusive=True):
                                    pytest.fail("Shared registry lock was upgraded")
            assert descriptor_count() == initial
            check_lock(False)
            if scenario != "pending":
                assert len(connections) == repeat + 1
                database = connections[-1]
                expected_exit = sqlite3.OperationalError if scenario == "sql" else KeyboardInterrupt if scenario == "cancel" else ValueError if scenario == "processing" and function == "annotation_commitment" else None
                assert database.events == [("transaction-exit", expected_exit), ("close", None)]
                with pytest.raises(sqlite3.ProgrammingError, match="closed"):
                    database.execute("SELECT 1")
            else:
                assert connections == []
    finally:
        for database in connections:
            sqlite3.Connection.close(database)
        if enabled:
            gc.enable()


def test_existing_registry_lock_supports_nested_recovery_without_upgrade(writable):
    from data.resource_storage import registry_lock
    project, registry, instance, content, image = writable
    with registry_lock(project, registry, exclusive=True):
        with registry_lock(project, registry):
            with ResourceStore(project, registry, approved=True).transaction() as database:
                assert database.execute("SELECT count(*) FROM instances").fetchone()[0] == 1
    with registry_lock(project, registry):
        with pytest.raises(ValueError, match="upgraded"):
            with registry_lock(project, registry, exclusive=True):
                pytest.fail("Read lock was upgraded")


def test_registered_mosaic_worker_context_and_close_invalidates_late_result(registered_gameplay, resource_app, monkeypatch):
    import threading
    from PyQt5.QtCore import QCoreApplication, QEvent
    from visualizers.mosaic_visualizer import MosaicVisualizer
    from services import search
    project, registry, instance, content, annotation = registered_gameplay
    monkeypatch.setattr("tool.prefs.get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr("tool.prefs.set", lambda *args, **kwargs: None)
    entered, release = threading.Event(), threading.Event()
    captured = []
    original = search.vocabulary_from_index
    def controlled(*args, **kwargs):
        captured.append(kwargs.get("registry"))
        entered.set()
        assert release.wait(3)
        return original(*args, **kwargs)
    monkeypatch.setattr(search, "vocabulary_from_index", controlled)
    window = MosaicVisualizer(str(project), media_type="gameplay", registry=registry)
    worker = None
    try:
        window.field_combo.setCurrentIndex(0)
        window._start_vocabulary_load()
        worker = window._vocab_worker
        resource_app.processEvents()
        assert entered.wait(1)
        assert captured == [registry]
        previous = window._vocab_request_id
        window.close()
        assert window._vocab_request_id > previous
        release.set()
        assert worker.wait(3000)
        resource_app.processEvents()
        assert window._vocab_request_id > previous
    finally:
        release.set()
        if worker is not None:
            try:
                worker.wait(3000)
            except RuntimeError:
                pass
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_committed_association_changes_preserve_instance_and_unknown_evidence(writable):
    from data.shotlist import write_shotlist
    project, registry, instance, content, image = writable
    write_shotlist(project, 'film.mp4', 'movie', [{'shot_id': content['shot_id'], 'start_frame': 10, 'end_frame': 20}], registry=registry, approved=True)
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    original_bytes = resolve_silhouette(project, instance, registry=registry)["image_bytes"]
    current_shot = "tmdb_1@f000010-f000019"
    write_shotlist(project, "film.mp4", "movie", [{"shot_id": current_shot, "start_frame": 10, "end_frame": 19}], registry=registry, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["record"]["instance_id"] == instance
    assert current["record"]["source_validation"]["current_shot_id"] == current_shot
    assert current["record"]["source_validation"]["current_association_known"] is True
    write_shotlist(project, "film.mp4", "movie", [], registry=registry, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    assert current["image_bytes"] == original_bytes
    assert current["record"]["source_validation"]["current_association_known"] is False
    assert current["record"]["source_validation"]["current_shot_id"] == current_shot
    assert len(current["record"]["source_validation"]["committed_edits"]) == 2


def test_precommit_intent_cannot_mark_resources_before_expected_commit(writable):
    from services.resource_publication import mark_media_resources_dirty
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    source = locations.annotation_path(project, "film.mp4", "movie")
    before = source.read_bytes()
    intent = mark_media_resources_dirty(project, "film.mp4", "movie", "committed_annotation_edit", registry=registry, approved=True,
                                      committed_path=source, committed_sha256=__import__("hashlib").sha256(b"[]").hexdigest(), _defer=True)
    with pytest.raises(ValueError, match="not committed"):
        recover_publication(project, registry, intent["operation_id"], approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    assert not current["record"].get("source_validation", {}).get("dirty")
    assert current["revision"] == 1 and source.read_bytes() == before


def test_actual_registered_cli_retirement_plans_do_not_change_assets(registered_gameplay, monkeypatch):
    import cli
    project, registry, instance, content, annotation = registered_gameplay
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args, **kwargs: None)
    before = registry.read_bytes(), annotation.read_bytes(), resolve_silhouette(project, instance, registry=registry)["image_bytes"]
    arguments = cli.build_parser().parse_args(["index", "silhouette", "clear", "--all", "--media", "gameplay", "--resource-registry", str(registry)])
    arguments.func(arguments)
    assert before == (registry.read_bytes(), annotation.read_bytes(), resolve_silhouette(project, instance, registry=registry)["image_bytes"])
    arguments = cli.build_parser().parse_args(["annotate", "remove", "--all", "--media", "gameplay", "--resource-registry", str(registry)])
    arguments.func(arguments)
    assert before == (registry.read_bytes(), annotation.read_bytes(), resolve_silhouette(project, instance, registry=registry)["image_bytes"])


def test_optional_annotation_reader_still_rejects_missing_commitment(registered_gameplay):
    project, registry, instance, content, annotation = registered_gameplay
    metadata = project / "data/metadata/gameplay.json"
    document = json.loads(metadata.read_text())
    document["media"].append({"filename": "unannotated.mp4", "media_id": "game_rdr2_abcd0000"})
    from data.annotate import atomic_write_text
    atomic_write_text(metadata, json.dumps(document))
    missing = locations.resolve_annotation(project, "unannotated.mp4", "gameplay", registry=registry, required=False)
    assert not missing.exists()
    annotation.unlink()
    with pytest.raises((ValueError, OSError)):
        locations.resolve_annotation(project, content["filename"], "gameplay", registry=registry, required=False)


def test_metadata_read_does_not_repair(tmp_path):
    path = tmp_path / "engraving.json"
    path.write_text('{"status":"generating"}')
    before = path.read_bytes()
    assert read_engraving_meta(path)["status"] == "generating"
    assert path.read_bytes() == before
