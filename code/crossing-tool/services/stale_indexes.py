"""Discover and refresh only stale Project index scopes."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
import sqlite3
from typing import Callable, Literal

from data.resource_storage import PublicationRecoveryRequired, RegistryRollbackRequired, registry_lock
from tool.project_access import MaintenanceError, canonical_registry, operation

IndexStatus = Literal["ready", "stale", "missing", "inaccessible", "error", "recovery required"]
_MEDIA = ("movie", "gameplay")
_READ_ERRORS = (OSError, ValueError, sqlite3.Error, MaintenanceError)


@dataclass(frozen=True)
class IndexState:
    kind: str
    label: str
    status: IndexStatus = "ready"
    detail: str = ""
    media: str = ""
    item: str = ""
    blocked: bool = False

    @property
    def actionable(self) -> bool:
        return self.status == "stale" and not self.blocked

    @property
    def key(self) -> tuple[str, str, str]:
        return self.kind, self.media, self.item


def _failure(entry: IndexState, error: Exception) -> IndexState:
    if isinstance(error, (PublicationRecoveryRequired, RegistryRollbackRequired)):
        state = "recovery required"
    elif isinstance(error, FileNotFoundError):
        state = "missing"
    elif isinstance(error, (OSError, MaintenanceError)) or (
        isinstance(error, sqlite3.Error)
        and getattr(error, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_CANTOPEN
    ):
        state = "inaccessible"
    else:
        state = "error"
    return replace(entry, status=state, detail=str(error))


@contextmanager
def _index_context(project_path):
    with operation(project_path) as root:
        registry = canonical_registry(root)
        if registry is None:
            raise FileNotFoundError("No canonical project registry")
        with registry_lock(root, registry):
            yield str(root), registry


def _check(entry: IndexState, read: Callable[[], tuple[IndexStatus, str]]) -> IndexState:
    try:
        status, detail = read()
        return replace(entry, status=status, detail=detail)
    except _READ_ERRORS as error:
        return _failure(entry, error)


def _thumbnail_state(project, media, row):
    from data.metadata import resolve_thumbnail_path
    from data.palette import (
        _thumbnail_cache_is_current, _thumbnail_source_fingerprint,
        compute_media_id, load_thumbnail_palette,
    )

    filename = row["filename"]
    path = resolve_thumbnail_path(project, media, filename)
    if path is None:
        return "missing", "Source thumbnail is missing."
    media_id = row.get("media_id") or compute_media_id(row, media)
    cache = load_thumbnail_palette(project, media_id, media, strict=True)
    if cache is None:
        return "missing", "Thumbnail palette cache is missing."
    if not _thumbnail_cache_is_current(cache, _thumbnail_source_fingerprint(project, path)):
        return "stale", "Thumbnail image or palette extraction version changed."
    return "ready", ""


def _discover(project, registry) -> tuple[IndexState, ...]:
    from data.metadata import get_metadata
    from services.corpus_stats import _shot_types_datavis, get_corpus_stats_state
    from services.derived_vocabulary import _read_derived_snapshot, derived_vocabulary_is_stale
    from services.illustration_index import _load_index
    from services.vocabulary_index import (
        _compute_source_hash, _read_vocabulary_snapshot, vocabulary_cache_is_stale,
    )

    entries = []
    for media in _MEDIA:
        thumbnails = IndexState("thumbnail", f"{media.title()} thumbnails", media=media)
        try:
            rows = get_metadata(project, media_type=media)
        except _READ_ERRORS as error:
            entries.append(_failure(thumbnails, error))
        else:
            for row in rows:
                filename = row.get("filename") if isinstance(row, dict) else None
                if not isinstance(filename, str) or not filename:
                    entries.append(replace(thumbnails, status="error", detail="Metadata record lacks a filename."))
                    continue
                entry = replace(thumbnails, item=filename, label=f"{thumbnails.label}: {filename}")
                entries.append(_check(entry, lambda: _thumbnail_state(project, media, row)))

    for media in _MEDIA:
        source_hash = None

        def vocabulary_state(read, stale_check):
            nonlocal source_hash
            index = read(project, media)
            if source_hash is None:
                source_hash = _compute_source_hash(project, media, registry=registry)
            stale = stale_check(project, media, registry=registry, _index=index, _source_hash=source_hash)
            return ("stale", "Annotation context or vocabulary normalization changed.") if stale else ("ready", "")

        for kind, read, stale_check in (
            ("canonical", _read_vocabulary_snapshot, vocabulary_cache_is_stale),
            ("derived", _read_derived_snapshot, derived_vocabulary_is_stale),
        ):
            entry = IndexState(kind, f"{media.title()} {kind} vocabulary", media=media)
            entries.append(_check(entry, lambda: vocabulary_state(read, stale_check)))

    for kind in ("silhouettes", "engravings"):
        for media in _MEDIA:
            entry = IndexState(kind, f"{media.title()} {kind}", media=media)

            def illustration_state():
                result = _load_index(Path(project), kind, media, strict=True)
                return result["status"], result.get("error", "")

            entries.append(_check(entry, illustration_state))

    # Both summaries share one publication. Only the full summary depends on
    # movie canonical vocabulary and the two silhouette indexes.
    dependencies = [
        entry for entry in entries
        if entry.status != "ready" and (entry.kind == "silhouettes" or (entry.kind, entry.media) == ("canonical", "movie"))
    ]
    statistics = []
    for kind, label in (("shots", "Shot statistics"), ("corpus", "Corpus statistics")):
        def stats_state():
            result = get_corpus_stats_state(project, registry=registry, shots_only=kind == "shots", strict=True)
            if kind == "shots" and result["state"] == "ready":
                _shot_types_datavis(result["stats"])
            return result["state"], result.get("message", "")

        statistics.append(_check(IndexState(kind, label), stats_state))
    for entry in statistics:
        blockers = dependencies + [
            other for other in statistics if other.status not in {"ready", "stale"}
        ]
        if entry.status == "stale" and blockers:
            waiting = ", ".join(f"{blocker.label} ({blocker.status})" for blocker in blockers)
            entry = replace(entry, blocked=True, detail=f"Waiting for {waiting}.")
        entries.append(entry)
    return tuple(entries)


def discover_index_states(project_path: str) -> tuple[IndexState, ...]:
    """Return read-only index evidence, including why non-ready scopes are blocked."""
    try:
        with _index_context(project_path) as (project, registry):
            return _discover(project, registry)
    except _READ_ERRORS as error:
        entry = _failure(IndexState("project", "Project registry"), error)
        if entry.status == "missing":
            entry = replace(entry, status="inaccessible")
        return (entry,)


def _steps(entries):
    steps = {}
    for entry in entries:
        if entry.actionable:
            key = ("statistics", "") if entry.kind in {"shots", "corpus"} else (entry.kind, entry.media)
            steps.setdefault(key, []).append(entry)
    return steps


def _refresh(project, registry, kind, media, entries):
    if kind == "thumbnail":
        from data.metadata import get_metadata
        from data.palette import create_thumbnail_palette

        rows = {row["filename"]: row for row in get_metadata(project, media_type=media) if row.get("filename")}
        for entry in entries:
            row = rows[entry.item]
            if _thumbnail_state(project, media, row)[0] == "stale":
                create_thumbnail_palette(project, entry.item, media, metadata=row)
    elif kind == "canonical":
        from services.vocabulary_index import build_vocabulary_index
        build_vocabulary_index(project, media, registry=registry)
    elif kind == "derived":
        from services.derived_vocabulary import build_derived_vocabulary
        build_derived_vocabulary(project, media, registry=registry)
    elif kind in {"silhouettes", "engravings"}:
        from services.illustration_index import rebuild_index
        result = rebuild_index(project, kind, media, registry=registry)
        if result["status"] != "ready":
            raise RuntimeError(f"Index publication returned {result['status']}.")
    elif kind == "statistics":
        from services.corpus_stats import refresh_corpus_stats_cache
        refresh_corpus_stats_cache(project, registry=registry)
    else:
        raise ValueError(f"Unknown Project index scope: {kind}")


def refresh_stale_indexes(
    project_path: str, *, progress: Callable[[str, int, int], None] | None = None,
) -> tuple[IndexState, ...]:
    """Refresh actionable scopes, replan after each step, and return final evidence."""
    completed: set[tuple[str, str, str]] = set()
    verify: set[tuple[str, str, str]] = set()
    count = 0
    while True:
        with _index_context(project_path) as (project, registry):
            entries = _discover(project, registry)
            not_ready = [f"{entry.label} ({entry.status})" for entry in entries if entry.key in verify and entry.status != "ready"]
            missing = verify - {entry.key for entry in entries}
            if not_ready or missing:
                details = not_ready + [" / ".join(part for part in key if part) + " (missing)" for key in sorted(missing)]
                raise RuntimeError("Index Stale did not converge: " + ", ".join(details))
            repeated = [entry.label for entry in entries if entry.status == "stale" and entry.key in completed]
            if repeated:
                raise RuntimeError("Index Stale did not converge: " + ", ".join(repeated))
            steps = _steps(entries)
            if not steps:
                return entries
            (kind, media), targets = next(iter(steps.items()))
            label = (
                f"{media.title()} thumbnails ({len(targets)})" if kind == "thumbnail"
                else "Shot and corpus statistics" if kind == "statistics"
                else targets[0].label
            )
            if progress is not None:
                progress(label, count + 1, count + len(steps))
            try:
                _refresh(project, registry, kind, media, targets)
            except (*_READ_ERRORS, RuntimeError) as error:
                raise RuntimeError(f"{label}: {error}") from error
            verify = {entry.key for entry in targets} if kind != "statistics" else {("shots", "", ""), ("corpus", "", "")}
            completed.update(verify)
            count += 1
