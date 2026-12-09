"""Lifecycle tooling for canonical engraving Illustrations.

Covers the operations that were missing once engravings became a real
Illustration source: enumerate them, plan a reference-aware removal, execute
that plan, and audit integrity.

Three rules shape this module:

- **Plans are read-only.** Execution uses the existing publication journal and CAS.
- **Unknown state is conservative.**  Anything that cannot be classified is
  reported as ``blocking`` and suppresses deletion rather than being assumed
  safe.
- **Plans never edit indexes.** Committed removal updates only affected
  engraving relationships; silhouette indexes retain explicit invalidation.
"""

from __future__ import annotations

import json
from pathlib import Path

from services.illustration_index import MEDIA_TYPES
from tool.project_access import project_operation

OK = "ok"
WARNING = "warning"
REPAIRABLE = "repairable"
BLOCKING = "blocking"


def _project(project_path: str | Path) -> Path:
    return Path(project_path)




# ---------------------------------------------------------------------------
# Enumeration
# ---------------------------------------------------------------------------

def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None




@project_operation
def scan_engravings(project_path: str | Path, *, media_type: str | None=None, backend: str | None=None, review_state: str | None=None, label: str | None=None, title: str | None=None, status: str | None=None, mode: str | None=None, registry=None) -> list[dict]:
    """Enumerate registered engravings independently of the browse index."""
    if not registry:
        raise ValueError('Engraving discovery requires a canonical registry')
    project = _project(project_path)
    media_types = (media_type,) if media_type else MEDIA_TYPES
    found: list[dict] = []
    for current in media_types:
        from services.resource_resolution import indexed_publications
        for record in indexed_publications(project, 'engravings', current, registry=registry):
            entry = {'media_type': current, 'engraving_json': record['path'], 'mode_dir': record['path'].parent, 'mode': record['mode'], 'instance_id': record['instance_id'], 'object_id': record['instance_id'], 'label': record['label'], 'title': record.get('filename_stem', ''), 'status': record.get('status'), 'review_state': record.get('review_state'), 'backend': (record.get('generation') or {}).get('service'), 'output_png': record['output_png'], 'source_instance_id': record.get('source_instance_id'), 'field': record['field'], 'shot_id': record['shot_id'], 'metadata': record, 'resource_registry': registry, 'location_revision': record['location_revision'], 'unreadable': False}
            if any((value and entry[key] != value for key, value in (('backend', backend), ('mode', mode), ('review_state', review_state), ('label', label), ('status', status)))):
                continue
            if title and title.lower() not in entry['title'].lower():
                continue
            found.append(entry)
    return found


def provenance_dirs_for(entry: dict) -> list[Path]:
    """Registered generation runs have independent lifecycle ownership."""
    if not entry.get("resource_registry"):
        raise ValueError("Engraving lifecycle requires a registered publication")
    return []




# ---------------------------------------------------------------------------
# Book reference analysis
# ---------------------------------------------------------------------------

_LAYER_REF_KEYS = ("source", "output_png", "preprocessing_path")


def book_references(project_path: str | Path) -> dict:
    """Classify every image reference held by every book on disk.

    Books normally copy images into their own directory and store a relative
    path, which makes them self-contained and immune to catalog deletion.  An
    absolute reference that points back into the project is a genuine
    dependency and is reported separately.
    """
    project = _project(project_path)
    books_root = project / "outputs" / "books"

    result = {
        "books": [],
        "self_contained": [],
        "external_references": [],
        "missing_references": [],
    }
    if not books_root.is_dir():
        return result

    for book_dir in sorted(p for p in books_root.iterdir() if p.is_dir()):
        layers_path = book_dir / "layers.json"
        layers = _read_json(layers_path) if layers_path.is_file() else None
        slug = book_dir.name
        result["books"].append(slug)
        if not isinstance(layers, list):
            continue

        for layer in layers:
            if not isinstance(layer, dict):
                continue
            for key in _LAYER_REF_KEYS:
                raw = layer.get(key)
                if not isinstance(raw, str) or not raw:
                    continue
                reference = {
                    "book": slug,
                    "layer_id": layer.get("id"),
                    "key": key,
                    "value": raw,
                }
                candidate = Path(raw)
                if candidate.is_absolute() or ".." in Path(raw).parts:
                    reference["resolved"] = str(candidate)
                    reference["exists"] = candidate.exists()
                    result["external_references"].append(reference)
                    continue

                resolved = book_dir / raw
                reference["resolved"] = str(resolved)
                reference["exists"] = resolved.exists()
                if resolved.exists():
                    result["self_contained"].append(reference)
                else:
                    result["missing_references"].append(reference)
    return result


def book_dependencies_for(project_path: str | Path, targets: list[Path]) -> list[dict]:
    """Return book references that resolve to any of *targets*."""
    # Books have no reverse-reference index; read manifests, never image payloads.
    wanted = {str(Path(t).resolve()) for t in targets if t}
    hits = []
    root = _project(project_path) / "outputs/books"
    if not wanted or not root.exists():
        return hits
    for directory in sorted(path for path in root.iterdir() if path.is_dir()):
        manifest = directory / "layers.json"
        if not manifest.exists():
            continue
        layers = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(layers, list):
            raise ValueError(f"Invalid Book layer manifest: {manifest}")
        for layer in layers:
            if not isinstance(layer, dict):
                raise ValueError(f"Invalid Book layer in {manifest}")
            for key in _LAYER_REF_KEYS:
                value = layer.get(key)
                if isinstance(value, str) and value:
                    path = Path(value)
                    if str((path if path.is_absolute() else directory / path).resolve()) in wanted:
                        hits.append({"book": directory.name, "layer_id": layer.get("id"), "key": key, "value": value})
    return hits


@project_operation
def plan_resource_removal(project_path, selections, *, registry=None, include_engravings=False, filters=None):
    """Plan exact identity/kind/mode selections without browsing unrelated resources."""
    import sqlite3
    from data import resource_locations as locations
    from data.resource_storage import registry_lock

    if not selections:
        raise ValueError("Removal requires an explicit resource selection")
    project = Path(project_path).resolve()
    resources = {}
    blocking = []
    with registry_lock(project, registry), sqlite3.connect(locations.project_file(project, registry).as_uri() + "?mode=ro", uri=True) as database:
        database.row_factory = sqlite3.Row
        for selection in selections:
            instance, kind, mode = selection["instance_id"], selection["kind"], selection["mode"]
            if kind not in ("silhouettes", "engravings") or (mode not in ("",) if kind == "silhouettes" else mode not in (None, "frame", "isolated")):
                raise ValueError("Invalid removal kind/mode")
            binding = locations.registered_instance(project, registry, instance)
            rows = [row for row in binding["locations"] if row["kind"] == kind and (mode is None or row["mode"] == mode)]
            if not rows:
                raise ValueError("Selected publication is missing or already removed")
            dependent = [row for row in binding["locations"] if row["kind"] == "engravings"] if kind == "silhouettes" else []
            if dependent and not include_engravings:
                blocking.append(f"{instance}: dependent engravings require --include-engravings")
            for row in rows + (dependent if include_engravings else []):
                current = locations.current_location(project, binding, row["kind"], row["mode"])
                if current is None:
                    raise ValueError("Missing current publication")
                record = current["record"]
                attributes = {"media_type": binding["media_type"], "label": row["label"],
                              "backend": (record.get("generation") or {}).get("service"),
                              "review_state": record.get("review_state"), "status": record.get("status")}
                if filters and (any(value is not None and attributes[key] != value for key, value in filters.items() if key != "title")
                                or filters.get("title") and filters["title"].lower() not in record.get("filename_stem", "").lower()):
                    continue
                resources[(instance, row["kind"], row["mode"])] = {
                    **row, "media_type": binding["media_type"], "instance_id": instance,
                }
            if database.execute("SELECT 1 FROM publication_operations WHERE instance_id=? AND state NOT IN ('finished','rolled_back')", (instance,)).fetchone():
                blocking.append(f"{instance}: pending publication requires recovery")
            if any(run["state"] in ("reserved", "prepared") and (kind == "silhouettes" or mode is None or run["mode"] == mode) for run in binding.get("runs", [])):
                blocking.append(f"{instance}: pending generation attempt requires completion or abandonment")
    values = list(resources.values())
    images = [project / row["image_path"] for row in values]
    metadata = [project / row["record_path"] for row in values]
    hits = book_dependencies_for(project, images + metadata)
    blocking.extend(f"Book {hit['book']} layer {hit['layer_id']} directly references {hit['value']}" for hit in hits)
    return {"project": str(project), "registry": str(Path(registry) if Path(registry).is_absolute() else project / registry),
            "resources": values, "selected": len(values), "media_types": sorted({row["media_type"] for row in values}),
            "canonical_assets": images, "metadata_files": metadata, "book_dependencies": hits,
            "blocking": blocking, "safe": not blocking, "warnings": [], "include_provenance": False,
            "provenance_roots": [], "provenance_files": [],
            "execution_supported": True, "execution_limitation": None}


def resume_removal(project_path, registry, operation_id, *, approved=False, action="complete", interrupt=None):
    """Resume a forward-only deletion using the existing publication operation states."""
    import os
    from data import resource_locations as locations
    from data.resource_storage import ResourceStore, digest, relative_path, sync_directory
    from services.illustration_index import invalidate_index, update_engraving_index

    store = ResourceStore(project_path, registry, approved=approved)
    with store.transaction() as database:
        operation = database.execute("SELECT * FROM publication_operations WHERE operation_id=? AND kind='resource-removal'", (operation_id,)).fetchone()
        if operation is None:
            raise ValueError("Unknown resource removal operation")
        state = operation["state"]
        details = json.loads(operation["details"])
        if action == "rollback":
            if state not in ("prepared", "rolled_back"):
                raise ValueError("Removal after installation begins must be completed, not rolled back")
            database.execute("UPDATE publication_operations SET state='rolled_back' WHERE operation_id=?", (operation_id,))
            return {"operation_id": operation_id, "state": "rolled_back"}
        if action != "complete" or state == "rolled_back":
            raise ValueError("Invalid removal recovery action/state")
        if state == "finished":
            return {"operation_id": operation_id, "state": "finished"}
        rows = details["resources"]
        if state != "committed":
            targets = []
            for expected in rows:
                row = database.execute("SELECT * FROM resource_locations WHERE instance_id=? AND kind=? AND mode=?",
                                       (operation["instance_id"], expected["kind"], expected["mode"])).fetchone()
                if row is None or any(row[key] != expected[key] for key in row.keys()):
                    raise ValueError("Removal revision/location conflict")
                for path_key, hash_key in (("record_path", "record_sha256"), ("image_path", "image_sha256")):
                    path = store.project / expected[path_key]
                    relative_path(store.project, path)
                    if os.path.lexists(path):
                        if digest(locations.project_file(store.project, path)) != expected[hash_key]:
                            raise ValueError("Removal target changed after approval")
                    elif state == "prepared":
                        raise ValueError("Removal target missing before installation")
                    targets.append(path)
            if state == "prepared":
                hits = book_dependencies_for(store.project, targets)
                if hits:
                    raise ValueError("Book dependencies changed after removal approval")
            database.execute("UPDATE publication_operations SET state='installing' WHERE operation_id=?", (operation_id,))
            database.commit()
            if interrupt:
                interrupt("installing")
            for index, path in enumerate(targets):
                path.unlink(missing_ok=True)
                sync_directory(path.parent)
                if interrupt:
                    interrupt(f"file-{index}-removed")
            if interrupt:
                interrupt("before-commit")
            for row in rows:
                database.execute("DELETE FROM resource_locations WHERE instance_id=? AND kind=? AND mode=?",
                                 (operation["instance_id"], row["kind"], row["mode"]))
            if any(row["kind"] == "silhouettes" for row in rows):
                database.execute("UPDATE instances SET registration_state='retired' WHERE instance_id=?", (operation["instance_id"],))
            database.execute("UPDATE publication_operations SET state='committed' WHERE operation_id=?", (operation_id,))
            database.commit()
            if interrupt:
                interrupt("committed")
        for kind, media_type in sorted({(row["kind"], row["media_type"]) for row in rows}):
            if kind == "engravings":
                update_engraving_index(store.project, media_type, operation["instance_id"], registry=store.registry)
            else:
                invalidate_index(store.project, kind, media_type)
        if interrupt:
            interrupt("invalidated")
        database.execute("UPDATE publication_operations SET state='finished' WHERE operation_id=?", (operation_id,))
    return {"operation_id": operation_id, "state": "finished"}


# ---------------------------------------------------------------------------
# Removal planning
# ---------------------------------------------------------------------------

def plan_removal(project_path, entries, *, include_provenance=False):
    """Adapt existing engraving selections to shared exact-resource removal."""
    if not entries:
        return {"safe": True, "resources": [], "registered_entries": []}
    registries = {str(entry["resource_registry"]) for entry in entries}
    if len(registries) != 1:
        raise ValueError("Removal selections must share one registry")
    plan = plan_resource_removal(project_path, [
        {"instance_id": entry["instance_id"], "kind": "engravings", "mode": entry["mode"]}
        for entry in entries
    ], registry=registries.pop())
    for entry in entries:
        row = next(row for row in plan["resources"] if
                   row["instance_id"] == entry["instance_id"] and row["mode"] == entry["mode"])
        if (row["revision"] != entry["location_revision"]
                or Path(plan["project"]) / row["record_path"] != entry["engraving_json"]
                or Path(plan["project"]) / row["image_path"] != entry["output_png"]):
            raise ValueError("Registered engraving removal selection is stale")
    if include_provenance:
        plan["blocking"].append("Immutable registered generation evidence is retained")
        plan["safe"] = False
    plan["registered_entries"] = entries
    return plan




def apply_removal(project_path, plan, *, force=False, approved=False, interrupt=None):
    """Execute a revalidated plan; blockers cannot be bypassed by force."""
    from uuid import uuid4
    from data.resource_storage import ResourceStore

    if not plan.get("resources"):
        if any(plan.get(key) for key in ("canonical_assets", "metadata_files")):
            raise ValueError("Removal requires exact registered resources")
        return {"removed_files": 0, "removed_dirs": 0, "errors": [], "invalidated": []}
    if not plan["safe"]:
        raise ValueError("Removal blocked: " + "; ".join(plan["blocking"]))
    store = ResourceStore(project_path, plan["registry"], approved=approved)
    if str(store.project) != plan["project"]:
        raise ValueError("Removal plan belongs to another project")
    operation_ids = []
    groups = {}
    for row in plan["resources"]:
        groups.setdefault(row["instance_id"], []).append(row)
    for instance_id, rows in groups.items():
        with store.transaction() as database:
            fresh = plan_resource_removal(store.project, [
                {"instance_id": instance_id, "kind": row["kind"], "mode": row["mode"]}
                for row in rows
            ], registry=store.registry, include_engravings=any(row["kind"] == "silhouettes" for row in rows))
            if not fresh["safe"] or fresh["resources"] != rows:
                raise ValueError("Removal selection or dependencies changed after planning")
            database.execute("BEGIN IMMEDIATE")
            store.enable_removal(database)
            operation_id = uuid4().hex
            database.execute("INSERT INTO publication_operations VALUES(?,?,?,?,?,?)",
                             (operation_id, instance_id, "resource-removal", "", "prepared",
                              json.dumps({"resources": rows})))
            database.commit()
            try:
                if interrupt:
                    interrupt("prepared")
                resume_removal(store.project, store.registry, operation_id, approved=True, interrupt=interrupt)
            except (OSError, ValueError, KeyboardInterrupt) as error:
                error.add_note(f"Removal operation {operation_id}; resume through publication recovery or --resume {operation_id} --apply --approved-resource-edit")
                raise
        operation_ids.append(operation_id)
    return {"operation_ids": operation_ids, "removed_files": 2 * len(plan["resources"]),
            "removed_dirs": 0, "errors": [],
            "invalidated": sorted({row["kind"] + ":" + row["media_type"] for row in plan["resources"]})}


# ---------------------------------------------------------------------------
# Doctor
# ---------------------------------------------------------------------------

def _finding(severity: str, check: str, message: str, **extra) -> dict:
    return {"severity": severity, "check": check, "message": message, **extra}


def _classify_source_path(project: Path, raw) -> dict:
    """Return portability facts about one stored source path.

    Reports facts only — absoluteness, resolution, existence — and never
    guesses what a broken path should have been.
    """
    if raw is None:
        return {"present": False}
    if not isinstance(raw, str) or not raw.strip():
        return {"present": True, "malformed": True, "value": raw}

    candidate = Path(raw)
    absolute = candidate.is_absolute()
    resolved = candidate if absolute else project / candidate
    return {
        "present": True,
        "malformed": False,
        "value": raw,
        "absolute": absolute,
        "resolved": str(resolved),
        "exists": resolved.exists(),
    }


def _check_source_paths(project: Path, entry: dict, findings: list[dict]) -> None:
    """Audit every stored source path on one engraving record.

    Applies to every status.  A ``pending`` record has no generated output yet —
    that absence is expected and never reported — but its stored inputs must
    still resolve, otherwise the record is silently unusable.
    """
    source = entry["metadata"].get("source") or {}
    identity = f"{entry['title']} / {entry['label']} / {entry['object_id']} / {entry['mode']}"

    for key in ("silhouette_json", "silhouette_png", "source_frame"):
        facts = _classify_source_path(project, source.get(key))
        if not facts.get("present"):
            continue
        if facts.get("malformed"):
            findings.append(_finding(
                BLOCKING, "malformed_source_path",
                f"[{entry['status']}] {identity}: {key} is not a usable path "
                f"({facts.get('value')!r})",
            ))
            continue
        if facts["exists"]:
            continue

        check = "stale_absolute_source_path" if facts["absolute"] else "missing_source_path"
        findings.append(_finding(
            WARNING, check,
            f"[{entry['status']}] {identity}: {key} "
            f"({'absolute' if facts['absolute'] else 'relative'}) does not exist: "
            f"{facts['value']}",
            status=entry["status"],
            key=key,
            absolute=facts["absolute"],
            path=facts["value"],
        ))


def doctor(project_path: str | Path, *, media_type: str | None = None, registry=None) -> dict:
    """Audit engraving/Illustration integrity and return structured findings."""
    from services.illustration_index import load_index, query_records

    project = _project(project_path)
    media_types = (media_type,) if media_type else MEDIA_TYPES
    findings: list[dict] = []

    entries = scan_engravings(project, media_type=media_type, **({"registry": registry} if registry is not None else {}))
    readable = [e for e in entries if not e.get("unreadable")]

    for entry in entries:
        if entry.get("unreadable"):
            findings.append(_finding(
                BLOCKING, "unreadable_metadata",
                f"engraving.json cannot be parsed: {entry['engraving_json']}",
            ))

    # Duplicate canonical identities.
    seen: dict[tuple, Path] = {}
    for entry in readable:
        identity = (entry["media_type"], entry["title"], entry["label"],
                    entry["object_id"], entry["mode"])
        if identity in seen:
            findings.append(_finding(
                BLOCKING, "duplicate_illustration",
                f"two engraving.json files claim identity {identity}",
                first=str(seen[identity]), second=str(entry["engraving_json"]),
            ))
        else:
            seen[identity] = entry["engraving_json"]

    # Canonical asset present?  Provenance coherent?
    for entry in readable:
        # Stored inputs are audited for every status; a pending record with an
        # unresolvable source frame is a real portability problem even though
        # its missing output is entirely expected.
        _check_source_paths(project, entry, findings)

        if entry["status"] != "generated":
            continue
        output = entry.get("output_png")
        if not output or not Path(output).is_file():
            findings.append(_finding(
                REPAIRABLE, "missing_canonical_asset",
                f"indexed engraving has no canonical PNG: {entry['engraving_json']}",
            ))

        provenance = entry["metadata"].get("provenance") or {}
        run_json = provenance.get("run_json")
        if entry["backend"] and entry["backend"] != "openai":
            if not run_json:
                findings.append(_finding(
                    WARNING, "missing_provenance",
                    f"locally generated engraving has no provenance run_json: "
                    f"{entry['engraving_json']}",
                ))
            else:
                candidate = Path(run_json)
                if not candidate.is_absolute():
                    candidate = project / candidate
                if not candidate.is_file():
                    findings.append(_finding(
                        WARNING, "provenance_missing_run",
                        f"provenance run_json is missing: {run_json}",
                    ))

    # Index agreement.
    for current in media_types:
        status = load_index(project, "engravings", current)
        if status.get("status") == "stale":
            findings.append(_finding(
                REPAIRABLE, "stale_index",
                f"{current} engraving index is stale; run: crossing index illustration",
            ))
            continue
        if not status.get("usable"):
            findings.append(_finding(
                REPAIRABLE, "missing_index",
                f"{current} engraving index is {status.get('status')}; "
                f"run: crossing index illustration",
            ))
            continue

        indexed = query_records(project, "engravings", current)
        indexed_ids = {
            (r.get("filename_stem"), r.get("label"), r.get("object_id"), r.get("mode"))
            for r in indexed
        }
        disk_ids = {
            (e["title"], e["label"], e["object_id"], e["mode"])
            for e in readable
            if e["media_type"] == current and e["status"] == "generated"
        }

        for identity in sorted(disk_ids - indexed_ids):
            findings.append(_finding(
                REPAIRABLE, "unindexed_asset",
                f"generated engraving is not in the {current} index: {identity}",
            ))
        for identity in sorted(indexed_ids - disk_ids):
            findings.append(_finding(
                REPAIRABLE, "stale_index_record",
                f"{current} index has a record with no generated engraving on disk: {identity}",
            ))

        for record in indexed:
            output = record.get("output_png")
            if output and not Path(output).is_file():
                findings.append(_finding(
                    REPAIRABLE, "indexed_missing_file",
                    f"{current} index record points at a missing file: {output}",
                ))

    # Book integrity.
    refs = book_references(project)
    for reference in refs["missing_references"]:
        findings.append(_finding(
            BLOCKING, "dangling_book_reference",
            f"book {reference['book']!r} layer {reference['layer_id']} references "
            f"missing {reference['value']!r}",
        ))
    for reference in refs["external_references"]:
        severity = BLOCKING if not reference.get("exists") else WARNING
        findings.append(_finding(
            severity, "external_book_reference",
            f"book {reference['book']!r} layer {reference['layer_id']} stores an "
            f"absolute {reference['key']} outside the book: {reference['value']!r}",
        ))

    counts = {level: 0 for level in (OK, WARNING, REPAIRABLE, BLOCKING)}
    for finding in findings:
        counts[finding["severity"]] += 1

    return {
        "engravings_on_disk": len(readable),
        "generated_on_disk": len([e for e in readable if e["status"] == "generated"]),
        "books": refs["books"],
        "findings": findings,
        "counts": counts,
        "status": OK if not findings else (
            BLOCKING if counts[BLOCKING] else
            (REPAIRABLE if counts[REPAIRABLE] else WARNING)
        ),
    }
