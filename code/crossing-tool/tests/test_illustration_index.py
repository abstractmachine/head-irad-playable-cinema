import json
import sqlite3
import pytest
from argparse import Namespace
from pathlib import Path
from unittest.mock import Mock, call, patch

import cli
import services.illustration_index as illustration_index_mod
from data import annotate
from data.annotate import UNTYPED_SHOT_TYPE
from data.media_id import build_shot_id
from data.metadata import save_json_metadata
from services.illustration_index import (
    ALL,
    ALL_MEDIA,
    index_path,
    invalidate_for_record,
    invalidate_index,
    load_index,
    query_facets,
    query_field_counts,
    query_page,
    query_shot_type_counts,
    query_untyped_records,
    rebuild_index,
)
from test_resource_storage import writable


@pytest.fixture
def pending_collection(writable):
    from data.resource_storage import ResourceStore
    from services.resource_publication import publish_resource
    from test_resource_storage import _engraving_draft

    project, registry, instance, content, image = writable
    identities = {}
    for index, state in enumerate(("frame", "isolated", "unlinked", "unmarked", "failed")):
        if index:
            instance = ResourceStore(project, registry, approved=True).register_extractions([
                {**content, "registration_key": f"{index + 2:064x}"},
            ])[0][1]
        identities[state] = instance
        metadata = {**content, "instance_id": instance, "human_best": state != "unmarked"}
        if state in ("frame", "isolated", "unlinked"):
            draft = _engraving_draft((project, registry, instance, metadata, image),
                                     mode="isolated" if state == "isolated" else "frame")
            if state != "unlinked":
                publish_resource(project, registry, instance, "engravings", draft, image,
                                 mode=state, approved=True)
        else:
            publish_resource(project, registry, instance, "silhouettes", metadata, image, approved=True)
            if state == "failed":
                store = ResourceStore(project, registry, approved=True)
                attempt = store.reserve_generation_run(instance, "objects", "field", "local", "frame")
                store.finish_generation_attempt(attempt, "failed")
    rebuild_index(project, "silhouettes", "movie")
    rebuild_index(project, "silhouettes", "gameplay")
    return project, registry, identities


@pytest.mark.parametrize("mode", [None, "frame", "isolated"])
@pytest.mark.parametrize("engraved", [None, True, False])
def test_engraving_state_filters_use_only_linked_relationships(pending_collection, monkeypatch, mode, engraved):
    project, registry, identities = pending_collection
    linked = {identities[state] for state in ("frame", "isolated") if mode is None or state == mode}
    marked = set(identities.values()) - {identities["unmarked"]}
    expected = marked if engraved is None else marked & linked if engraved else marked - linked
    monkeypatch.setattr(illustration_index_mod, "rebuild_index",
                        Mock(side_effect=AssertionError("Rebuilt an index while filtering")))
    with patch.object(illustration_index_mod, "_deserialize_record",
                      wraps=illustration_index_mod._deserialize_record) as consume:
        facets = query_facets(project, "silhouettes", ALL_MEDIA,
                              human_best=True, engraved=engraved, engraving_mode=mode)
        assert facets["labels"] == ([{"label": "field", "count": len(expected)}] if expected else [])
        consume.assert_not_called()
        page = query_page(
            project, "silhouettes", ALL_MEDIA, human_best=True,
            engraved=engraved, engraving_mode=mode, title="film",
            field="objects", letter="F", label="field", offset=0, limit=1,
        )
        assert page["status"] == "ready"
        assert page["total"] == len(expected)
        assert len(page["records"]) == min(1, len(expected))
        assert consume.call_count <= 1
        if expected:
            assert page["records"][0]["instance_id"] in expected
        missing = query_page(project, "silhouettes", "movie", human_best=True,
                             engraved=engraved, engraving_mode=mode, field="animals")
        assert missing["total"] == 0
    assert query_page(project, "silhouettes", "movie", human_best=False,
                      engraved=False, engraving_mode=mode)["total"] == 1


def test_pending_counts_and_batch_selection_share_indexed_scope(pending_collection, monkeypatch):
    from services import resource_resolution
    from services.engraving_batch import query_pending_silhouettes, scan_best_silhouettes

    project, registry, identities = pending_collection
    forbidden = Mock(side_effect=AssertionError("Pending count consumed a resource"))
    with monkeypatch.context() as scoped:
        scoped.setattr(illustration_index_mod, "_deserialize_record", forbidden)
        scoped.setattr(resource_resolution, "indexed_publications", forbidden)
        scoped.setattr(resource_resolution, "resolve_silhouette", forbidden)
        scoped.setattr("services.engraving_paths.engraving_is_generated", forbidden)
        assert query_pending_silhouettes(project, ALL_MEDIA, count_only=True)["total"] == 3
        assert query_pending_silhouettes(project, "movie", mode="isolated", count_only=True)["total"] == 3
        assert query_pending_silhouettes(project, "movie", label="other", count_only=True)["total"] == 0
    monkeypatch.setattr(resource_resolution, "indexed_publications", forbidden)
    monkeypatch.setattr("services.engraving_paths.engraving_is_generated", forbidden)
    pending = scan_best_silhouettes(project, "movie", pending_mode="frame", registry=registry)
    assert {entry["meta"]["instance_id"] for entry in pending} == {
        identities["isolated"], identities["unlinked"], identities["failed"],
    }


@pytest.mark.parametrize("evidence, mode", [(None, "frame"), ("contextual", "frame"), ("silhouette", "isolated")])
def test_local_batch_evidence_pending_scope_and_existing_reporting(
    pending_collection, monkeypatch, capsys, evidence, mode,
):
    from services.engraving_batch import query_pending_silhouettes
    from services.engraving_local_config import canonical_mode

    project, registry, identities = pending_collection
    expected = query_pending_silhouettes(project, "movie", mode=mode)["records"]
    expected_ids = {record["instance_id"] for record in expected}
    assert identities[mode] not in expected_ids
    assert identities["unmarked"] not in expected_ids
    assert {identities["failed"], identities["unlinked"]} <= expected_ids
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    forbidden = Mock(side_effect=AssertionError("Batch rebuilt indexes or enumerated the collection"))
    monkeypatch.setattr(illustration_index_mod, "rebuild_index", forbidden)
    monkeypatch.setattr(illustration_index_mod, "rebuild_all", forbidden)
    monkeypatch.setattr("services.resource_resolution.indexed_publications", forbidden)
    notify = Mock(return_value=True)
    monkeypatch.setattr("services.notify.discord_notify", notify)

    def convert(project_path, sources, **kwargs):
        assert project_path == str(project)
        assert sources == [record["path"] for record in expected]
        assert canonical_mode(kwargs["config"]) == mode
        assert kwargs["approved"] is True
        assert kwargs["publish_selected"] is True
        assert kwargs["expected_revision"] == 0
        assert kwargs["force"] is False
        kwargs["progress"]("Repair: Steps 7/40")
        for index, source in enumerate(sources, start=1):
            kwargs["on_result"](index, len(sources), source, {"status": "needs_review"}, None)
        return {"converted": len(sources), "reused": 0, "needs_review": len(sources),
                "rejected": 0, "failed": 0, "total": len(sources)}

    conversion = Mock(side_effect=convert)
    monkeypatch.setattr("services.engraving_local_pipeline.convert_batch", conversion)
    arguments = ["engraving", "batch", "--verbose", "--notify", "--link"]
    if evidence is not None:
        arguments += ["--media", "movie", "--evidence", evidence]
    args = cli.build_parser(read_preferences=False).parse_args(arguments)
    args.func(args)
    conversion.assert_called_once()
    notify.assert_called_once()
    assert notify.call_args.args[1] == str(project)
    assert "failed=0" in notify.call_args.args[0]
    output = capsys.readouterr().out
    assert "Repair: Steps 7/40" in output
    assert f"[{len(expected)}/{len(expected)}] needs_review" in output
    assert f"total={len(expected)}" in output
    forbidden.assert_not_called()


def test_local_batch_consumes_pending_mode_and_all_media_scope(pending_collection, writable, monkeypatch, capsys):
    from services.engraving_local_config import resolve_config
    from services.engraving_batch import query_pending_silhouettes
    from data import resource_locations
    from data.resource_storage import ResourceStore
    from services.resource_publication import publish_resource

    project, registry, _ = pending_collection
    _, _, _, content, image = writable
    media = {"media_id": "game_rdr2_ce5e0bba", "filename": "recording.mp4"}
    record = {**media, "media_type": "gameplay", "filename_stem": "recording",
              "shot_id": media["media_id"] + "@f000010-f000020",
              "frame": 12, "field": "objects", "label": "field"}
    (project / "data/metadata/gameplay.json").write_text(json.dumps({"media": [media]}))
    annotation = resource_locations.annotation_destination(project, media, "gameplay")
    annotation.parent.mkdir(parents=True)
    annotation.write_text(json.dumps([{"shot": {"shot_id": record["shot_id"],
                                               "annotation": {"objects": ["field"]}}}]))
    store = ResourceStore(project, registry, approved=True)
    store.commit_annotation_layout(media, "gameplay", "media-first-v1")
    instance = store.register_extractions([{**record, "registration_key": "f" * 64}])[0][1]
    publish_resource(project, registry, instance, "silhouettes",
                     {**content, **record, "instance_id": instance, "human_best": True}, image, approved=True)
    rebuild_index(project, "silhouettes", "gameplay")
    expected = query_pending_silhouettes(project, ALL_MEDIA)["records"]
    assert {record["media_type"] for record in expected} == {"movie", "gameplay"}
    monkeypatch.setattr(cli, "_require_path", lambda: None)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(project) if key == "path" else default)
    monkeypatch.setattr(cli.prefs, "set", lambda *args: None)
    monkeypatch.setattr(cli, "_local_engraving_config", lambda args: resolve_config())
    convert = Mock(side_effect=lambda project, sources, **kwargs: {
        "converted": 0, "reused": 0, "needs_review": 0, "rejected": 0,
        "failed": len(sources), "total": len(sources),
    })
    monkeypatch.setattr("services.engraving_local_pipeline.convert_batch", convert)
    monkeypatch.setattr("services.resource_resolution.indexed_publications",
                        Mock(side_effect=AssertionError("Enumerated silhouettes")))
    args = cli.build_parser().parse_args([
        "engraving", "batch", "--media", "both", "--link",
    ])
    args.resource_registry = registry
    for limit in (None, 2):
        args.limit = limit
        with pytest.raises(SystemExit) as failure:
            args.func(args)
        assert failure.value.code == 1
        assert convert.call_args.args[1] == [record["path"] for record in expected[:limit]]
        assert convert.call_args.kwargs["force"] is False
        assert query_pending_silhouettes(project, ALL_MEDIA, count_only=True)["total"] == 4
    assert "failed=2" in capsys.readouterr().out


def test_link_removal_updates_pending_without_silhouette_rebuild(pending_collection, monkeypatch):
    from services.engraving_batch import query_pending_silhouettes
    from services.engraving_lifecycle import plan_resource_removal, apply_removal

    project, registry, identities = pending_collection
    before = load_index(project, "silhouettes", "movie")
    assert query_pending_silhouettes(project, "movie", count_only=True)["total"] == 3
    monkeypatch.setattr(illustration_index_mod, "rebuild_index",
                        Mock(side_effect=AssertionError("Removal rebuilt an index")))
    plan = plan_resource_removal(project, [
        {"instance_id": identities["frame"], "kind": "engravings", "mode": "frame"},
    ])
    apply_removal(project, plan, approved=True)
    assert load_index(project, "silhouettes", "movie") == before
    assert query_pending_silhouettes(project, "movie", count_only=True)["total"] == 4


@pytest.mark.parametrize("kind", ["silhouettes", "engravings"])
@pytest.mark.parametrize("selected", [None, True, False])
@pytest.mark.parametrize("media", ["movie", ALL_MEDIA])
def test_indexed_selection_filters_pages_and_facets(writable, monkeypatch, kind, selected, media):
    from collections import Counter

    project, *_ = writable
    records_by_media = {
        "movie": [
            {"filename_stem": "Alpha", "field": "animals", "label": "bird", "human_best": True},
            {"filename_stem": "Beta", "field": "objects", "label": "hat", "human_best": True},
            {"filename_stem": "Alpha", "field": "animals", "label": "bird"},
            {"filename_stem": "Alpha", "field": "objects", "label": "hat", "human_best": False},
        ],
        "gameplay": [
            {"filename_stem": "Gamma", "field": "animals", "label": "bird", "human_best": True},
        ],
    }
    for mt, records in records_by_media.items():
        rebuild_index(project, kind, mt)
        for index, record in enumerate(records):
            record.update(
                path=project / f"{mt}-{index}.json", media_type=mt,
                object_id=f"{mt}-{index}", confidence=index / 10,
                assignment={"state": "active"},
            )
        with sqlite3.connect(index_path(project, kind, mt)) as connection:
            illustration_index_mod._insert_records(connection, project, records)

    # These are SQL fixtures: resource consumption is separate from index filtering.
    deserialize = Mock(side_effect=lambda project, payload: json.loads(payload))
    monkeypatch.setattr(illustration_index_mod, "_deserialize_record", deserialize)
    monkeypatch.setattr(illustration_index_mod, "rebuild_index",
                        Mock(side_effect=AssertionError("Browsing rebuilt an index")))
    scope = records_by_media["movie"] if media == "movie" else sum(records_by_media.values(), [])
    expected = [r for r in scope if selected is None or bool(r.get("human_best")) == selected]
    from visualizers.components.illustration_browser import _CatalogLoader
    from visualizers.components.illustration_source import EngravingSource, SilhouetteSource

    source = (SilhouetteSource if kind == "silhouettes" else EngravingSource)(str(project))
    source.set_selection_filter(selected)
    loader = _CatalogLoader(source, media)
    loader.run()
    assert loader.result_cache["films"] == sorted({r["filename_stem"] for r in scope})
    facets = query_facets(project, kind, media, human_best=selected)
    deserialize.assert_not_called()
    assert facets["titles"] == sorted({r["filename_stem"] for r in expected})
    assert facets["fields"] == sorted({r["field"] for r in expected})
    assert facets["labels"] == [
        {"label": label, "count": count}
        for label, count in sorted(Counter(r["label"] for r in expected).items())
    ]
    page = query_page(project, kind, media, human_best=selected, offset=1, limit=1)
    assert page["total"] == len(expected)
    assert len(page["records"]) == min(1, max(0, len(expected) - 1))
    matching = query_page(
        project, kind, media, human_best=selected,
        title="Alpha", field="animals", letter="B", label="bird", limit=1,
    )
    assert matching["total"] == (2 if selected is None else 1)
    assert matching["records"][0]["label"] == "bird"


def test_engraving_rebuild_reads_only_registered_engravings_and_related_annotations(writable, monkeypatch):
    from services import resource_resolution
    from services.resource_publication import publish_resource
    from test_resource_storage import _engraving_draft
    from data import resource_locations

    project, registry, instance, _, image = writable
    draft = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", draft, image, mode="frame", approved=True)
    publications = resource_resolution.indexed_publications
    calls = []

    def scoped_publications(project, source, media_type, **kwargs):
        assert source == "engravings", "Enumerated the silhouette collection"
        calls.append((source, media_type))
        return publications(project, source, media_type, **kwargs)

    monkeypatch.setattr(resource_resolution, "indexed_publications", scoped_publications)
    monkeypatch.setattr(resource_locations, "annotation_files", lambda *a, **k: pytest.fail("Enumerated all annotations"))
    with patch.object(resource_locations, "resolve_annotation", wraps=resource_locations.resolve_annotation) as annotations:
        result = rebuild_index(project, "engravings", "movie")
    assert calls == [("engravings", "movie")]
    assert result["count"] == 1
    assert result["shot_type_lookup"]["annotation_files_read"] == 1
    assert [call.args[1] for call in annotations.call_args_list] == ["film.mp4"]
    assert query_page(project, "engravings", "movie")["records"][0]["instance_id"] == instance


def test_link_replace_select_remove_keeps_browser_and_project_counts_current(writable, monkeypatch):
    from data.resource_storage import ResourceStore
    from services.corpus_stats import get_indexed_field_stats
    from services.resource_publication import publish_resource
    from services.resource_resolution import resolve_engraving, indexed_publications
    from services.silhouette_curation import mark_best, unmark_best
    from services.engraving_lifecycle import plan_resource_removal, apply_removal
    from test_resource_storage import _engraving_draft

    project, registry, instance, content, image = writable
    rebuild_index(project, "engravings", "movie")
    rebuild_index(project, "engravings", "gameplay")
    first = _engraving_draft(writable)
    second_instance = ResourceStore(project, registry, approved=True).register_extractions([
        {**content, "registration_key": "2" * 64},
    ])[0][1]
    second = _engraving_draft((project, registry, second_instance,
                              {**content, "instance_id": second_instance}, image))
    # Completed but unlinked research attempts do not count.
    assert get_indexed_field_stats(project, "engravings")["count"] == 0
    monkeypatch.setattr(illustration_index_mod, "rebuild_index",
                        lambda *a, **k: pytest.fail("Rebuilt a ready index for one relationship"))

    def assert_count(expected):
        stats = get_indexed_field_stats(project, "engravings")
        page = query_page(project, "engravings", ALL_MEDIA)
        assert stats["state"] == page["status"] == "ready"
        assert stats["count"] == page["total"] == len(page["records"]) == expected

    for selected_instance, draft in ((instance, first), (second_instance, second)):
        publish_resource(project, registry, selected_instance, "engravings", draft, image, mode="frame", approved=True)
    assert_count(2)
    selected = indexed_publications(project, "engravings", "movie")[0]
    mark_best(selected, project_path=project, approved=True)
    assert_count(2)
    assert query_page(project, "engravings", "movie", human_best=True)["total"] == 1
    unmark_best(selected, project_path=project, approved=True)
    assert_count(2)
    current = resolve_engraving(project, instance)
    publish_resource(project, registry, instance, "engravings", current["record"], current["image"],
                     mode="frame", expected_revision=current["revision"], approved=True)
    assert_count(2)
    plan = plan_resource_removal(project, [
        {"instance_id": instance, "kind": "engravings", "mode": "frame"},
    ])
    apply_removal(project, plan, approved=True)
    assert_count(1)
    assert query_page(project, "engravings", "movie")["records"][0]["instance_id"] == second_instance


def test_engraving_index_failure_is_explicit_and_publication_recovery_is_idempotent(writable, monkeypatch):
    from services.resource_publication import publish_resource, recover_publication
    from test_resource_storage import _engraving_draft, pending_id

    project, registry, instance, _, image = writable
    draft = _engraving_draft(writable)
    rebuild_index(project, "engravings", "movie")
    def fail_index(*args):
        raise OSError("fixture index write failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(illustration_index_mod, "_insert_records", fail_index)
        with pytest.raises(OSError, match="fixture index write failure"):
            publish_resource(project, registry, instance, "engravings", draft, image, mode="frame", approved=True)
    operation = pending_id(registry)
    assert load_index(project, "engravings", "movie")["status"] == "stale"
    for _ in range(2):
        assert recover_publication(project, registry, operation, approved=True)["state"] == "finished"
    assert query_page(project, "engravings", "movie")["total"] == 1
    # Recovery does not falsely clear pre-existing stale evidence.
    assert load_index(project, "engravings", "movie")["status"] == "stale"


def test_engraving_checksum_drift_is_an_explicit_page_and_rebuild_failure(writable):
    from services.resource_publication import publish_resource
    from services.resource_resolution import resolve_engraving
    from test_resource_storage import _engraving_draft

    project, registry, instance, _, image = writable
    draft = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", draft, image, mode="frame", approved=True)
    path = resolve_engraving(project, instance)["metadata"]
    path.write_text(path.read_text() + "\n")
    result = query_page(project, "engravings", "movie")
    assert result["status"] == "error" and result["records"] == []
    assert str(path) in result["error"]
    with pytest.raises(ValueError, match="checksum differs"):
        rebuild_index(project, "engravings", "movie")


@pytest.mark.parametrize("legacy_columns", [False, True])
@pytest.mark.parametrize("assignment", ["active", "inactive", "superseded"])
def test_classification_free_browsing_preserves_existing_indexes_and_assignments(
    writable, legacy_columns, assignment,
):
    from services.resource_publication import publish_resource
    from services.resource_resolution import resolve_silhouette
    from visualizers.components.illustration_source import SilhouetteSource

    project, registry, instance, content, image = writable
    content = {**content, "search_provenance": {"state": "unverifiable"}}
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    if assignment != "active":
        current = resolve_silhouette(project, instance, registry=registry)
        publish_resource(
            project, registry, instance, "silhouettes",
            {**current["record"], "assignment": {"state": assignment}}, current["image"],
            expected_revision=1, approved=True, _assignment_only=True,
        )
    rebuild_index(project, "silhouettes", "movie", registry=registry)
    path = index_path(project, "silhouettes", "movie")
    with sqlite3.connect(path) as database:
        assert not any(row[1].startswith("search_provenance") for row in database.execute("PRAGMA table_info(records)"))
        payload = json.loads(database.execute("SELECT payload FROM records").fetchone()[0])
        assert "search_provenance" not in payload
        if legacy_columns:
            for column in ("state", "reason", "audit_version"):
                database.execute(f"ALTER TABLE records ADD COLUMN search_provenance_{column} TEXT")
            database.execute("CREATE INDEX records_search_provenance_state ON records(search_provenance_state)")
            payload["search_provenance"] = {"state": "unverifiable"}
            database.execute("UPDATE records SET search_provenance_state='unverifiable', payload=?", (json.dumps(payload),))
    before = path.read_bytes()
    expected = 1 if assignment == "active" else 0
    assert load_index(project, "silhouettes", "movie")["status"] == "ready"
    assert query_page(project, "silhouettes", "movie")["total"] == expected
    assert query_facets(project, "silhouettes", "movie")["labels"] == (
        [{"label": content["label"], "count": 1}] if expected else []
    )
    source = SilhouetteSource(str(project))
    source.reload("movie")
    assert source.page()["total"] == expected
    retained = query_page(project, "silhouettes", "movie", assignment_state=ALL)["records"]
    assert len(retained) == 1
    for key in ("media_id", "shot_id", "frame", "source_frame", "sam_model", "frame_match_model"):
        assert retained[0][key] == content[key]
    assert path.read_bytes() == before


def _write_catalog_record(
    project: Path,
    *,
    object_index: int,
    media_id: str,
    shot_id: str,
    field: str,
    label: str,
) -> Path:
    directory = (
        project / "data" / "silhouettes" / "catalog" / "movie"
        / "Typed Film" / label.replace(" ", "_")
    )
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"object_{object_index:04d}.json"
    path.write_text(json.dumps({
        "media_type": "movie",
        "media_id": media_id,
        "shot_id": shot_id,
        "filename": "Typed Film.mp4",
        "filename_stem": "Typed Film",
        "field": field,
        "label": label,
        "png": f"object_{object_index:04d}.png",
    }), encoding="utf-8")
    return path


def _write_typed_annotation_fixture(project: Path) -> tuple[str, list[str], list[Path]]:
    filename = "Typed Film.mp4"
    media_id = "tmdb_1"
    save_json_metadata(project, "movie", [{
        "filename": filename,
        "title": "Typed Film",
        "media_id": media_id,
    }])
    shot_ids = [
        build_shot_id(media_id, index * 100, index * 100 + 99)
        for index in range(6)
    ]
    annotation_path = project / "data" / "annotations" / "shots" / "movie" / "Typed Film.annotations.json"
    annotation_path.parent.mkdir(parents=True, exist_ok=True)
    annotation_path.write_text(json.dumps([
        {"shot": {"shot_id": shot_ids[0], "annotation": {"type": "diegetic", "wearing": ["hat"]}}},
        {"shot": {"shot_id": shot_ids[1], "annotation": {"type": "diegetic", "objects": ["lamp"]}}},
        {"shot": {"shot_id": shot_ids[2], "annotation": {"type": "graphics", "objects": ["title card"]}}},
        {"shot": {"shot_id": shot_ids[3], "annotation": {"wearing": ["coat"]}}},
        {"shot": {"shot_id": shot_ids[4], "annotation": {"type": "   ", "objects": ["chair"]}}},
        {"shot": {"shot_id": shot_ids[5], "annotation": {"type": "untyped", "wearing": ["shirt"]}}},
    ]), encoding="utf-8")
    paths = [
        _write_catalog_record(
            project,
            object_index=index + 1,
            media_id=media_id,
            shot_id=shot_id,
            field=field,
            label=label,
        )
        for index, (shot_id, field, label) in enumerate([
            (shot_ids[0], "wearing", "hat"),
            (shot_ids[1], "objects", "lamp"),
            (shot_ids[2], "objects", "title card"),
            (shot_ids[3], "wearing", "coat"),
            (shot_ids[4], "objects", "chair"),
            (shot_ids[5], "wearing", "shirt"),
        ])
    ]
    return media_id, shot_ids, paths


def test_silhouette_index_reports_missing_ready_and_stale(tmp_path):
    label_dir = tmp_path / "data" / "silhouettes" / "catalog" / "movie" / "film" / "horse"
    label_dir.mkdir(parents=True)
    metadata_path = label_dir / "object_0001.json"
    metadata_path.write_text(json.dumps({
        "media_type": "movie",
        "filename_stem": "film",
        "label": "horse",
        "field": "animals",
        "png": "object_0001.png",
    }), encoding="utf-8")

    assert load_index(tmp_path, "silhouettes", "movie")["status"] == "missing"
    result = rebuild_index(tmp_path, "silhouettes", "movie")
    assert result["count"] == 1

    loaded = load_index(tmp_path, "silhouettes", "movie")
    assert loaded["status"] == "ready"
    assert loaded["count"] == 1
    assert "items" not in loaded
    assert query_page(tmp_path, "silhouettes", "movie")["records"][0]["path"] == metadata_path

    invalidate_index(tmp_path, "silhouettes", "movie")
    stale = load_index(tmp_path, "silhouettes", "movie")
    assert stale["status"] == "stale"
    assert stale["usable"] is True
    assert stale["count"] == 1
    assert query_field_counts(tmp_path, "silhouettes", "movie") == {
        "status": "stale",
        "count": 1,
        "fields": [{"field": "animals", "count": 1}],
    }
    assert query_page(tmp_path, "silhouettes", "movie")["records"][0]["path"] == metadata_path




def test_rebuild_denormalizes_canonical_annotation_shot_types_without_catalog_writes(tmp_path):
    _media_id, shot_ids, source_paths = _write_typed_annotation_fixture(tmp_path)
    source_before = {path: path.read_text(encoding="utf-8") for path in source_paths}

    result = rebuild_index(tmp_path, "silhouettes", "movie")

    assert result["shot_type_lookup"] == {
        "annotation_files_read": 1,
        "annotation_files_failed": 0,
        "annotation_entries_read": 6,
        "shot_types_indexed": 6,
    }
    assert {path: path.read_text(encoding="utf-8") for path in source_paths} == source_before

    all_records = query_page(tmp_path, "silhouettes", "movie", shot_type=ALL, limit=10)
    by_shot = {record["shot_id"]: record["shot_type"] for record in all_records["records"]}
    assert by_shot[shot_ids[0]] == "diegetic"
    assert by_shot[shot_ids[3]] == UNTYPED_SHOT_TYPE
    assert by_shot[shot_ids[4]] == UNTYPED_SHOT_TYPE
    assert by_shot[shot_ids[5]] == "untyped"

    diegetic = query_page(
        tmp_path, "silhouettes", "movie", shot_type="diegetic", limit=10,
    )
    assert {record["shot_id"] for record in diegetic["records"]} == {shot_ids[0], shot_ids[1]}
    assert {record["field"] for record in diegetic["records"]} == {"wearing", "objects"}

    diegetic_wearing = query_page(
        tmp_path, "silhouettes", "movie", shot_type="diegetic", field="wearing", limit=10,
    )
    graphics_objects = query_page(
        tmp_path, "silhouettes", "movie", shot_type="graphics", field="objects", limit=10,
    )
    assert [record["label"] for record in diegetic_wearing["records"]] == ["hat"]
    assert [record["label"] for record in graphics_objects["records"]] == ["title card"]

    untyped = query_page(
        tmp_path, "silhouettes", "movie", shot_type=UNTYPED_SHOT_TYPE, limit=10,
    )
    assert {record["shot_id"] for record in untyped["records"]} == {shot_ids[3], shot_ids[4]}

    facets = query_facets(tmp_path, "silhouettes", "movie", shot_type="diegetic")
    assert facets["fields"] == ["objects", "wearing"]
    assert facets["labels"] == [
        {"label": "hat", "count": 1},
        {"label": "lamp", "count": 1},
    ]
    counts = query_shot_type_counts(tmp_path, "silhouettes", "movie")
    assert counts["shot_types"] == [
        {"shot_type": UNTYPED_SHOT_TYPE, "count": 2},
        {"shot_type": "diegetic", "count": 2},
        {"shot_type": "graphics", "count": 1},
        {"shot_type": "untyped", "count": 1},
    ]


def test_generated_engraving_receives_shot_type_from_its_source_context(tmp_path):
    media_id, shot_ids, _source_paths = _write_typed_annotation_fixture(tmp_path)
    mode_dir = (
        tmp_path / "data" / "engravings" / "catalog" / "movie" / "Typed Film"
        / "hat" / "object_0001" / "isolated"
    )
    mode_dir.mkdir(parents=True)
    metadata_path = mode_dir / "engraving.json"
    metadata_path.write_text(json.dumps({
        "status": "generated",
        "silhouette": {
            "label": "hat",
            "field": "wearing",
            "media_type": "movie",
            "filename_stem": "Typed Film",
            "media_id": media_id,
            "shot_id": shot_ids[0],
        },
    }), encoding="utf-8")

    rebuild_index(tmp_path, "engravings", "movie")

    result = query_page(
        tmp_path, "engravings", "movie", shot_type="diegetic", field="wearing", limit=10,
    )
    assert [record["path"] for record in result["records"]] == [metadata_path]
    assert result["records"][0]["shot_type"] == "diegetic"


def test_rebuild_all_loads_shot_types_once_for_both_sources(tmp_path):
    _write_typed_annotation_fixture(tmp_path)
    with patch.object(annotate, "load_shot_type_lookup", wraps=annotate.load_shot_type_lookup) as lookup:
        results = illustration_index_mod.rebuild_all(tmp_path, "movie")

    assert lookup.call_count == 1
    assert results["silhouettes"]["shot_type_lookup"]["annotation_entries_read"] == 6
    assert results["engravings"]["shot_type_lookup"]["annotation_entries_read"] == 6


def test_engraving_index_contains_only_generated_records(tmp_path):
    mode_dir = tmp_path / "data" / "engravings" / "catalog" / "movie" / "film" / "horse" / "object_0001" / "isolated"
    mode_dir.mkdir(parents=True)
    raw_path = mode_dir / "raw.png"
    raw_path.write_bytes(b"png")
    metadata_path = mode_dir / "engraving.json"
    metadata_path.write_text(json.dumps({
        "status": "generated",
        "model": "test-model",
    }), encoding="utf-8")

    pending_dir = mode_dir.parent / "frame"
    pending_dir.mkdir()
    (pending_dir / "engraving.json").write_text(
        json.dumps({"status": "pending"}), encoding="utf-8"
    )

    result = rebuild_index(tmp_path, "engravings", "movie")
    assert result["count"] == 1
    loaded = load_index(tmp_path, "engravings", "movie")
    assert loaded["status"] == "ready"
    record = query_page(tmp_path, "engravings", "movie")["records"][0]
    assert record["path"] == metadata_path
    assert record["raw_png"] == raw_path
    assert record["model"] == "test-model"


def test_silhouette_field_counts_use_indexed_rows_and_deterministic_order(tmp_path):
    records = [
        {"filename_stem": "film", "field": "objects", "label": "hat"},
        {"filename_stem": "film", "field": "animals", "label": "horse"},
        {"filename_stem": "film", "field": "objects", "label": "lamp"},
        {"filename_stem": "film", "field": "humans", "label": "rider"},
        {"filename_stem": "film", "field": "animals", "label": "dog"},
    ]
    with patch("services.illustration_index._scan_silhouettes", return_value=records):
        rebuild_index(tmp_path, "silhouettes", "movie")

    assert query_field_counts(tmp_path, "silhouettes", "movie") == {
        "status": "ready",
        "count": 5,
        "fields": [
            {"field": "animals", "count": 2},
            {"field": "objects", "count": 2},
            {"field": "humans", "count": 1},
        ],
    }


def test_query_untyped_records_returns_only_synthetic_index_rows(tmp_path):
    records = [
        {"filename_stem": "film", "field": None, "label": "horse", "frame": 12},
        {"filename_stem": "film", "field": "animals", "label": "dog", "frame": 24},
    ]
    with patch("services.illustration_index._scan_silhouettes", return_value=records):
        rebuild_index(tmp_path, "silhouettes", "movie")

    result = query_untyped_records(tmp_path, "silhouettes", "movie")

    assert result["status"] == "ready"
    assert result["total"] == 1
    assert [record["frame"] for record in result["records"]] == [12]

    invalidate_index(tmp_path, "silhouettes", "movie")
    assert query_untyped_records(
        tmp_path, "silhouettes", "movie",
    )["status"] == "stale"


def test_engraving_field_counts_use_source_silhouette_provenance(tmp_path):
    def write_engraving(object_id, mode, field):
        mode_dir = (
            tmp_path / "data" / "engravings" / "catalog" / "movie"
            / "film" / "horse" / object_id / mode
        )
        mode_dir.mkdir(parents=True)
        (mode_dir / "raw.png").write_bytes(b"png")
        (mode_dir / "engraving.json").write_text(json.dumps({
            "schema_version": "2",
            "status": "generated",
            "mode": mode,
            "field": "must-not-override-source",
            "source": {
                "silhouette_json": (
                    f"data/silhouettes/catalog/movie/film/horse/{object_id}.json"
                ),
            },
            "silhouette": {"field": field, "label": "horse"},
        }), encoding="utf-8")

    write_engraving("object_0001", "isolated", "animals")
    write_engraving("object_0001", "frame", "animals")
    write_engraving("object_0002", "isolated", "objects")

    rebuild_index(tmp_path, "engravings", "movie")

    assert query_field_counts(tmp_path, "engravings", "movie") == {
        "status": "ready",
        "count": 3,
        "fields": [
            {"field": "animals", "count": 2},
            {"field": "objects", "count": 1},
        ],
    }


def test_field_counts_accept_a_valid_empty_index(tmp_path):
    with patch("services.illustration_index._scan_silhouettes", return_value=[]):
        rebuild_index(tmp_path, "silhouettes", "movie")

    assert query_field_counts(tmp_path, "silhouettes", "movie") == {
        "status": "ready", "count": 0, "fields": [],
    }


def test_silhouette_field_counts_use_synthetic_untyped_for_missing_field(tmp_path):
    with patch(
        "services.illustration_index._scan_silhouettes",
        return_value=[{"filename_stem": "film", "label": "horse"}],
    ):
        rebuild_index(tmp_path, "silhouettes", "movie")

    result = query_field_counts(tmp_path, "silhouettes", "movie")

    assert result == {
        "status": "ready",
        "count": 1,
        "fields": [{"field": "<untyped>", "count": 1, "synthetic": True}],
    }


def test_silhouette_field_counts_validate_the_active_browse_scope(tmp_path):
    records = [
        {
            "filename_stem": "film", "field": "objects", "label": "active object",
            "assignment": {"state": "active"},
        },
        {
            "filename_stem": "film", "field": "animals", "label": "active animal",
        },
        {
            "filename_stem": "film", "field": "objects", "label": "inactive object",
            "assignment": {"state": "inactive"},
        },
        {
            "filename_stem": "film", "field": "wearing", "label": "superseded coat",
            "assignment": {"state": "superseded"},
        },
    ]
    with patch("services.illustration_index._scan_silhouettes", return_value=records):
        rebuilt = rebuild_index(tmp_path, "silhouettes", "movie")

    assert rebuilt["count"] == 4  # Physical index rows retain lifecycle history.
    loaded = load_index(tmp_path, "silhouettes", "movie")
    assert loaded["status"] == "ready"
    assert loaded["usable"] is True
    assert loaded["count"] == 4
    assert query_field_counts(tmp_path, "silhouettes", "movie") == {
        "status": "ready",
        "count": 2,
        "fields": [
            {"field": "animals", "count": 1},
            {"field": "objects", "count": 1},
        ],
    }


def test_silhouette_field_counts_reject_invalid_active_field_within_query_scope(tmp_path):
    with patch(
        "services.illustration_index._scan_silhouettes",
        return_value=[{
            "filename_stem": "film", "field": "objects", "label": "horse",
            "assignment": {"state": "active"},
        }],
    ):
        rebuild_index(tmp_path, "silhouettes", "movie")

    with sqlite3.connect(index_path(tmp_path, "silhouettes", "movie")) as connection:
        connection.execute("UPDATE records SET field = '' WHERE assignment_state = 'active'")
        connection.commit()

    assert query_field_counts(tmp_path, "silhouettes", "movie") == {
        "status": "error", "count": 0, "fields": [],
    }


def test_engraving_field_counts_reject_missing_source_field(tmp_path):
    records = [{"filename_stem": "film", "label": "horse"}]
    with patch("services.illustration_index._scan_engravings", return_value=records):
        rebuild_index(tmp_path, "engravings", "movie")

    assert query_field_counts(tmp_path, "engravings", "movie") == {
        "status": "error", "count": 0, "fields": [],
    }


def test_schema_change_marks_index_stale(tmp_path):
    rebuild_index(tmp_path, "silhouettes", "movie")
    path = index_path(tmp_path, "silhouettes", "movie")
    import sqlite3
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE meta SET value = '-1' WHERE key = 'schema_version'")
        connection.commit()

    stale = load_index(tmp_path, "silhouettes", "movie")
    assert stale["status"] == "stale"
    assert stale["usable"] is False
    assert query_field_counts(tmp_path, "silhouettes", "movie") == {
        "status": "stale", "count": 0, "fields": [], "usable": False,
    }


def test_legacy_monolithic_index_requires_rebuild(tmp_path):
    legacy_path = (
        tmp_path / "data" / "indexes" / "illustration"
        / "movie-silhouettes.json"
    )
    legacy_path.parent.mkdir(parents=True)
    legacy_path.write_text("{}", encoding="utf-8")

    assert load_index(tmp_path, "silhouettes", "movie")["status"] == "stale"

    with patch("services.illustration_index._scan_silhouettes", return_value=[]):
        rebuild_index(tmp_path, "silhouettes", "movie")
    assert not legacy_path.exists()


def test_index_queries_facets_and_pages_without_materializing_catalog(tmp_path):
    records = [
        {
            "filename_stem": "Film {tmdb-12}",
            "field": "animals",
            "label": "horse",
        },
        {
            "filename_stem": "Film {tmdb-12}",
            "field": "objects",
            "label": "hat",
        },
    ]
    with patch("services.illustration_index._scan_silhouettes", return_value=records):
        rebuild_index(tmp_path, "silhouettes", "movie")

    path = index_path(tmp_path, "silhouettes", "movie")
    loaded = load_index(tmp_path, "silhouettes", "movie")
    facets = query_facets(tmp_path, "silhouettes", "movie")
    animals = query_page(
        tmp_path, "silhouettes", "movie", field="animals", limit=1
    )

    assert path.suffix == ".sqlite3"
    assert loaded["count"] == 2
    assert "items" not in loaded
    assert facets["titles"] == ["Film"]
    assert facets["fields"] == ["animals", "objects"]
    assert facets["labels"] == [
        {"label": "hat", "count": 1},
        {"label": "horse", "count": 1},
    ]
    assert animals["total"] == 1
    assert animals["records"][0]["label"] == "horse"


def test_index_facets_skip_unrequested_aggregations(tmp_path):
    records = [{
        "filename_stem": "Film {tmdb-12}",
        "field": "animals",
        "label": "horse",
    }]
    with patch("services.illustration_index._scan_silhouettes", return_value=records):
        rebuild_index(tmp_path, "silhouettes", "movie")

    facets = query_facets(
        tmp_path,
        "silhouettes",
        "movie",
        include_fields=False,
        include_letters=False,
        include_labels=False,
    )

    assert facets["titles"] == ["Film"]
    assert facets["fields"] == []
    assert facets["letters"] == []
    assert facets["labels"] == []


def test_index_pages_filter_exact_payload_fields_and_sort_direction(tmp_path):
    records = [
        {
            "path": tmp_path / "data" / "silhouettes" / "catalog" / "movie" / "film" / "gun" / "object_0001.json",
            "media_type": "movie",
            "media_id": "tmdb_1",
            "shot_id": "tmdb_1@f000001-f000010",
            "frame": 5,
            "filename_stem": "film",
            "field": "objects",
            "label": "gun",
            "confidence": 0.2,
            "mask_area": 20,
            "assignment": {"state": "active"},
        },
        {
            "path": tmp_path / "data" / "silhouettes" / "catalog" / "movie" / "film" / "gun" / "object_0002.json",
            "media_type": "movie",
            "media_id": "tmdb_1",
            "shot_id": "tmdb_1@f000001-f000010",
            "frame": 6,
            "filename_stem": "film",
            "field": "objects",
            "label": "gun",
            "confidence": 0.9,
            "mask_area": 90,
            "assignment": {"state": "active"},
        },
    ]
    with patch("services.illustration_index._scan_silhouettes", return_value=records):
        rebuild_index(tmp_path, "silhouettes", "movie")

    result = query_page(
        tmp_path,
        "silhouettes",
        "movie",
        media_id="tmdb_1",
        shot_id="tmdb_1@f000001-f000010",
        frame_index=6,
        record_path="data/silhouettes/catalog/movie/film/gun/object_0002.json",
        min_mask_area=50,
        min_confidence=0.5,
        sort_keys=["pixel_area"],
        descending=False,
        limit=10,
    )

    assert result["total"] == 1
    assert result["records"][0]["frame"] == 6
    assert result["records"][0]["path"].name == "object_0002.json"


def test_silhouette_facets_exclude_historical_titles(tmp_path):
    records = [
        {
            "filename_stem": "active-film",
            "field": "objects",
            "label": "gun",
            "assignment": {"state": "active"},
        },
        {
            "filename_stem": "historical-film",
            "field": "objects",
            "label": "gun",
            "assignment": {"state": "superseded"},
        },
    ]
    with patch("services.illustration_index._scan_silhouettes", return_value=records):
        rebuild_index(tmp_path, "silhouettes", "movie")

    facets = query_facets(tmp_path, "silhouettes", "movie")

    assert facets["titles"] == ["active-film"]


def test_silhouette_index_derives_object_id_and_engraved_first_sort(tmp_path):
    catalog = tmp_path / "data" / "silhouettes" / "catalog" / "movie" / "film" / "horse"
    catalog.mkdir(parents=True)
    for object_id in ("object_0001", "object_0002"):
        (catalog / f"{object_id}.json").write_text(json.dumps({
            "media_type": "movie", "filename_stem": "film",
            "label": "horse", "field": "animals",
        }), encoding="utf-8")
    engraving = (
        tmp_path / "data" / "engravings" / "catalog" / "movie" / "film"
        / "horse" / "object_0002" / "isolated"
    )
    engraving.mkdir(parents=True)
    (engraving / "engraving.json").write_text(
        json.dumps({"status": "generated"}), encoding="utf-8"
    )

    rebuild_index(tmp_path, "silhouettes", "movie")
    result = query_page(
        tmp_path, "silhouettes", "movie", sort_keys=["engraved_first"]
    )

    assert [Path(record["path"]).stem for record in result["records"]] == [
        "object_0002", "object_0001"
    ]


def test_record_path_invalidation_infers_project_and_media_type(tmp_path):
    rebuild_index(tmp_path, "silhouettes", "gameplay")
    record_path = (
        tmp_path / "data" / "silhouettes" / "catalog" / "gameplay"
        / "film" / "horse" / "object_0001.json"
    )

    assert invalidate_for_record(record_path, "silhouettes") is True
    assert load_index(tmp_path, "silhouettes", "gameplay")["status"] == "stale"


def test_cli_illustration_index_rebuilds_both_sources(tmp_path, capsys):
    results = {
        "silhouettes": {"status": "ready", "count": 7},
        "engravings": {"status": "ready", "count": 3},
    }
    with (
        patch.object(cli.prefs, "get", return_value=str(tmp_path)),
        patch("services.illustration_index.rebuild_all", return_value=results) as rebuild,
    ):
        cli._index_illustration(Namespace(media="gameplay"))

    rebuild.assert_called_once_with(str(tmp_path), "gameplay")
    assert capsys.readouterr().out.splitlines() == [
        "Silhouettes: 7 indexed",
        "Engravings: 3 indexed",
    ]


def test_parser_exposes_illustration_index_command():
    args = cli.build_parser().parse_args(["index", "illustration", "--media", "gameplay"])
    assert args.index_subcommand == "illustration"
    assert args.media == "gameplay"
    assert args.kind == "both"


@pytest.mark.parametrize("kind", ["silhouettes", "engravings"])
@pytest.mark.parametrize("media, expected_media", [
    ("movie", ["movie"]), ("gameplay", ["gameplay"]), ("both", ["movie", "gameplay"]),
])
def test_cli_illustration_rebuild_is_family_and_media_scoped(tmp_path, kind, media, expected_media):
    args = cli.build_parser().parse_args([
        "index", "illustration", "--media", media, "--kind", kind,
        "--resource-registry", "selected.sqlite3",
    ])
    with (
        patch.object(cli.prefs, "get", return_value=str(tmp_path)),
        patch.object(illustration_index_mod, "rebuild_all") as both,
        patch.object(illustration_index_mod, "rebuild_index", return_value={"status": "ready", "count": 2}) as selected,
    ):
        args.func(args)
    both.assert_not_called()
    assert selected.call_args_list == [
        call(str(tmp_path), kind, scope, registry="selected.sqlite3") for scope in expected_media
    ]


def test_cli_illustration_selected_failure_is_reported(tmp_path, capsys):
    with (
        patch.object(cli.prefs, "get", return_value=str(tmp_path)),
        patch.object(illustration_index_mod, "rebuild_index", return_value={"status": "stale", "count": 0}),
        pytest.raises(SystemExit) as failure,
    ):
        cli._index_illustration(Namespace(media="movie", kind="silhouettes"))
    assert failure.value.code == 1
    assert "silhouettes: index changed while rebuilding" in capsys.readouterr().err


def test_cli_illustration_invalid_kind_shows_contextual_help(capsys):
    with pytest.raises(SystemExit) as failure:
        cli.build_parser().parse_args(["index", "illustration", "--kind", "frames"])
    assert failure.value.code == 2
    error = capsys.readouterr().err
    assert "--kind {silhouettes,engravings,both}" in error
    assert "--media" in error


def test_cli_illustration_index_rebuilds_both_media_types(tmp_path, capsys):
    results = {
        "silhouettes": {"status": "ready", "count": 7},
        "engravings": {"status": "ready", "count": 3},
    }
    with (
        patch.object(cli.prefs, "get", return_value=str(tmp_path)),
        patch("services.illustration_index.rebuild_all", return_value=results) as rebuild,
    ):
        cli._index_illustration(Namespace(media="both"))

    assert rebuild.call_args_list == [
        call(str(tmp_path), "movie"),
        call(str(tmp_path), "gameplay"),
    ]
    assert capsys.readouterr().out.splitlines() == [
        "Movie Silhouettes: 7 indexed",
        "Movie Engravings: 3 indexed",
        "Gameplay Silhouettes: 7 indexed",
        "Gameplay Engravings: 3 indexed",
    ]


def test_parser_accepts_both_for_illustration_index():
    args = cli.build_parser().parse_args([
        "index", "illustration", "--media", "both",
    ])

    assert args.media == "both"


def test_all_media_page_merges_only_the_requested_sorted_prefix(tmp_path, monkeypatch):
    records_by_media = {
        "movie": [
            {"filename_stem": "movie", "field": "objects", "label": "movie-high", "confidence": 0.9},
            {"filename_stem": "movie", "field": "objects", "label": "movie-mid", "confidence": 0.6},
            {"filename_stem": "movie", "field": "objects", "label": "movie-low", "confidence": 0.1},
        ],
        "gameplay": [
            {"filename_stem": "gameplay", "field": "objects", "label": "game-high", "confidence": 0.8},
            {"filename_stem": "gameplay", "field": "objects", "label": "game-mid", "confidence": 0.5},
            {"filename_stem": "gameplay", "field": "objects", "label": "game-low", "confidence": 0.2},
        ],
    }
    monkeypatch.setattr(
        illustration_index_mod,
        "_scan_silhouettes",
        lambda _project, media_type: records_by_media[media_type],
    )
    rebuild_index(tmp_path, "silhouettes", "movie")
    rebuild_index(tmp_path, "silhouettes", "gameplay")

    concrete_calls = []
    real_query_page = illustration_index_mod.query_page

    def spy_query_page(project_path, source, media_type, **kwargs):
        if media_type != ALL_MEDIA:
            concrete_calls.append((media_type, kwargs.get("offset"), kwargs.get("limit")))
        return real_query_page(project_path, source, media_type, **kwargs)

    monkeypatch.setattr(illustration_index_mod, "query_page", spy_query_page)
    result = illustration_index_mod._query_page_all_media(
        tmp_path,
        "silhouettes",
        sort_keys=["confidence"],
        offset=1,
        limit=3,
    )

    assert result["total"] == 6
    assert [record["label"] for record in result["records"]] == [
        "game-high", "movie-mid", "game-mid",
    ]
    assert concrete_calls == [("movie", 0, 4), ("gameplay", 0, 4)]


def test_parser_exposes_vocabulary_family_selection():
    args = cli.build_parser().parse_args([
        "index", "vocabulary", "--media", "gameplay", "--family", "derived",
    ])

    assert args.family == "derived"