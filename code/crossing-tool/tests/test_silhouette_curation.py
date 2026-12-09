"""Canonical artistic selection commits, independent from lifecycle and review."""

import json
import unittest

import pytest

from data.resource_storage import ResourceStore
from services.resource_publication import publish_resource
from services.resource_resolution import resolve_silhouette, resolve_engraving, indexed_publications
from services.silhouette_curation import (
    HUMAN_BEST_FIELD, label_bucket, find_best_in_records, mark_best, unmark_best, set_human_best,
)
from test_resource_storage import writable, _engraving_draft


class TestLabelBucket(unittest.TestCase):
    def test_letter_uppercased(self):
        self.assertEqual(label_bucket("horse"), "H")

    def test_already_upper(self):
        self.assertEqual(label_bucket("Horse"), "H")

    def test_number_gives_hash(self):
        self.assertEqual(label_bucket("123"), "#")

    def test_special_char_gives_hash(self):
        self.assertEqual(label_bucket("_underscore"), "#")

    def test_empty_gives_hash(self):
        self.assertEqual(label_bucket(""), "#")

    def test_z(self):
        self.assertEqual(label_bucket("zebra"), "Z")

    def test_multi_word(self):
        self.assertEqual(label_bucket("fire tools"), "F")


class TestFindBestInRecords(unittest.TestCase):
    def test_returns_index_of_best(self):
        recs = [{}, {HUMAN_BEST_FIELD: True}, {}]
        self.assertEqual(find_best_in_records(recs), 1)

    def test_returns_minus_one_when_absent(self):
        recs = [{}, {}, {}]
        self.assertEqual(find_best_in_records(recs), -1)

    def test_returns_first_match(self):
        recs = [{HUMAN_BEST_FIELD: True}, {HUMAN_BEST_FIELD: True}]
        self.assertEqual(find_best_in_records(recs), 0)

    def test_empty_list(self):
        self.assertEqual(find_best_in_records([]), -1)


def test_best_round_trip_preserves_canonical_pixels_and_batch_selection(writable, monkeypatch):
    from services.engraving_batch import scan_best_silhouettes
    from services import illustration_index

    project, registry, instance, content, image = writable
    second = ResourceStore(project, registry, approved=True).register_extractions(
        [{**content, "registration_key": "2" * 64}])[0][1]
    for identity in (instance, second):
        publish_resource(project, registry, identity, "silhouettes",
                         {**content, "instance_id": identity}, image, approved=True)
    records = indexed_publications(project, "silhouettes", "movie", registry=registry)
    invalidations = []
    monkeypatch.setattr(illustration_index, "invalidate_index",
                        lambda _p, kind, media: invalidations.append((kind, media)))
    monkeypatch.setattr(illustration_index, "rebuild_index",
                        lambda *a, **k: pytest.fail("Selection rebuilt an index"))
    context = {"project_path": project, "approved": True}
    for record in records:
        assert mark_best(record, records, **context)
        current = resolve_silhouette(project, record["instance_id"], registry=registry)
        assert current["record"]["human_best"] is True
        assert current["image"].read_bytes() == image.read_bytes()
        assert current["revision"] == record["location_revision"] == 2
    assert len(scan_best_silhouettes(project)) == 2
    assert unmark_best(records[0], **context)
    current = resolve_silhouette(project, records[0]["instance_id"], registry=registry)
    assert "human_best" not in current["record"]
    assert current["record"].get("assignment") == content.get("assignment")
    assert current["image"].read_bytes() == image.read_bytes()
    assert current["revision"] == records[0]["location_revision"] == 3
    assert [item["meta"]["instance_id"] for item in scan_best_silhouettes(project)] == [second]
    assert invalidations == [("silhouettes", "movie")] * 3


def test_best_refuses_unapproved_or_stale_edits_without_mutating_record(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    record = indexed_publications(project, "silhouettes", "movie")[0]
    with pytest.raises(ValueError, match="approval"):
        mark_best(record, project_path=project)
    assert "human_best" not in record
    stale = dict(record)
    mark_best(record, project_path=project, approved=True)
    with pytest.raises(ValueError, match="revision"):
        mark_best(stale, project_path=project, approved=True)
    assert "human_best" not in stale
    assert resolve_silhouette(project, instance)["record"]["human_best"]


def test_selection_guard_refuses_other_metadata_changes(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    with pytest.raises(ValueError, match="Selection commit"):
        publish_resource(project, registry, instance, "silhouettes",
                         {**content, "human_best": True, "confidence": 0.1}, image,
                         expected_revision=1, approved=True, _selection_only=True)
    assert resolve_silhouette(project, instance)["record"] == content


def test_engraving_selection_is_not_review_or_source_best(writable):
    project, registry, instance, _, image = writable
    draft = _engraving_draft(writable)
    publish_resource(project, registry, instance, "engravings", draft, image, mode="frame", approved=True)
    record = indexed_publications(project, "engravings", "movie")[0]
    before = resolve_engraving(project, instance)["record"]
    mark_best(record, project_path=project, approved=True)
    selected = resolve_engraving(project, instance)
    assert selected["record"] == {**before, "human_best": True}
    assert selected["image"].read_bytes() == image.read_bytes()
    assert "human_best" not in resolve_silhouette(project, instance)["record"]
    unmark_best(record, project_path=project, approved=True)
    assert resolve_engraving(project, instance)["record"] == before
    revision = resolve_engraving(project, instance)["revision"]
    source = indexed_publications(project, "silhouettes", "movie")[0]
    mark_best(source, project_path=project, approved=True)
    assert resolve_engraving(project, instance)["revision"] == revision
    assert resolve_engraving(project, instance)["record"] == before


def test_best_rejects_an_unregistered_copy(writable):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    copy = project / "copy.json"
    copy.write_text(json.dumps(content))
    with pytest.raises(ValueError, match="exact committed"):
        set_human_best(copy, project_path=project, approved=True)


@pytest.mark.parametrize("stale", [False, True])
def test_best_filter_is_maintained_incrementally_without_collection_scan(writable, monkeypatch, stale):
    from services.illustration_index import rebuild_index, query_page, load_index
    from services import resource_resolution, illustration_index

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    record = indexed_publications(project, "silhouettes", "movie")[0]
    rebuild_index(project, "silhouettes", "movie")
    if stale:
        illustration_index.invalidate_index(project, "silhouettes", "movie")
    publications = resource_resolution.indexed_publications
    def exact_instance(*args, **kwargs):
        assert kwargs["instance_id"] == instance
        return publications(*args, **kwargs)

    monkeypatch.setattr(resource_resolution, "indexed_publications", exact_instance)
    monkeypatch.setattr(illustration_index, "rebuild_index",
                        lambda *a, **k: pytest.fail("Best edit rebuilt collection"))
    mark_best(record, project_path=project, approved=True)
    expected_status = "stale" if stale else "ready"
    assert load_index(project, "silhouettes", "movie")["status"] == expected_status
    selected = query_page(project, "silhouettes", "movie", human_best=True)
    assert selected["total"] == 1 and selected["records"][0]["human_best"]
    unmark_best(record, project_path=project, approved=True)
    assert load_index(project, "silhouettes", "movie")["status"] == expected_status
    assert query_page(project, "silhouettes", "movie", human_best=True)["total"] == 0


def test_best_index_failure_recovers_committed_selection_without_rebuild(writable, monkeypatch):
    from services import illustration_index
    from services.resource_publication import recover_publication
    from test_resource_storage import pending_id

    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    illustration_index.rebuild_index(project, "silhouettes", "movie")
    record = indexed_publications(project, "silhouettes", "movie")[0]
    def fail_index(*args):
        raise OSError("fixture selection index failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(illustration_index, "_insert_records", fail_index)
        with pytest.raises(OSError, match="fixture selection index failure"):
            mark_best(record, project_path=project, approved=True)
    operation = pending_id(registry)
    recover_publication(project, registry, operation, approved=True)
    assert resolve_silhouette(project, instance)["record"]["human_best"]
    result = illustration_index.query_page(project, "silhouettes", "movie", human_best=True)
    assert result["total"] == 1 and result["records"][0]["human_best"]
