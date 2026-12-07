import json
import sqlite3

import pytest

from data import resource_locations as locations
from data.resource_storage import ResourceStore, digest
from services.engraving_lifecycle import apply_removal, plan_resource_removal
from services.resource_publication import publish_resource, recover_publication
from services.resource_resolution import resolve_engraving, resolve_silhouette, indexed_publications
from test_resource_storage import writable, registered_gameplay, _engraving_draft, test_both_mode_publications_and_runs as publish_both_modes


def selection(instance, kind="silhouettes", mode=""):
    return [{"instance_id": instance, "kind": kind, "mode": mode}]


@pytest.mark.parametrize("fixture", ["writable", "registered_gameplay"])
def test_removal_preserves_reservations_sources_and_unrelated_resources(request, fixture, monkeypatch):
    project, registry, instance, content, _ = request.getfixturevalue(fixture)
    image = project / "input.png"
    if fixture == "writable":
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    second = ResourceStore(project, registry, approved=True).register_extractions(
        [{**content, "registration_key": "3" * 64}])[0][1]
    publish_resource(project, registry, second, "silhouettes", {**content, "instance_id": second}, image, approved=True)
    other = resolve_silhouette(project, second, registry=registry)
    original = other["image"].read_bytes(), other["metadata"].read_bytes()
    source = locations.resolve_annotation(project, content["filename"], content["media_type"], registry=registry)
    before_source = source.read_bytes()
    with sqlite3.connect(registry) as database:
        identities = database.execute("SELECT registration_key,instance_id FROM instances ORDER BY instance_id").fetchall()
        water = database.execute("SELECT * FROM shots").fetchall()
    book = project / "outputs/books/copy"
    book.mkdir(parents=True)
    (book / "copy.png").write_bytes(current["image"].read_bytes())
    (book / "layers.json").write_text(json.dumps([{"id": "copy", "source": "copy.png"}]))
    import services.illustration_index as index
    import services.resource_validation as validation
    import services.resource_publication as publication
    source_annotation = validation.source_annotation
    invalidations = []
    monkeypatch.setattr(index, "invalidate_index", lambda _p, kind, media: invalidations.append((kind, media)))
    monkeypatch.setattr(index, "rebuild_index", lambda *args, **kwargs: pytest.fail("Removal rebuilt an index"))
    monkeypatch.setattr(validation, "source_annotation", lambda *args, **kwargs: pytest.fail("Removal read source annotations"))
    monkeypatch.setattr(publication, "mark_media_resources_dirty", lambda *args, **kwargs: pytest.fail("Removal dirtied unrelated resources"))
    plan = plan_resource_removal(project, selection(instance), registry=registry)
    result = apply_removal(project, plan, approved=True)
    assert result["removed_files"] == 2
    assert not current["metadata"].exists() and not current["image"].exists()
    assert invalidations == [("silhouettes", content["media_type"])]
    assert source.read_bytes() == before_source and (book / "copy.png").read_bytes() == original[0]
    assert (other["image"].read_bytes(), other["metadata"].read_bytes()) == original
    assert [row["instance_id"] for row in indexed_publications(project, "silhouettes", content["media_type"], registry=registry)] == [second]
    with pytest.raises(ValueError, match="Retired"):
        resolve_silhouette(project, instance, registry=registry)
    with sqlite3.connect(registry) as database:
        assert identities == database.execute("SELECT registration_key,instance_id FROM instances ORDER BY instance_id").fetchall()
        assert water == database.execute("SELECT * FROM shots").fetchall()
        assert database.execute("SELECT registration_state FROM instances WHERE instance_id=?", (instance,)).fetchone() == ("retired",)
        with pytest.raises(sqlite3.IntegrityError, match="lifecycle retirement"):
            database.execute("DELETE FROM resource_locations WHERE instance_id=?", (second,))
    with pytest.raises(ValueError, match="cannot be reused"):
        monkeypatch.setattr(validation, "source_annotation", source_annotation)
        ResourceStore(project, registry, approved=True).register_extractions(
            [{**content, "registration_key": "1" * 64 if fixture == "writable" else "2" * 64}])


def engraving_fixture(writable):
    project, registry, instance, _, image = writable
    draft = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", draft, image, mode="frame", approved=True)
    return draft, resolve_engraving(project, instance, registry=registry)


@pytest.mark.parametrize("cascade", [False, True])
def test_dependent_engravings_are_explicit_and_runs_remain(writable, cascade):
    project, registry, instance, _, _ = writable
    draft, engraving = engraving_fixture(writable)
    source = resolve_silhouette(project, instance, registry=registry)
    binding = locations.registered_instance(project, registry, instance)
    run = project / binding["runs"][0]["run_path"]
    before = run.read_bytes()
    blocked = plan_resource_removal(project, selection(instance), registry=registry)
    assert not blocked["safe"]
    with pytest.raises(ValueError, match="dependent engravings"):
        apply_removal(project, blocked, approved=True, force=True)
    plan = plan_resource_removal(project, selection(instance) if cascade else selection(instance, "engravings", "frame"),
                                 registry=registry, include_engravings=cascade)
    assert apply_removal(project, plan, approved=True)["removed_files"] == (4 if cascade else 2)
    assert not engraving["image"].exists() and not engraving["metadata"].exists()
    assert run.read_bytes() == before
    assert indexed_publications(project, "engravings", "movie", registry=registry) == []
    if not cascade:
        assert source["image"].is_file() and resolve_silhouette(project, instance, registry=registry)["revision"] == 1
        with pytest.raises(ValueError, match="cannot be reused"):
            publish_resource(project, registry, instance, "engravings", draft, source["image"], mode="frame", approved=True)
        with pytest.raises(ValueError, match="cannot be reused"):
            ResourceStore(project, registry, approved=True).reserve_generation_run(instance, "objects", "field", "openai", "frame")


def test_single_mode_removal_preserves_other_mode_and_allocation(writable):
    publish_both_modes(writable)
    project, registry, instance, content, image = writable
    retained = resolve_engraving(project, instance, "isolated", registry=registry)
    before = retained["metadata"].read_bytes(), retained["image"].read_bytes()
    plan = plan_resource_removal(project, selection(instance, "engravings", "frame"), registry=registry)
    apply_removal(project, plan, approved=True)
    assert (retained["metadata"].read_bytes(), retained["image"].read_bytes()) == before
    assert [row["mode"] for row in indexed_publications(project, "engravings", "movie", registry=registry)] == ["isolated"]
    with pytest.raises(FileNotFoundError, match="location"):
        resolve_engraving(project, instance, "frame", registry=registry)
    new = ResourceStore(project, registry, approved=True).register_extractions(
        [{**content, "registration_key": "5" * 64}])[0][1]
    assert new != instance
    assert locations.parse_instance_id(new)[1] > locations.parse_instance_id(instance)[1]


@pytest.mark.parametrize("boundary", ["prepared", "installing", "file-0-removed", "file-1-removed", "before-commit", "committed", "invalidated"])
def test_removal_uses_existing_idempotent_publication_recovery(writable, boundary):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    plan = plan_resource_removal(project, selection(instance), registry=registry)
    def interrupt(stage):
        if stage == boundary:
            raise OSError("fixture interruption")
    with pytest.raises(OSError, match="fixture interruption"):
        apply_removal(project, plan, approved=True, interrupt=interrupt)
    with sqlite3.connect(registry) as database:
        operation = database.execute("SELECT operation_id FROM publication_operations WHERE kind='resource-removal'").fetchone()[0]
    if boundary != "prepared":
        with pytest.raises(ValueError, match="recovery"):
            resolve_silhouette(project, instance, registry=registry)
    for _ in range(2):
        assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    assert not plan["canonical_assets"][0].exists() and not plan["metadata_files"][0].exists()


def test_book_dependency_and_stale_plan_cannot_be_forced(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    plan = plan_resource_removal(project, selection(instance), registry=registry)
    book = project / "outputs/books/direct"
    book.mkdir(parents=True)
    manifest = book / "layers.json"
    manifest.write_text(json.dumps([{"id": "direct", "source": str(plan["canonical_assets"][0])}]))
    with pytest.raises(ValueError, match="dependencies changed"):
        apply_removal(project, plan, approved=True)
    blocked = plan_resource_removal(project, selection(instance), registry=registry)
    with pytest.raises(ValueError, match="Book"):
        apply_removal(project, blocked, approved=True, force=True)
    manifest.write_text("[]")
    publish_resource(project, registry, instance, "silhouettes", {**content, "confidence": 0.6}, image,
                     expected_revision=1, approved=True)
    with pytest.raises(ValueError, match="changed after planning"):
        apply_removal(project, plan, approved=True)


def test_prepared_removal_can_cancel_but_started_removal_is_forward_only(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    for boundary in ("prepared", "installing"):
        plan = plan_resource_removal(project, selection(instance), registry=registry)
        def interrupt(stage):
            if stage == boundary:
                raise OSError("stop")
        with pytest.raises(OSError):
            apply_removal(project, plan, approved=True, interrupt=interrupt)
        with sqlite3.connect(registry) as database:
            operation = database.execute("SELECT operation_id FROM publication_operations WHERE kind='resource-removal' AND state!='rolled_back'").fetchone()[0]
        if boundary == "prepared":
            assert recover_publication(project, registry, operation, approved=True, action="rollback")["state"] == "rolled_back"
            assert resolve_silhouette(project, instance, registry=registry)["revision"] == 1
        else:
            with pytest.raises(ValueError, match="not rolled back"):
                recover_publication(project, registry, operation, approved=True, action="rollback")
            assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"


def test_individual_removal_does_not_authenticate_unrelated_resources(writable, monkeypatch):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    second = ResourceStore(project, registry, approved=True).register_extractions(
        [{**content, "registration_key": "4" * 64}])[0][1]
    publish_resource(project, registry, second, "silhouettes", {**content, "instance_id": second}, image, approved=True)
    unrelated = resolve_silhouette(project, second, registry=registry)
    unrelated["metadata"].write_text("out-of-band unrelated corruption")
    monkeypatch.setattr("services.resource_resolution.indexed_publications", lambda *args, **kwargs: pytest.fail("Corpus enumeration"))
    plan = plan_resource_removal(project, selection(instance), registry=registry)
    assert apply_removal(project, plan, approved=True)["removed_files"] == 2
    assert unrelated["metadata"].read_text() == "out-of-band unrelated corruption"


def test_removal_invalidates_only_generated_dependencies(writable):
    from services.corpus_stats import _annotations_fingerprint
    from services.vocabulary_index import _compute_source_hash
    from services.illustration_index import _read_revision

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    vocabulary = _compute_source_hash(project, "movie", registry=registry)
    statistics = _annotations_fingerprint(project, registry=registry)
    untouched = {("engravings", "movie"): _read_revision(project, "engravings", "movie"),
                 ("silhouettes", "gameplay"): _read_revision(project, "silhouettes", "gameplay")}
    assert apply_removal(project, plan_resource_removal(project, selection(instance), registry=registry), approved=True)["removed_files"] == 2
    assert _compute_source_hash(project, "movie", registry=registry) == vocabulary
    assert _annotations_fingerprint(project, registry=registry) != statistics
    for (kind, media), revision in untouched.items():
        assert _read_revision(project, kind, media) == revision


@pytest.mark.parametrize("kind", ["silhouette", "engraving"])
def test_cli_removal_plans_then_applies_exact_identity(writable, monkeypatch, capsys, kind):
    import cli
    import sys

    project, registry, instance, content, image = writable
    if kind == "silhouette":
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
        current = resolve_silhouette(project, instance, registry=registry)
    else:
        _, current = engraving_fixture(writable)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: pytest.fail("Removal changed preferences"))
    arguments = ["crossing", kind, "remove", "--instance-id", instance, "--resource-registry", str(registry)]
    before = registry.read_bytes(), current["metadata"].read_bytes(), current["image"].read_bytes()
    monkeypatch.setattr(sys, "argv", arguments)
    cli.main()
    assert "Nothing removed" in capsys.readouterr().out
    assert before == (registry.read_bytes(), current["metadata"].read_bytes(), current["image"].read_bytes())
    monkeypatch.setattr(sys, "argv", arguments + ["--apply", "--approved-resource-edit"])
    cli.main()
    assert "Removed 2 file(s)" in capsys.readouterr().out
    assert not current["metadata"].exists() and not current["image"].exists()


@pytest.mark.parametrize("kind", ["silhouette", "engraving"])
def test_cli_resumes_interrupted_removal(writable, monkeypatch, kind):
    import cli
    import sys

    project, registry, instance, content, image = writable
    if kind == "silhouette":
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
        plan = plan_resource_removal(project, selection(instance), registry=registry)
    else:
        engraving_fixture(writable)
        plan = plan_resource_removal(
            project, [{"instance_id": instance, "kind": "engravings", "mode": None}],
            registry=registry,
        )
    def interrupt(stage):
        if stage == "installing":
            raise OSError("fixture interruption")
    with pytest.raises(OSError, match="fixture interruption"):
        apply_removal(project, plan, approved=True, interrupt=interrupt)
    with sqlite3.connect(registry) as database:
        operation = database.execute(
            "SELECT operation_id FROM publication_operations WHERE kind='resource-removal'",
        ).fetchone()[0]
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: pytest.fail("Recovery changed preferences"))
    monkeypatch.setattr(sys, "argv", [
        "crossing", kind, "remove", "--resume", operation, "--resource-registry", str(registry),
        "--apply", "--approved-resource-edit",
    ])
    cli.main()
    assert all(not path.exists() for path in plan["canonical_assets"] + plan["metadata_files"])
    with sqlite3.connect(registry) as database:
        assert database.execute(
            "SELECT state FROM publication_operations WHERE operation_id=?", (operation,),
        ).fetchone()[0] == "finished"
