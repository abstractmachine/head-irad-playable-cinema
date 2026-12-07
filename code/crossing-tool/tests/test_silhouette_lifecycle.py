"""Permanent assignment semantics, independent from retired recheck workflows."""

import pytest
import hashlib
import json
import sqlite3

from test_resource_storage import writable
from data.resource_storage import ResourceStore
from services.resource_publication import publish_resource
from services.resource_resolution import indexed_publications, resolve_silhouette
from services.silhouette_catalog import assignment_is_active, assignment_state_for_record


@pytest.mark.parametrize("assignment, expected", [
    (None, "active"),
    ({"state": "active"}, "active"),
    ({"state": "inactive"}, "inactive"),
    ({"state": "superseded"}, "superseded"),
    ({"state": "unknown"}, "inactive"),
])
def test_assignment_state_does_not_depend_on_remediation(assignment, expected):
    record = {} if assignment is None else {"assignment": assignment}
    assert assignment_state_for_record(record) == expected
    assert assignment_is_active(record) == (expected == "active")


@pytest.mark.parametrize("state", ["inactive", "superseded"])
def test_canonical_assignment_edit_preserves_assets_and_history(writable, state):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    original_image = current["image"].read_bytes()
    assignment = {"state": state, "reason": "curated"}
    publish_resource(
        project, registry, instance, "silhouettes",
        {**current["record"], "assignment": assignment}, current["image"],
        expected_revision=current["revision"], approved=True, _assignment_only=True,
    )
    with pytest.raises(ValueError, match="active"):
        resolve_silhouette(project, instance, registry=registry)
    retained = resolve_silhouette(project, instance, registry=registry, active_only=False)
    assert retained["record"]["assignment"] == assignment
    assert retained["image"].read_bytes() == original_image
    records = indexed_publications(project, "silhouettes", "movie", registry=registry)
    assert len(records) == 1 and records[0]["instance_id"] == instance
    assert records[0]["assignment"] == assignment


@pytest.mark.parametrize("state", ["inactive", "superseded"])
def test_recorded_assignment_overlay_remains_authoritative_without_recheck(writable, state):
    project, registry, instance, content, image = writable
    publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
    current = resolve_silhouette(project, instance, registry=registry)
    original = current["metadata"].read_bytes()
    assignment = {"state": state, "reason": "accepted-existing-decision"}
    operation_id = "graph-accepted-" + hashlib.sha256((instance + "silhouettes").encode()).hexdigest()
    with ResourceStore(project, registry, approved=True).transaction() as database:
        row = dict(database.execute("SELECT * FROM resource_locations WHERE instance_id=?", (instance,)).fetchone())
        details = {**{key: row[key] for key in ("record_path", "image_path", "record_sha256", "image_sha256")},
                   "expected_revision": row["revision"] - 1, "assignment": assignment}
        database.execute("INSERT INTO meta VALUES('historical_import_operation','accepted')")
        database.execute("INSERT INTO publication_operations VALUES(?,?,?,?,?,?)",
                         (operation_id, instance, "silhouettes", "", "finished", json.dumps(details)))
    before = registry.read_bytes()
    assert resolve_silhouette(project, instance, registry=registry, active_only=False)["record"]["assignment"] == assignment
    with pytest.raises(ValueError, match="active"):
        resolve_silhouette(project, instance, registry=registry)
    assert current["metadata"].read_bytes() == original
    assert registry.read_bytes() == before


def test_recorded_exclusion_still_prevents_publication(writable):
    project, registry, instance, content, image = writable
    with sqlite3.connect(registry) as database:
        database.execute("INSERT INTO publication_operations VALUES(?,?,?,?,?,?)",
                         ("accepted-exclusion", instance, "historical-exclusion", "", "finished", "{}"))
    with pytest.raises(ValueError, match="excluded"):
        publish_resource(project, registry, instance, "silhouettes", content, image, approved=True)
