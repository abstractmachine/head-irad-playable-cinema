"""Derived browse indexes for the Illustration visualizer.

Canonical silhouette and engraving sidecars remain the source of truth. These
compact indexes exist only to avoid reconstructing a browse catalog from many
small files on every visualizer launch.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from tool.project_access import project_operation


# Removed classification columns are not part of the required read schema.
INDEX_SCHEMA_VERSION = 7
SOURCES = ("silhouettes", "engravings")

# ---------------------------------------------------------------------------
# Explicit query-state vocabulary
# ---------------------------------------------------------------------------
# Three distinct states recur throughout the Illustration browse stack and
# must never be conflated:
#
#   UNINITIALIZED  a falsy media_type (None/"").  No index is loaded, no
#                  query is ever issued.  Purely a construction-time /
#                  fast-empty-browser state (see IllustrationBrowser.reload).
#   ALL_MEDIA      a real, truthy sentinel meaning "query every supported
#                  media type and merge the results".  This is a genuine
#                  cross-index query, never treated as "nothing selected".
#   <media type>   one concrete, real value from MEDIA_TYPES ("movie" or
#                  "gameplay") — a single-index query.
#
# ALL is the equivalent, pre-existing sentinel for the *other* filter
# dimensions (title/field/letter/label/mode/object_id): "no restriction on
# this column". It has always been the literal string "--all"; it is named
# here so call sites reference one constant instead of retyping the literal.
MEDIA_TYPES: tuple[str, ...] = ("movie", "gameplay")
ALL_MEDIA = "--all-media--"
ALL = "--all"
UNTYPED_FIELD = "<untyped>"

_SORT_COLUMNS = {
    "pixel_area": "CAST(json_extract(payload, '$.mask_area') AS REAL)",
    "confidence": "confidence_score",
    "usefulness": "usefulness_score",
    "engraving": "engraving_score",
    "fullness": "fullness_score",
    "size": "size_score",
    "completeness": "completeness_score",
    "isolation": "isolation_score",
    "semantic_label": "semantic_label_score",
    "semantic_field": "semantic_field_score",
    "engraved_first": "engraved_score",
}


def _index_dir(project_path: str | Path) -> Path:
    return Path(project_path) / "data" / "indexes" / "illustration"


def index_path(project_path: str | Path, source: str, media_type: str) -> Path:
    _validate_source(source)
    return _index_dir(project_path) / f"{media_type}-{source}.sqlite3"


def _obsolete_index_paths(
    project_path: str | Path, source: str, media_type: str
) -> tuple[Path, ...]:
    base = _index_dir(project_path) / f"{media_type}-{source}"
    return (base.with_suffix(".jsonl"), base.with_suffix(".json"))


def _revision_path(project_path: str | Path, source: str, media_type: str) -> Path:
    _validate_source(source)
    return _index_dir(project_path) / f"{media_type}-{source}.revision"


def _validate_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"Unknown Illustration index source: {source}")


def _read_revision(project_path: str | Path, source: str, media_type: str) -> str:
    path = _revision_path(project_path, source, media_type)
    try:
        return path.read_text(encoding="utf-8").strip() or "0"
    except FileNotFoundError:
        return "0"


@project_operation
def invalidate_index(project_path: str | Path, source: str, media_type: str) -> None:
    """Mark one derived index stale without scanning its canonical source tree."""
    from data.annotate import atomic_write_text
    path = _revision_path(project_path, source, media_type)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, uuid4().hex)


def invalidate_for_record(record_path: str | Path, source: str) -> bool:
    """Invalidate the source index inferred from a canonical record path."""
    path = Path(record_path).resolve()
    catalog_name = "silhouettes" if source == "silhouettes" else "engravings"
    parts = path.parts
    for index in range(len(parts) - 3):
        if parts[index:index + 3] == ("data", catalog_name, "catalog"):
            project = Path(*parts[:index])
            media_type = parts[index + 3]
            invalidate_index(project, source, media_type)
            return True
    return False


@project_operation
def load_index(
    project_path: str | Path,
    source: str,
    media_type: str,
) -> dict:
    """Return status and cheap metadata without loading catalog records.

    ``media_type == ALL_MEDIA`` merges status across every entry in
    ``MEDIA_TYPES`` rather than reading one on-disk index.
    """
    if media_type == ALL_MEDIA:
        return _load_index_all_media(project_path, source)
    project = Path(project_path)
    from data.resource_storage import registry_lock
    from tool.project_access import MaintenanceError, canonical_registry

    try:
        registry = canonical_registry(project)
        with registry_lock(project, registry) if registry is not None else nullcontext():
            return _load_index(project, source, media_type)
    except (ValueError, OSError, MaintenanceError, sqlite3.Error) as exc:
        return {"status": "error", "error": str(exc)}


def _load_index(project: Path, source: str, media_type: str, *, strict: bool = False) -> dict:
    path = index_path(project, source, media_type)
    if not path.exists():
        if any(candidate.exists() for candidate in _obsolete_index_paths(
            project, source, media_type
        )):
            return {"status": "stale", "count": 0, "usable": False}
        return {"status": "missing", "count": 0}

    try:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as connection:
            meta = dict(connection.execute("SELECT key, value FROM meta"))
        if int(meta.get("schema_version", -1)) != INDEX_SCHEMA_VERSION:
            return {"status": "stale", "usable": False,
                    "error": f"Illustration index schema {meta.get('schema_version')} is incompatible with version {INDEX_SCHEMA_VERSION}."}
        details = {
            "count": int(meta.get("record_count", 0)),
            "generated_at": meta.get("generated_at"),
            "usable": True,
        }
        if meta.get("revision") != _read_revision(project, source, media_type):
            return {"status": "stale", "error": f"{media_type} {source} index revision is stale.", **details}
        return {
            "status": "ready",
            **details,
        }
    except (OSError, sqlite3.Error, ValueError) as exc:
        if strict:
            raise
        return {"status": "error", "error": str(exc)}


def _load_index_all_media(project_path: str | Path, source: str, *, require_ready=False) -> dict:
    """Merge per-media-type status into one ALL_MEDIA status.

    Usable whenever at least one media type's index is usable \u2014 a genuinely
    missing/stale gameplay index must never block browsing movie results
    under <All Media>, and vice versa.
    """
    statuses = {mt: load_index(project_path, source, mt) for mt in MEDIA_TYPES}
    error = next((s for s in statuses.values() if s["status"] == "error"), None)
    if error is not None:
        return error
    if require_ready:
        unavailable = next((s for s in statuses.values() if s["status"] != "ready"), None)
        if unavailable is not None:
            return unavailable
    usable = {mt: s for mt, s in statuses.items() if s.get("usable")}
    if usable:
        return {
            "status": "stale" if any(s.get("status") == "stale" for s in usable.values()) else "ready",
            "count": sum(int(s.get("count", 0)) for s in usable.values()),
            "usable": True,
        }
    for candidate in ("stale", "missing"):
        match = next((s for s in statuses.values() if s.get("status") == candidate), None)
        if match is not None:
            return {**match, "count": 0}
    return {"status": "missing", "count": 0}


@project_operation
def rebuild_index(project_path: str | Path, source: str, media_type: str, *, registry=None) -> dict:
    """Rebuild one source index from canonical sidecars."""
    from data.annotate import load_shot_type_lookup
    from data.resource_storage import registry_lock

    project = Path(project_path)
    with registry_lock(project, registry) if registry is not None else nullcontext():
        revision = _read_revision(project, source, media_type)
        records = None
        scope = {}
        if source == "engravings":
            from services.resource_resolution import indexed_publications
            records = indexed_publications(project, source, media_type, registry=registry)
            scope["filenames"] = {record["filename"] for record in records}
        shot_type_lookup, lookup_stats = load_shot_type_lookup(
            str(project), media_type, registry=registry, **scope,
        )
        return _rebuild_index(project, source, media_type, shot_type_lookup, lookup_stats,
                              records=records, revision=revision, registry=registry)


@project_operation
def rebuild_all(project_path: str | Path, media_type: str, *, registry=None) -> dict:
    """Rebuild both source indexes from one shared annotation type lookup."""
    from data.annotate import load_shot_type_lookup
    from data.resource_storage import registry_lock

    project = Path(project_path)
    with registry_lock(project, registry) if registry is not None else nullcontext():
        shot_type_lookup, lookup_stats = load_shot_type_lookup(str(project), media_type, registry=registry)
        return {
            source: _rebuild_index(project, source, media_type, shot_type_lookup, lookup_stats, registry=registry)
            for source in SOURCES
        }


def _rebuild_index(project: Path, source: str, media_type: str, shot_type_lookup: dict[tuple[str, str], str], lookup_stats: dict[str, int], *, registry=None, records=None, revision=None) -> dict:
    """Build one index using a precomputed canonical shot-type lookup."""
    _validate_source(source)
    if revision is None:
        revision = _read_revision(project, source, media_type)
    if registry is None:
        raise ValueError('Illustration indexing requires a canonical registry')
    from services.resource_resolution import indexed_publications
    if records is None:
        records = indexed_publications(project, source, media_type, registry=registry)
    _apply_shot_types(records, shot_type_lookup)
    if revision != _read_revision(project, source, media_type):
        return {'status': 'stale', 'count': 0}
    path = index_path(project, source, media_type)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{uuid4().hex}.tmp')
    try:
        with sqlite3.connect(temporary) as connection:
            _create_schema(connection)
            _insert_records(connection, project, records)
            meta = {'schema_version': str(INDEX_SCHEMA_VERSION), 'source': source, 'media_type': media_type, 'revision': revision, 'generated_at': datetime.now(timezone.utc).isoformat(), 'record_count': str(len(records))}
            connection.executemany('INSERT INTO meta (key, value) VALUES (?, ?)', meta.items())
            connection.commit()
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    for obsolete in _obsolete_index_paths(project, source, media_type):
        obsolete.unlink(missing_ok=True)
    return {'status': 'ready', 'count': len(records), 'path': path, 'shot_type_lookup': dict(lookup_stats)}


@project_operation
def update_engraving_index(project_path, media_type, instance_id, *, registry=None):
    """Refresh one committed relationship at the publication/removal boundary."""
    return update_resource_index(project_path, "engravings", media_type, instance_id, registry=registry)


@project_operation
def update_resource_index(project_path, source, media_type, instance_id, *, registry=None):
    """Maintain one instance using the existing family index and revision evidence."""
    from data.annotate import load_shot_type_lookup
    from services.resource_resolution import indexed_publications

    project = Path(project_path)
    status = load_index(project, source, media_type)
    invalidate_index(project, source, media_type)
    if not status.get("usable"):
        if source == "silhouettes":
            return
        result = rebuild_index(project, source, media_type, registry=registry)
        if result["status"] != "ready":
            raise ValueError("Engraving index changed during publication refresh")
        return
    records = indexed_publications(
        project, source, media_type, registry=registry, instance_id=instance_id,
    )
    lookup, _ = load_shot_type_lookup(
        str(project), media_type, registry=registry,
        filenames={record["filename"] for record in records},
    )
    _apply_shot_types(records, lookup)
    path = index_path(project, source, media_type)
    with sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True) as connection:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("BEGIN IMMEDIATE")
        removed = 0
        if source == "silhouettes":
            for record in records:
                scope = _record_row(project, record)[:4]
                removed += connection.execute(
                    "DELETE FROM records WHERE title=? AND field=? AND initial=? AND label=? AND object_id=?",
                    (*scope, instance_id),
                ).rowcount
        else:
            removed = connection.execute("DELETE FROM records WHERE object_id=?", (instance_id,)).rowcount
        _insert_records(connection, project, records)
        connection.execute(
            "UPDATE meta SET value=CAST(value AS INTEGER)+? WHERE key='record_count'",
            (len(records) - removed,),
        )
        connection.execute(
            "UPDATE meta SET value=? WHERE key='generated_at'",
            (datetime.now(timezone.utc).isoformat(),),
        )
        if status["status"] == "ready":
            connection.execute(
                "UPDATE meta SET value=? WHERE key='revision'",
                (_read_revision(project, source, media_type),),
            )


def _insert_records(connection, project, records):
    connection.executemany("""
        INSERT INTO records (
            title, field, initial, label, shot_type, mode, object_id, assignment_state, human_best,
            confidence_score, usefulness_score, engraving_score,
            fullness_score, size_score, completeness_score,
            isolation_score, semantic_label_score, semantic_field_score,
            engraved_score, payload
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (_record_row(project, record) for record in records))


@project_operation
def query_facets(
    project_path: str | Path,
    source: str,
    media_type: str,
    *,
    title: str | None = None,
    field: str | None = None,
    letter: str | None = None,
    mode: str | None = None,
    assignment_state: str | None = None,
    shot_type: str | None = None,
    human_best: bool | None = None,
    engraved: bool | None = None,
    engraving_mode: str | None = None,
    include_titles: bool = True,
    include_fields: bool = True,
    include_letters: bool = True,
    include_labels: bool = True,
) -> dict:
    """Return requested distinct facets and label counts for a browse scope.

    ``media_type == ALL_MEDIA`` merges facets across every entry in
    ``MEDIA_TYPES``. Optional facet flags avoid aggregating controls that the
    caller does not currently need.
    """
    if media_type == ALL_MEDIA:
        return _query_facets_all_media(
            project_path, source, title=title, field=field, letter=letter, mode=mode,
            assignment_state=assignment_state,
            shot_type=shot_type,
            human_best=human_best,
            engraved=engraved, engraving_mode=engraving_mode,
            include_titles=include_titles,
            include_fields=include_fields,
            include_letters=include_letters,
            include_labels=include_labels,
        )
    status = load_index(project_path, source, media_type)
    if not status.get("usable"):
        return {**status, "titles": [], "fields": [], "letters": [], "labels": []}
    where, params = _where(
        title=title,
        field=field,
        letter=letter,
        mode=mode,
        assignment_state=_default_assignment_state(source, assignment_state),
        shot_type=shot_type,
        human_best=human_best,
        engraved=engraved, engraving_mode=engraving_mode, engraving_media_type=media_type,
    )
    with sqlite3.connect(index_path(project_path, source, media_type).resolve().as_uri() + "?mode=ro", uri=True) as connection:
        _attach_relationships(connection, project_path, source, engraved)
        titles = (
            [row[0] for row in connection.execute(
                f"SELECT DISTINCT title FROM records {where} ORDER BY title COLLATE NOCASE",
                params,
            )]
            if include_titles else []
        )
        fields = (
            [row[0] for row in connection.execute(
                f"SELECT DISTINCT field FROM records {where} ORDER BY field COLLATE NOCASE",
                params,
            )]
            if include_fields else []
        )
        letters = (
            [row[0] for row in connection.execute(
                f"SELECT DISTINCT initial FROM records {where} ORDER BY initial COLLATE NOCASE",
                params,
            )]
            if include_letters else []
        )
        labels = (
            [
                {"label": row[0], "count": row[1]}
                for row in connection.execute(
                    f"SELECT label, COUNT(*) FROM records {where} "
                    "GROUP BY label ORDER BY label COLLATE NOCASE",
                    params,
                )
            ]
            if include_labels else []
        )
    return {**status, "titles": titles, "fields": fields, "letters": letters, "labels": labels}


@project_operation
def query_field_counts(
    project_path: str | Path,
    source: str,
    media_type: str,
    *,
    shot_type: str | None = None,
) -> dict:
    """Return a validated field distribution from one usable browse index."""
    status = load_index(project_path, source, media_type)
    if not status.get("usable"):
        return {**status, "fields": []}

    try:
        where, params = _where(
            shot_type=shot_type,
            assignment_state=_default_assignment_state(source, None),
        )
        with sqlite3.connect(index_path(project_path, source, media_type).resolve().as_uri() + "?mode=ro", uri=True) as connection:
            rows = connection.execute(
                f"SELECT field, COUNT(*) FROM records {where} "
                "GROUP BY field ORDER BY COUNT(*) DESC, field",
                params,
            )
            expected_count = int(connection.execute(
                f"SELECT COUNT(*) FROM records {where}", params,
            ).fetchone()[0])
            fields = []
            for field, count in rows:
                name = str(field)
                if name == ALL and source == "silhouettes":
                    fields.append({
                        "field": UNTYPED_FIELD,
                        "count": int(count),
                        "synthetic": True,
                    })
                else:
                    fields.append({"field": name, "count": int(count)})
    except (sqlite3.Error, OSError, ValueError) as exc:
        return {"status": "error", "error": str(exc), "fields": []}

    if any(not item["field"] or item["field"] == ALL for item in fields):
        return {"status": "error", "error": "Invalid field in Illustration index", "fields": []}
    fields.sort(key=lambda item: (-item["count"], item["field"], item.get("synthetic", False)))
    count = sum(item["count"] for item in fields)
    if count != expected_count:
        return {"status": "error", "error": "Illustration field counts do not match index rows", "fields": []}
    return {"status": status["status"], "count": count, "fields": fields}


@project_operation
def query_shot_type_counts(
    project_path: str | Path,
    source: str,
    media_type: str,
    *,
    title: str | None = None,
) -> dict:
    """Return indexed exact shot-type counts for one or all media types."""
    if media_type == ALL_MEDIA:
        status = _load_index_all_media(project_path, source)
        if not status.get("usable"):
            return {**status, "shot_types": []}
        counts: dict[str, int] = {}
        for current_media_type in MEDIA_TYPES:
            sub_status = load_index(project_path, source, current_media_type)
            if not sub_status.get("usable"):
                continue
            sub = query_shot_type_counts(
                project_path, source, current_media_type, title=title,
            )
            for item in sub.get("shot_types", []):
                key = str(item["shot_type"])
                counts[key] = counts.get(key, 0) + int(item["count"])
        return {
            **status,
            "shot_types": [
                {"shot_type": value, "count": count}
                for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            ],
        }

    status = load_index(project_path, source, media_type)
    if not status.get("usable"):
        return {**status, "shot_types": []}
    where, params = _where(
        title=title,
        assignment_state=_default_assignment_state(source, None),
    )
    with sqlite3.connect(index_path(project_path, source, media_type).resolve().as_uri() + "?mode=ro", uri=True) as connection:
        rows = connection.execute(
            f"SELECT shot_type, COUNT(*) FROM records {where} "
            "GROUP BY shot_type ORDER BY COUNT(*) DESC, shot_type",
            params,
        )
        values = [
            {"shot_type": str(current_shot_type), "count": int(count)}
            for current_shot_type, count in rows
        ]
    return {**status, "shot_types": values}


def _query_facets_all_media(project_path: str | Path, source: str, **filters) -> dict:
    """Merge ``query_facets`` results across every entry in ``MEDIA_TYPES``."""
    status = _load_index_all_media(project_path, source)
    if not status.get("usable"):
        return {**status, "titles": [], "fields": [], "letters": [], "labels": []}
    titles: set[str] = set()
    fields: set[str] = set()
    letters: set[str] = set()
    label_counts: dict[str, int] = {}
    for mt in MEDIA_TYPES:
        sub_status = load_index(project_path, source, mt)
        if not sub_status.get("usable"):
            continue
        sub = query_facets(project_path, source, mt, **filters)
        titles.update(sub.get("titles", []))
        fields.update(sub.get("fields", []))
        letters.update(sub.get("letters", []))
        for row in sub.get("labels", []):
            label_counts[row["label"]] = label_counts.get(row["label"], 0) + row["count"]
    return {
        **status,
        "titles": sorted(titles, key=str.casefold),
        "fields": sorted(fields, key=str.casefold),
        "letters": sorted(letters, key=str.casefold),
        "labels": [
            {"label": label, "count": count}
            for label, count in sorted(label_counts.items(), key=lambda kv: kv[0].casefold())
        ],
    }


@project_operation
def query_page(
    project_path: str | Path,
    source: str,
    media_type: str,
    *,
    title: str | None = None,
    field: str | None = None,
    letter: str | None = None,
    label: str | None = None,
    media_id: str | None = None,
    shot_id: str | None = None,
    frame_index: int | None = None,
    record_path: str | None = None,
    mode: str | None = None,
    object_id: str | None = None,
    human_best: bool | None = None,
    engraved: bool | None = None,
    engraving_mode: str | None = None,
    assignment_state: str | None = None,
    shot_type: str | None = None,
    min_mask_area: float | None = None,
    min_confidence: float | None = None,
    sort_keys: list[str] | None = None,
    descending: bool | None = None,
    offset: int = 0,
    limit: int = 50,
    include_records: bool = True,
    require_ready: bool = False,
) -> dict:
    """Return one materialized browse page and its matching total count.

    ``media_type == ALL_MEDIA`` merges pages across every entry in
    ``MEDIA_TYPES``: the pagination math (``total``/``offset``/``limit``) is
    always computed against the single, final, merged+sorted result set —
    never against one media type's result set alone.
    """
    if media_type == ALL_MEDIA:
        return _query_page_all_media(
            project_path, source,
            title=title, field=field, letter=letter, label=label,
            media_id=media_id, shot_id=shot_id, frame_index=frame_index,
            record_path=record_path, mode=mode,
            object_id=object_id, human_best=human_best,
            engraved=engraved, engraving_mode=engraving_mode,
            assignment_state=assignment_state,
            shot_type=shot_type,
            min_mask_area=min_mask_area,
            min_confidence=min_confidence,
            sort_keys=sort_keys, descending=descending,
            offset=offset, limit=limit,
            include_records=include_records,
            require_ready=require_ready,
        )
    status = load_index(project_path, source, media_type)
    if require_ready and status["status"] != "ready":
        return status
    if not status.get("usable"):
        return {**status, "total": 0, "records": []}
    where, params = _where(
        title=title, field=field, letter=letter, label=label,
        media_id=media_id, shot_id=shot_id, frame_index=frame_index,
        record_path=record_path, mode=mode,
        object_id=object_id, human_best=human_best,
        engraved=engraved, engraving_mode=engraving_mode, engraving_media_type=media_type,
        assignment_state=_default_assignment_state(source, assignment_state),
        shot_type=shot_type,
        min_mask_area=min_mask_area,
        min_confidence=min_confidence,
    )
    with sqlite3.connect(index_path(project_path, source, media_type).resolve().as_uri() + "?mode=ro", uri=True) as connection:
        _attach_relationships(connection, project_path, source, engraved)
        total = int(connection.execute(
            f"SELECT COUNT(*) FROM records {where}", params
        ).fetchone()[0])
        if not include_records:
            return {**status, "total": total, "records": []}
        rows = connection.execute(
            f"SELECT payload FROM records {where} {_order_by(sort_keys or [], descending)} "
            "LIMIT ? OFFSET ?",
            [*params, max(1, int(limit)), max(0, int(offset))],
        )
        try:
            records = [_deserialize_record(Path(project_path), row[0]) for row in rows]
        except (ValueError, OSError, KeyError) as exc:
            return {"status": "error", "error": str(exc), "total": total, "records": []}
    return {**status, "total": total, "records": records}


def _query_page_all_media(
    project_path: str | Path,
    source: str,
    *,
    sort_keys: list[str] | None = None,
    descending: bool | None = None,
    offset: int = 0,
    limit: int = 50,
    require_ready: bool = False,
    **filters,
) -> dict:
    """Merge, re-sort, and paginate across every entry in ``MEDIA_TYPES``.

    Each media type's own on-disk ``id`` ordering has no cross-database
    meaning, so matching source prefixes are merged in Python using the same
    semantics as ``_order_by`` (see ``_sort_merged_records``). A global page
    ending at ``offset + limit`` can only contain records from that prefix of
    each individual sorted source, so the query never materializes an entire
    large archive merely to display one page.
    """
    status = _load_index_all_media(project_path, source, require_ready=require_ready)
    if require_ready and status["status"] != "ready":
        return status
    if not status.get("usable"):
        return {**status, "total": 0, "records": []}
    start = max(0, int(offset))
    page_size = max(1, int(limit))
    prefix_size = start + page_size
    merged: list[dict] = []
    total = 0
    for mt in MEDIA_TYPES:
        sub_status = load_index(project_path, source, mt)
        if sub_status["status"] == "error" or (require_ready and sub_status["status"] == "stale"):
            return sub_status
        if not sub_status.get("usable"):
            continue
        sub = query_page(
            project_path, source, mt, sort_keys=sort_keys, descending=descending,
            offset=0, limit=prefix_size, **filters,
            require_ready=require_ready,
        )
        if sub["status"] == "error" or (require_ready and sub["status"] != "ready"):
            return sub
        total += int(sub.get("total", 0))
        merged.extend(sub.get("records", []))
    merged = _sort_merged_records(merged, sort_keys, descending)
    end = start + page_size
    return {**status, "total": total, "records": merged[start:end]}


def _sort_merged_records(
    records: list[dict],
    sort_keys: list[str] | None,
    descending: bool | None = None,
) -> list[dict]:
    """Python-side equivalent of ``_order_by`` for merging already-sorted
    per-media-type record lists into one cross-media order.

    Reuses ``_numeric_score`` directly — deserialized page records retain the
    same raw scan-time fields (confidence, mask_area, bbox, frame_size, …)
    that function already knows how to read, so no separate scoring logic is
    needed for the merged, cross-database case.
    """
    keys = [key for key in (sort_keys or []) if key]
    numeric = [key for key in keys if key in _SORT_COLUMNS]
    if numeric:
        count = len(numeric)
        return sorted(
            records,
            key=lambda r: sum(_numeric_score(r, key) for key in numeric) / count,
            reverse=descending is not False,
        )
    if "alphabetical" in keys:
        return sorted(
            records,
            key=lambda r: str(r.get("label") or "").casefold(),
            reverse=descending is True,
        )
    # No sort keys — preserve MEDIA_TYPES order, each sub-list's own id order.
    return records


@project_operation
def resolve_record_destination(
    project_path: str | Path, source: str, identity: dict,
    *, page_size: int = 50, sort_keys: list[str] | None = None,
) -> dict:
    """Resolve a catalog identity and its sorted page without browse cascades.

    Returns choices on ambiguity, never an approximate selection. All reads use
    one read-only snapshot; ordering is identical to ordinary indexed pages.
    """
    media = identity.get("media_type")
    registered = bool(identity.get("instance_id"))
    if media not in MEDIA_TYPES or (not registered and not all(identity.get(key) for key in (
        "filename_stem", "label", "object_id",
    ))):
        raise ValueError("Incomplete destination identity")
    status = load_index(project_path, source, media)
    if not status.get("usable"):
        raise ValueError("Illustration index unavailable: " + str(status.get("status")))
    where, params = _where(
        title=None if registered else _clean_stem(identity["filename_stem"]),
        instance_id=identity.get("instance_id"),
        object_id=None if registered else identity["object_id"], mode=identity.get("mode"),
        field=None if registered else identity.get("field"),
        assignment_state=_default_assignment_state(source, None),
    )
    project = Path(project_path)
    with sqlite3.connect(index_path(project, source, media).as_uri() + "?mode=ro", uri=True) as connection:
        connection.execute("BEGIN")
        rows = connection.execute(f"SELECT id, payload FROM records {where}", params)
        candidates = []
        for index, payload in rows:
            record = _deserialize_record(project, payload)
            label_directory = (
                Path(record["path"]).parent.name if source == "silhouettes"
                else record.get("label")
            )
            if registered or (record.get("filename_stem") == identity["filename_stem"]
                    and identity["label"] in (record.get("label"), label_directory)):
                candidates.append((index, record))
        if not candidates:
            raise ValueError("Destination record not found in the active index")
        if len(candidates) != 1:
            if source == "silhouettes":
                raise ValueError("Ambiguous source identity in the Illustration index")
            return {"choices": [record for _, record in candidates]}
        record_id, record = candidates[0]
        filters = {
            "title": _clean_stem(record["filename_stem"]),
            "field": record.get("field") or ALL,
            "letter": record["label"][:1].upper() if record["label"][:1].isalpha() else "#",
            "label": record["label"],
        }
        where, params = _where(**filters, assignment_state=_default_assignment_state(source, None))
        ordering = _order_by(sort_keys or [])
        position = connection.execute(
            "SELECT position, total FROM (SELECT id, "
            f"ROW_NUMBER() OVER ({ordering}) - 1 AS position, "
            f"COUNT(*) OVER () AS total FROM records {where}) WHERE id = ?",
            [*params, record_id],
        ).fetchone()
        if position is None:
            raise ValueError("Destination removed during navigation")
        size = max(1, int(page_size))
        page = position[0] // size
        records = [_deserialize_record(project, row[0]) for row in connection.execute(
            f"SELECT payload FROM records {where} {ordering} LIMIT ? OFFSET ?",
            [*params, size, page * size],
        )]
        facets = {}
        for name, column, scope in (
            ("titles", "title", {}),
            ("fields", "field", {"title": filters["title"]}),
            ("letters", "initial", {key: filters[key] for key in ("title", "field")}),
            ("labels", "label", {key: filters[key] for key in ("title", "field", "letter")}),
        ):
            facet_where, facet_params = _where(
                **scope, assignment_state=_default_assignment_state(source, None),
            )
            facets[name] = [row[0] for row in connection.execute(
                f"SELECT DISTINCT {column} FROM records {facet_where} ORDER BY {column} COLLATE NOCASE",
                facet_params,
            )]
    return {**status, "record": record, "filters": filters, "facets": facets,
            "position": position[0], "page": page, "total": position[1], "records": records}


def query_records(
    project_path: str | Path,
    source: str,
    media_type: str,
    *,
    limit: int = 100_000,
    **filters,
) -> list[dict]:
    """Return a deliberately bounded record set for an action workflow."""
    return query_page(
        project_path, source, media_type, limit=limit, **filters
    ).get("records", [])


@project_operation
def query_untyped_records(
    project_path: str | Path,
    source: str,
    media_type: str,
) -> dict:
    """Return every indexed record stored under the synthetic untyped field."""
    status = load_index(project_path, source, media_type)
    if not status.get("usable"):
        return {**status, "total": 0, "records": []}
    with sqlite3.connect(index_path(project_path, source, media_type).resolve().as_uri() + "?mode=ro", uri=True) as connection:
        rows = connection.execute(
            "SELECT payload FROM records WHERE field = ? ORDER BY id",
            (ALL,),
        )
        records = [
            _deserialize_record(Path(project_path), row[0])
            for row in rows
        ]
    return {**status, "total": len(records), "records": records}


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE records (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            field TEXT NOT NULL,
            initial TEXT NOT NULL,
            label TEXT NOT NULL,
            shot_type TEXT NOT NULL,
            mode TEXT NOT NULL,
            object_id TEXT NOT NULL,
            assignment_state TEXT NOT NULL,
            human_best INTEGER NOT NULL,
            confidence_score REAL NOT NULL,
            usefulness_score REAL NOT NULL,
            engraving_score REAL NOT NULL,
            fullness_score REAL NOT NULL,
            size_score REAL NOT NULL,
            completeness_score REAL NOT NULL,
            isolation_score REAL NOT NULL,
            semantic_label_score REAL NOT NULL,
            semantic_field_score REAL NOT NULL,
            engraved_score REAL NOT NULL,
            payload TEXT NOT NULL
        );
        CREATE INDEX records_title ON records(title);
        CREATE INDEX records_field ON records(field);
        CREATE INDEX records_initial ON records(initial);
        CREATE INDEX records_label ON records(label);
        CREATE INDEX records_shot_type ON records(shot_type);
        CREATE INDEX records_shot_type_field ON records(shot_type, field);
        CREATE INDEX records_mode ON records(mode);
        CREATE INDEX records_assignment_state ON records(assignment_state);
        CREATE INDEX records_filters ON records(title, field, initial, label, mode);
        """
    )


def _record_row(project: Path, record: dict) -> tuple:
    from services.silhouette_catalog import assignment_state_for_record
    from data.annotate import UNTYPED_SHOT_TYPE

    title = _clean_stem(record.get("filename_stem", ""))
    field = str(record.get("field") or ALL)
    label = str(record.get("label") or "")
    shot_type = str(record.get("shot_type") or UNTYPED_SHOT_TYPE)
    first = label[:1]
    initial = first.upper() if first.isalpha() else "#"
    record_path = Path(str(record.get("path") or ""))
    object_id = str(record.get("object_id") or record_path.stem)
    return (
        title, field, initial, label, shot_type, str(record.get("mode") or ""),
        object_id, assignment_state_for_record(record), 1 if record.get("human_best") else 0,
        _numeric_score(record, "confidence"), _numeric_score(record, "usefulness"),
        _numeric_score(record, "engraving"), _numeric_score(record, "fullness"),
        _numeric_score(record, "size"), _numeric_score(record, "completeness"),
        _numeric_score(record, "isolation"), _numeric_score(record, "semantic_label"),
        _numeric_score(record, "semantic_field"), float(bool(record.get("engraved"))),
        json.dumps(
            _serialize_record(project, record), ensure_ascii=False,
            separators=(",", ":"),
        ),
    )


def _numeric_score(record: dict, key: str) -> float:
    value = record.get(f"{key}_score")
    if value is None:
        value = record.get(key)
    try:
        if value is not None:
            return float(value)
    except (TypeError, ValueError):
        pass
    mask_area = record.get("mask_area")
    if key == "pixel_area" and mask_area is not None:
        try:
            return float(mask_area)
        except (TypeError, ValueError):
            return 0.0
    if key == "fullness" and mask_area is not None:
        bbox = record.get("bbox") or []
        if len(bbox) >= 4:
            return max(0.0, min(1.0, float(mask_area) / max(1.0, bbox[2] * bbox[3])))
    if key == "size" and mask_area is not None:
        frame_size = record.get("frame_size") or []
        if len(frame_size) >= 2:
            area = float(mask_area) / max(1.0, frame_size[0] * frame_size[1])
            return max(0.0, min(1.0, (area - 0.002) / 0.298))
    return 0.0


def _attach_relationships(connection, project_path, source, engraved):
    if engraved is None:
        return
    if source != "silhouettes":
        raise ValueError("Engraving-state filtering requires silhouettes")
    from tool.project_access import canonical_registry
    registry = canonical_registry(project_path)
    if registry is None:
        raise ValueError("Engraving-state filtering requires a canonical registry")
    connection.execute("ATTACH DATABASE ? AS linked", (registry.as_uri() + "?mode=ro",))


def _where(**filters) -> tuple[str, list]:
    clauses: list[str] = []
    params: list = []
    columns = {
        "title": "title", "field": "field", "letter": "initial",
        "label": "label", "mode": "mode", "object_id": "object_id",
        "media_id": "json_extract(payload, '$.media_id')",
        "shot_id": "json_extract(payload, '$.shot_id')",
        "instance_id": "json_extract(payload, '$.instance_id')",
        "frame_index": "CAST(json_extract(payload, '$.frame') AS INTEGER)",
        "record_path": "json_extract(payload, '$.path')",
        "assignment_state": "assignment_state",
        "shot_type": "shot_type",
    }
    for name, column in columns.items():
        value = filters.get(name)
        if value not in (None, "", ALL):
            clauses.append(f"{column} = ?")
            params.append(value)
    if filters.get("human_best") is not None:
        clauses.append("human_best = ?")
        params.append(1 if filters["human_best"] else 0)
    if filters.get("engraved") is not None:
        root = f"data/engravings/{filters['engraving_media_type']}"
        relationship = (
            "EXISTS (SELECT 1 FROM linked.resource_locations AS l "
            "WHERE l.instance_id=records.object_id AND l.kind='engravings' "
            "AND l.record_path>=? AND l.record_path<?"
        )
        params.extend((root + "/", root + "0"))
        mode = filters.get("engraving_mode")
        if mode is not None:
            from data.resource_locations import MODES
            if mode not in MODES:
                raise ValueError("Unsupported engraving mode")
            relationship += " AND l.mode=?"
            params.append(mode)
        relationship += ")"
        clauses.append(relationship if filters["engraved"] else "NOT " + relationship)
    if filters.get("min_mask_area") is not None:
        clauses.append("CAST(json_extract(payload, '$.mask_area') AS REAL) >= ?")
        params.append(float(filters["min_mask_area"]))
    if filters.get("min_confidence") is not None:
        clauses.append("confidence_score >= ?")
        params.append(float(filters["min_confidence"]))
    return ("WHERE " + " AND ".join(clauses) if clauses else ""), params


def _default_assignment_state(source: str, assignment_state: str | None) -> str | None:
    """Default ordinary silhouette browsing to active lifecycle assignments."""
    if source != "silhouettes" or assignment_state is not None:
        return assignment_state
    from services.silhouette_catalog import ASSIGNMENT_ACTIVE

    return ASSIGNMENT_ACTIVE


def _order_by(sort_keys: list[str], descending: bool | None = None) -> str:
    numeric = [_SORT_COLUMNS[key] for key in sort_keys if key in _SORT_COLUMNS]
    if numeric:
        direction = "ASC" if descending is False else "DESC"
        tie_direction = direction if descending is not None else "ASC"
        return (
            f"ORDER BY ({' + '.join(numeric)}) / {len(numeric)} "
            f"{direction}, id {tie_direction}"
        )
    if "alphabetical" in sort_keys:
        direction = "DESC" if descending is True else "ASC"
        return f"ORDER BY label COLLATE NOCASE {direction}, id {direction}"
    return "ORDER BY id DESC" if descending is True else "ORDER BY id"


def _serialize_record(project: Path, record: dict) -> dict:
    serialized = dict(record)
    serialized.pop("search_provenance", None)
    for key in ("path", "output_png", "raw_png"):
        value = serialized.get(key)
        if not value:
            continue
        path = Path(value)
        try:
            serialized[key] = str(path.relative_to(project))
        except ValueError:
            serialized[key] = str(path)
    return serialized


def _deserialize_record(project: Path, payload: str) -> dict:
    record = json.loads(payload)
    for key in ("path", "output_png", "raw_png"):
        value = record.get(key)
        if value:
            path = Path(value)
            record[key] = path if path.is_absolute() else project / path
    from services.resource_resolution import resolve_index_record
    return resolve_index_record(project, record, active_only=False)


def _clean_stem(stem: str) -> str:
    return re.sub(r"\s*\{tmdb-\d+\}", "", str(stem)).strip()




def _apply_shot_types(
    records: list[dict],
    shot_type_lookup: dict[tuple[str, str], str],
) -> None:
    """Attach derived type values without changing canonical catalog JSON."""
    from data.annotate import UNTYPED_SHOT_TYPE

    for record in records:
        key = (str(record.get("media_id") or ""), str(record.get("shot_id") or ""))
        record["shot_type"] = shot_type_lookup.get(key, UNTYPED_SHOT_TYPE)
