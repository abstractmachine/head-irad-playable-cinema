"""Shot annotation search – v1.

Core reusable function: search_shots()
CLI wrapper: see cli.py  ``crossing search``

Annotation files live at:
    <project>/data/annotations/shots/<media_type>/<stem>.json

Each file is a JSON list of entries shaped like:
    {"shot": {"shot_id": "tmdb_391@f000000-f000050", "annotation": {"setting": "...", "objects": [...], ...}}}

Timing (start/end time and frames) is read from the corresponding shotlist CSV
at <project>/data/shotlists/<media_type>/<stem>.csv.

Example
-------
    from services.search import search_shots

    result = search_shots(
        query="sunset",
        scopes=["7th"],
        field=None,
        limit=10,
        limit_per_item=None,
        use_all=False,
        project_path="/path/to/project",
    )
    # result["results"] is a list of match dicts sorted by score descending.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from tool.project_access import project_operation

from data.annotate import UNTYPED_SHOT_TYPE, canonical_shot_type


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fuzzy_movie_score(scope: str, title: str) -> float:
    """Return a 0–1 relevance score for *scope* against a movie *title*.

    Strategy (in order of priority):
      - exact match            → 1.0
      - scope is a substring   → 0.9
      - token overlap          → proportional score in [0, 0.8)
    """
    s = scope.lower().strip()
    t = title.lower().strip()
    if not s:
        return 0.0
    if s == t:
        return 1.0
    if s in t:
        return 0.9
    s_tokens = set(s.split())
    t_tokens = set(t.split())
    overlap = s_tokens & t_tokens
    if not overlap:
        return 0.0
    return len(overlap) / len(s_tokens) * 0.8


def _resolve_movies(
    scopes: list[str] | None,
    use_all: bool,
    all_entries: list[dict],
) -> tuple[list[dict], list[str]]:
    """Return (selected_entries, effective_scopes).

    If *use_all* or no scopes → return all entries.
    Otherwise fuzzy-match each scope against movie titles.
    """
    if use_all or not scopes:
        return all_entries, []

    seen: dict[str, dict] = {}
    for scope in scopes:
        for entry in all_entries:
            filename = entry.get("filename", "")
            if not filename:
                continue
            title = entry.get("title") or Path(filename).stem
            score = _fuzzy_movie_score(scope, title)
            if score > 0.0 and filename not in seen:
                seen[filename] = entry

    return list(seen.values()), list(scopes)


def _normalize_scope_text(value: str) -> str:
    """Normalize titles/queries for robust exact matching."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", value.lower())).strip()


def _resolve_movies_exact_first(
    scopes: list[str] | None,
    use_all: bool,
    all_entries: list[dict],
) -> tuple[list[dict], list[str]]:
    """Resolve scopes with exact matching first, then fuzzy fallback.

    Exact pass checks normalized values against:
      - metadata title
      - filename stem
      - full filename
      - tmdb id (if scope is numeric)
    """
    if use_all or not scopes:
        return all_entries, []

    normalized_scopes = [_normalize_scope_text(s) for s in scopes if s and s.strip()]
    if not normalized_scopes:
        return all_entries, []

    exact_seen: dict[str, dict] = {}
    for entry in all_entries:
        filename = entry.get("filename", "")
        if not filename:
            continue

        title = str(entry.get("title") or Path(filename).stem)
        stem = Path(filename).stem
        tmdb = str(entry.get("tmdb") or entry.get("tmdb_id") or "").strip()

        candidates = {
            _normalize_scope_text(title),
            _normalize_scope_text(stem),
            _normalize_scope_text(filename),
        }
        if tmdb:
            candidates.add(_normalize_scope_text(tmdb))

        if any(scope in candidates for scope in normalized_scopes):
            exact_seen[filename] = entry

    if exact_seen:
        return list(exact_seen.values()), list(scopes)

    # No exact matches found; preserve existing fuzzy behavior.
    return _resolve_movies(scopes, use_all, all_entries)


def _annotation_type_matches(ann: dict, shot_type: str | None) -> bool:
    """Return whether an annotation matches one exact Project shot-type value.

    ``<untyped>`` is the explicit UI representation of a missing, blank, or
    non-string ``annotation.type`` value. Every other value is compared exactly
    to the trimmed annotation string; this is deliberately not fuzzy search.
    """
    if shot_type in (None, "", "--all"):
        return True
    if shot_type == UNTYPED_SHOT_TYPE:
        return canonical_shot_type(ann) == UNTYPED_SHOT_TYPE
    return canonical_shot_type(ann) == shot_type


def _score_text(query: str, text: str) -> float:
    """Return a relevance score ≥ 0 for *query* against *text*.

    Returns 0.0 when there is no match at all.

    Scoring:
      - exact phrase (substring) match  → 0.80 + 0.05 per additional occurrence (capped at 1.0)
            - single-word token coverage      → proportional in (0, 0.75]
    """
    q = query.lower().strip()
    t = text.lower()
    if not q or not t:
        return 0.0

    # Exact phrase match
    if q in t:
        freq = t.count(q)
        return min(1.0, 0.80 + 0.05 * freq)

    q_tokens = q.split()
    if len(q_tokens) > 1:
        return 0.0

    # Token overlap
    t_tokens = set(t.split())
    if not q_tokens:
        return 0.0
    matched = sum(1 for tok in q_tokens if tok in t_tokens)
    if matched == 0:
        return 0.0
    ratio = matched / len(q_tokens)
    # Full coverage gets a higher score than partial.
    base = 0.75 if ratio == 1.0 else 0.60
    return round(ratio * base, 4)


def _score_annotation_value(query: str, value: Any, *, exact_concept: bool = False, field: str | None = None) -> float:
    """Score one annotation value without joining distinct list labels.

    List entries are separate source expressions. In particular, a phrase
    query such as ``"yellow coat"`` must not match ``["yellow", "coat"]``
    merely because those entries were concatenated for searching.
    Exact concepts use the existing field-aware vocabulary normalization.
    """
    values = value if isinstance(value, list) else [value]
    if exact_concept:
        from services.vocabulary_index import canonicalize_vocabulary_value
        def normalize(text: str) -> str:
            return canonicalize_vocabulary_value(field or "", text).lower()
        concept = normalize(query)
        return float(bool(concept) and any(
            normalize(item) == concept for item in values if isinstance(item, str)
        ))
    scores = [_score_text(query, str(item)) for item in values if item is not None]
    return max(scores, default=0.0)


def _find_matched_fields(query: str, ann: dict, field: str | None, *, exact_concept: bool = False) -> list[str]:
    """Return the field names within *ann* that contain a match for *query*."""
    q = query.lower().strip()
    if not q:
        return []
    if field is not None:
        val = ann.get(field)
        if val is None:
            return []
        return [field] if _score_annotation_value(q, val, field=field, exact_concept=exact_concept) > 0 else []

    matched: list[str] = []
    for key, val in ann.items():
        if _score_annotation_value(q, val, field=key, exact_concept=exact_concept and key not in ("description", "text", "derived")) > 0:
            matched.append(key)
    return matched


def _score_annotation(query: str, ann: dict, field: str | None, *, exact_concept: bool = False) -> float:
    """Return the highest score for *query* within its original annotation value."""
    if field is not None:
        return _score_annotation_value(query, ann.get(field), field=field, exact_concept=exact_concept)
    return max(
        (_score_annotation_value(query, value, field=key, exact_concept=exact_concept and key not in ("description", "text", "derived"))
         for key, value in ann.items()),
        default=0.0,
    )


def _build_matched_text(ann: dict, matched_fields: list[str]) -> str:
    """Return a readable summary of the *matched_fields* values from *ann*."""
    parts: list[str] = []
    for f in matched_fields:
        val = ann.get(f)
        if val is None:
            continue
        if isinstance(val, list):
            parts.append(", ".join(str(v) for v in val))
        else:
            parts.append(str(val))
    return "; ".join(parts)


def _safe_int(val: Any) -> int | None:
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _load_search_source(
    project_path: str,
    media_type: str,
    filename: str,
    *, registry=None,
) -> dict[str, Any] | None:
    """Load one annotation source using the same inputs as ``search_shots``."""
    from data.shotlist import read_shotlist

    from data.annotate import get_annotation_json_path
    from data.resource_locations import resolve_annotation
    ann_path = get_annotation_json_path(project_path, filename, media_type, registry=registry)
    if registry is not None:
        ann_path = resolve_annotation(project_path, filename, media_type, registry=registry)
    elif not ann_path.exists():
        return None
    try:
        raw_entries = json.loads(ann_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    ann_entries = raw_entries if isinstance(raw_entries, list) else []

    shot_timing: dict[int, dict] = {}
    shot_timing_by_frame: dict[int, dict] = {}
    try:
        shots_csv = read_shotlist(project_path, filename, media_type)
        for index, row in enumerate(shots_csv):
            timing_row = {
                "start_time": row.get("start_time", ""),
                "end_time": row.get("end_time", ""),
                "start_frame": _safe_int(row.get("start_frame")),
                "end_frame": _safe_int(row.get("end_frame")),
            }
            shot_timing[index] = timing_row
            start_frame = _safe_int(row.get("start_frame"))
            if start_frame is not None:
                shot_timing_by_frame[start_frame] = timing_row
    except FileNotFoundError:
        pass
    return {
        "ann_entries": ann_entries,
        "shot_timing": shot_timing,
        "shot_timing_by_frame": shot_timing_by_frame,
    }


class SearchCorpus:
    """Reusable in-memory source cache for repeated canonical annotation searches.

    This deliberately caches only parsed project inputs. Every query still
    uses ``_score_annotation`` and the ordinary ``search_shots`` result path;
    it is neither a persisted index nor a second matching implementation.
    """

    def __init__(self, project_path: str, *, registry=None) -> None:
        self.project_path = str(Path(project_path).resolve())
        self.registry = registry
        self._metadata: dict[str, list[dict]] = {}
        self._states: dict[str, dict[str, Any]] = {}

    def metadata(self, media_type: str) -> list[dict]:
        if media_type not in self._metadata:
            from data.metadata import get_metadata

            self._metadata[media_type] = get_metadata(
                self.project_path,
                media_type=media_type,
            )
        return self._metadata[media_type]

    def source(self, media_type: str, filename: str) -> dict[str, Any] | None:
        self._ensure_media(media_type)
        return self._states[media_type]["sources"].get(filename)

    def prepare_queries(
        self,
        media_type: str,
        queries: set[tuple[str | None, str]],
    ) -> None:
        """Prepare bounded candidate sets for repeated lexical search queries.

        A query's first three lower-cased characters are an intentionally
        broad anchor only. A true canonical match must contain that anchor, so
        no valid result is excluded. ``search_shots`` still applies
        ``_score_annotation`` to every retained candidate before it returns a
        result.
        """
        self._ensure_media(media_type)
        state = self._states[media_type]
        prepared = state["prepared_queries"]
        missing = {
            (field, query)
            for field, query in queries
            if (field, query) not in prepared
        }
        if not missing:
            return

        anchors: dict[str | None, dict[str, set[tuple[str | None, str]]]] = {}
        short_queries: dict[str | None, set[tuple[str | None, str]]] = {}
        for field, query in missing:
            normalised_query = query.lower().strip()
            if not normalised_query:
                prepared[(field, query)] = {}
            elif len(normalised_query) < 3:
                short_queries.setdefault(field, set()).add((field, query))
            else:
                anchors.setdefault(field, {}).setdefault(normalised_query[:3], set()).add((field, query))

        anchor_patterns = {
            field: re.compile("(?=(" + "|".join(re.escape(anchor) for anchor in values) + "))")
            for field, values in anchors.items()
            if values
        }
        candidates: dict[tuple[str | None, str], dict[str, list[dict]]] = {
            query: {} for query in missing
        }
        for record in state["records"]:
            ann = record["annotation"]
            filename = record["filename"]
            for current_field, value in ann.items():
                index_fields = (current_field, None)
                values = value if isinstance(value, list) else [value]
                lower_values = [str(item).lower() for item in values if item is not None]
                if not lower_values:
                    continue
                for index_field in index_fields:
                    candidates_for_record = set(short_queries.get(index_field, set()))
                    matching_anchors = anchors.get(index_field, {})
                    pattern = anchor_patterns.get(index_field)
                    if pattern is not None:
                        for text in lower_values:
                            for match in pattern.finditer(text):
                                candidates_for_record.update(matching_anchors[match.group(1)])
                    for query_key in candidates_for_record:
                        candidates[query_key].setdefault(filename, []).append(record["ann_entry"])

        prepared.update(candidates)

    def matching_entries(
        self,
        media_type: str,
        field: str | None,
        query: str,
    ) -> dict[str, list[dict]]:
        """Return possible lexical matches grouped by filename for one query.

        A prepared bounded candidate set avoids scanning the full parsed corpus
        for each query. Unprepared queries correctly fall back to all records.
        """
        self._ensure_media(media_type)
        state = self._states[media_type]
        query_key = (field, query)
        if query_key in state["prepared_queries"]:
            return state["prepared_queries"][query_key]

        by_filename: dict[str, list[dict]] = {}
        for record in state["records"]:
            by_filename.setdefault(record["filename"], []).append(record["ann_entry"])
        return by_filename

    def _ensure_media(self, media_type: str) -> None:
        if media_type in self._states:
            return

        sources: dict[str, dict[str, Any]] = {}
        records: list[dict[str, Any]] = []
        for entry in self.metadata(media_type):
            filename = entry.get("filename", "")
            if not filename:
                continue
            if filename not in sources:
                source = _load_search_source(self.project_path, media_type, filename, **({"registry": self.registry} if self.registry is not None else {}))
                if source is not None:
                    sources[filename] = source
            source = sources.get(filename)
            if source is None:
                continue

            for ann_entry in source["ann_entries"]:
                shot_meta = ann_entry.get("shot") if isinstance(ann_entry, dict) else None
                ann = shot_meta.get("annotation") if isinstance(shot_meta, dict) else None
                if not isinstance(ann, dict):
                    continue
                records.append({"filename": filename, "ann_entry": ann_entry, "annotation": ann})

        self._states[media_type] = {
            "sources": sources,
            "records": records,
            "prepared_queries": {},
        }


# ---------------------------------------------------------------------------
# Core API
# ---------------------------------------------------------------------------

def search_shots(
    query: str,
    scopes: list[str] | None,
    field: str | None,
    limit: int | None,
    limit_per_item: int | None,
    use_all: bool,
    project_path: str | None = None,
    media_type: str = "movie",
    shot_type: str | None = None,
    corpus: SearchCorpus | None = None,
    registry=None,
    exact_concept: bool = False,
) -> dict:
    """Search shot annotations and return a structured result dict.

    Parameters
    ----------
    query:          Search string (case-insensitive substring / token match).
    scopes:         Optional list of fuzzy movie-title matchers.
    field:          Restrict search to this annotation field (e.g. "objects").
                    If None, all fields are searched.
    shot_type:      Restrict results to one exact ``annotation.type`` value.
                    ``<untyped>`` selects missing or blank type values.
    limit:          Max total results to return. None → return all.
    limit_per_item: Max results per movie (applied before global limit).
    use_all:        Force search across all movies, ignoring *scopes*.
    project_path:   Project root directory.
    media_type:     "movie" or "gameplay".
    corpus:         Optional in-memory source cache for repeated searches.
    exact_concept:  Match whole normalized labels, not lexical substrings.

    Returns
    -------
    dict with keys: query, scopes, field, limit, limit_per_item, results
    """
    if not project_path:
        raise RuntimeError("project_path is required")
    resolved_project_path = str(Path(project_path).resolve())
    if corpus is not None and corpus.project_path != resolved_project_path:
        raise ValueError("corpus project_path does not match project_path")
    if corpus is not None and registry is not None and corpus.registry != registry:
        raise ValueError("corpus registry context does not match registry")

    # Step 1 – resolve movies
    if corpus is not None:
        all_entries = corpus.metadata(media_type)
    else:
        from data.metadata import get_metadata

        all_entries = get_metadata(project_path, media_type=media_type)
    selected, effective_scopes = _resolve_movies_exact_first(scopes, use_all, all_entries)

    if scopes and not use_all and not selected:
        print(
            f"warning: no movies matched scopes {scopes!r}",
            file=sys.stderr,
        )

    # Steps 2–4 – load shots, build searchable text, score
    results: list[dict] = []
    indexed_candidates = (
        corpus.matching_entries(media_type, field, query)
        if corpus is not None and not exact_concept
        else None
    )

    for entry in selected:
        filename = entry.get("filename", "")
        if not filename:
            continue

        stem = Path(filename).stem
        movie_id = stem
        year = entry.get("year", "")
        movie_title_raw = entry.get("title") or stem
        movie_title = f"{movie_title_raw} ({year})" if year else movie_title_raw
        tmdb_id = entry.get("tmdb") or entry.get("tmdb_id")

        source = (
            corpus.source(media_type, filename)
            if corpus is not None
            else _load_search_source(project_path, media_type, filename, **({"registry": registry} if registry is not None else {}))
        )
        if source is None:
            continue
        ann_entries = (
            indexed_candidates.get(filename, [])
            if indexed_candidates is not None
            else source["ann_entries"]
        )
        shot_timing = source["shot_timing"]
        shot_timing_by_frame = source["shot_timing_by_frame"]

        for ann_entry in ann_entries:
            shot_meta = ann_entry.get("shot") if isinstance(ann_entry, dict) else None
            if not isinstance(shot_meta, dict):
                continue
            ann = shot_meta.get("annotation")
            if not isinstance(ann, dict):
                continue
            if not _annotation_type_matches(ann, shot_type):
                continue
            shot_id_raw = shot_meta.get("shot_id")
            if shot_id_raw is None:
                continue

            # Resolve timing — stable IDs encode frames directly; legacy integer
            # IDs use a 1-based index into the shotlist CSV.
            from data.media_id import parse_shot_id as _parse_shot_id
            try:
                _, _sf, _ef = _parse_shot_id(str(shot_id_raw))
                # Stable ID: frames come from the ID itself
                timing = shot_timing_by_frame.get(_sf, {})
                shot_id_display = str(shot_id_raw)
                start_frame = _sf
                end_frame = _ef
            except ValueError:
                # Legacy integer ID
                try:
                    _shot_id_int = int(shot_id_raw)
                except (TypeError, ValueError):
                    continue
                timing = shot_timing.get(_shot_id_int - 1, {})
                shot_id_display = f"shot_{_shot_id_int:05d}"
                start_frame = timing.get("start_frame")
                end_frame = timing.get("end_frame")

            score = _score_annotation(query, ann, field, exact_concept=exact_concept)
            if score <= 0.0:
                continue

            matched_fields = _find_matched_fields(query, ann, field, exact_concept=exact_concept)
            matched_text = _build_matched_text(ann, matched_fields)

            results.append({
                "filename": filename,
                "tmdb_id": tmdb_id,
                "movie_id": movie_id,
                "movie_title": movie_title,
                "shot_id": shot_id_display,
                "start_time": timing.get("start_time", ""),
                "end_time": timing.get("end_time", ""),
                "start_frame": start_frame,
                "end_frame": end_frame,
                "matched_fields": matched_fields,
                "matched_text": matched_text,
                "shot_type": canonical_shot_type(ann),
                "score": round(score, 4),
            })

    # Step 5 – sort by score descending
    results.sort(key=lambda r: -r["score"])

    # Step 6 – apply limits
    if limit_per_item is not None:
        grouped: dict[str, list[dict]] = {}
        for r in results:
            grouped.setdefault(r["movie_id"], []).append(r)
        trimmed: list[dict] = []
        for movie_results in grouped.values():
            trimmed.extend(movie_results[:limit_per_item])
        trimmed.sort(key=lambda r: -r["score"])
        results = trimmed

    if limit is not None:
        results = results[:limit]

    return {
        "query": query,
        "scopes": effective_scopes,
        "field": field,
        "shot_type": shot_type,
        "limit": limit,
        "limit_per_item": limit_per_item,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Vocabulary extraction
# ---------------------------------------------------------------------------

def _vocabulary_from_cache(
    field: str,
    project_path: str,
    media_type: str,
    show_count: bool,
    sort: str,
) -> list | None:
    """Try to answer a vocabulary query from the built cache.

    Returns a formatted list on success, or None when the cache is missing,
    stale, or does not contain the requested field.
    """
    try:
        from services.vocabulary_index import (
            _vocabulary_items,
            load_vocabulary_index,
            vocabulary_cache_is_stale,
        )
        index = load_vocabulary_index(project_path, media_type)
        if vocabulary_cache_is_stale(project_path, media_type, _index=index):
            return None
        items = _vocabulary_items(index, field, sort)
    except FileNotFoundError:
        return None
    except KeyError:
        return None  # field not in vocabulary allowlist
    except Exception:
        return None

    if show_count:
        return items  # already [{"value": str, "count": int}, ...]
    else:
        return [item["value"] for item in items]


@project_operation
def vocabulary_from_index(
    field: str,
    project_path: str,
    media_type: str = "movie",
    show_count: bool = True,
    sort: str = "alphabetical",
    family: str | None = None,
    *, registry=None,
) -> dict:
    """Return an index-only vocabulary result without scanning annotations.

    The selected annotation field determines the family automatically:
    free-text fields use derived vocabulary, structured fields use canonical
    vocabulary, and ``--all`` merges the two already-built artifacts. The
    optional ``family`` override is retained for compatibility. Typed lexical
    search and semantic retrieval do not use this API.
    """
    from services.vocabulary_index import (
        _compute_source_hash, _readable_vocab_path, _vocabulary_items,
        load_vocabulary_index, vocabulary_cache_is_stale,
    )
    from services.derived_vocabulary import (
        DERIVED_FIELD, _derived_vocabulary_items, derived_vocabulary_path,
        derived_vocabulary_is_stale, load_derived_vocabulary,
    )

    if family is None:
        family = "all" if field == "--all" else (
            "derived" if field in ("description", "text") else "canonical"
        )
    if family not in ("all", "canonical", "derived"):
        return {"status": "family_missing"}
    families = ("canonical", "derived") if family == "all" else (family,)
    paths = {
        "canonical": _readable_vocab_path(project_path, media_type),
        "derived": derived_vocabulary_path(project_path, media_type),
    }
    if not paths[families[0]].exists():
        return {"status": "missing"}
    merged_counts: dict[str, int] = {}
    count_order = {}
    items = []
    try:
        source_hash = _compute_source_hash(project_path, media_type, registry=registry)
        for name in families:
            if not paths[name].exists():
                return {"status": "missing"}
            selected_field = "--all" if family == "all" else field
            if name == "canonical":
                index = load_vocabulary_index(project_path, media_type, registry=registry, _source_hash=source_hash)
                if vocabulary_cache_is_stale(project_path, media_type, registry=registry, _index=index, _source_hash=source_hash):
                    return {"status": "stale"}
                if selected_field != "--all":
                    items = _vocabulary_items(index, selected_field, "unsorted")
                    continue
                canonical_counts = {}
                for field_number, indexed_field in enumerate(index.get("fields", {})):
                    for item_number, item in enumerate(_vocabulary_items(index, indexed_field, "unsorted")):
                        value = item["value"]
                        canonical_counts[value] = canonical_counts.get(value, 0) + item["count"]
                        # Preserve count-sort ties without sorting each field.
                        count_order.setdefault(value, (0, field_number, -item["count"], item_number))
                merged_counts.update(canonical_counts)
                if family == "all":
                    count_order = {value: (0, -canonical_counts[value], *order[1:])
                                   for value, order in count_order.items()}
            else:
                index = load_derived_vocabulary(project_path, media_type, registry=registry, _source_hash=source_hash)
                if derived_vocabulary_is_stale(project_path, media_type, registry=registry, _index=index, _source_hash=source_hash):
                    return {"status": "stale"}
                if selected_field not in ("--all", DERIVED_FIELD, "description", "text"):
                    return {"status": "field_missing"}
                items = _derived_vocabulary_items(index, "unsorted", None if selected_field == "--all" else selected_field)
                if family == "all":
                    for item_number, item in enumerate(items):
                        value = item["value"]
                        count_order.setdefault(value, (1, 0, -item["count"], item_number))
                        merged_counts[value] = merged_counts.get(value, 0) + item["count"]
        if family == "all" or (family == "canonical" and field == "--all"):
            items = [
                {"value": value, "count": count}
                for value, count in merged_counts.items()
            ]
        normalize = str.lower if family == "canonical" else str.casefold
        if sort == "alphabetical":
            items.sort(key=lambda item: normalize(item["value"]))
        elif sort == "count":
            items.sort(key=lambda item: (-item["count"], count_order.get(item["value"], ())))
        elif sort == "count_alphabetical":
            items.sort(key=lambda item: (-item["count"], normalize(item["value"])))
    except FileNotFoundError:
        return {"status": "missing"}
    except ValueError:
        return {"status": "stale"}
    except KeyError:
        return {"status": "field_missing"}

    if not show_count:
        items = [item["value"] for item in items]
    return {"status": "ready", "items": items}


def vocabulary_from_field(
    field: str,
    scopes: list[str] | None,
    use_all: bool,
    show_count: bool,
    project_path: str,
    media_type: str = "movie",
    sort: str = "alphabetical",
    *, registry=None,
) -> list:
    """Return distinct values found in *field* across all matching shots.

    When no scope filter is applied (``use_all`` or no scopes), the vocabulary
    cache built by ``crossing index vocabulary`` is consulted first.  If the
    cache is present and fresh the result is returned in O(1).  Otherwise the
    function falls back to a full corpus scan.

    Parameters
    ----------
    field:        Annotation field to enumerate (e.g. ``"objects"``).
    scopes:       Optional fuzzy movie-title filters.
    use_all:      Ignore scopes and enumerate every movie.
    show_count:   If True return ``[{"value": v, "count": n}, ...]``;
                  otherwise return ``["v1", "v2", ...]``.
    project_path: Project root directory.
    media_type:   ``"movie"`` or ``"gameplay"``.
    sort:         ``"alphabetical"`` (default) or ``"count"`` (desc).

    Returns
    -------
    JSON-serialisable list.
    """
    import re
    from data.metadata import get_metadata

    if not project_path:
        raise RuntimeError("project_path is required")

    # Fast path: use the vocabulary cache when no scope filter is active.
    if registry is None and (use_all or not scopes):
        cached = _vocabulary_from_cache(field, project_path, media_type, show_count, sort)
        if cached is not None:
            return cached

    all_entries = get_metadata(project_path, media_type=media_type)
    selected, _ = _resolve_movies_exact_first(scopes, use_all, all_entries)

    from data.annotate import get_annotation_json_path

    def _norm_key(v: str) -> str:
        return re.sub(r"\s+", " ", v.strip()).lower()

    # Pass 1 – collect every shot's field text and every unique value (display form).
    # We store one searchable text string per shot (same concatenation used by
    # search_shots) so that pass 2 can reuse _score_text for counting.
    shot_texts: list[str] = []
    all_values: dict[str, str] = {}  # normalized_key → display_form

    for entry in selected:
        filename = entry.get("filename", "")
        if not filename:
            continue
        stem = Path(filename).stem
        ann_path = get_annotation_json_path(project_path, filename, media_type, registry=registry)
        if registry is not None:
            from data.resource_locations import resolve_annotation
            ann_path = resolve_annotation(project_path, filename, media_type, registry=registry)
        elif not ann_path.exists():
            continue
        try:
            ann_entries: list = json.loads(ann_path.read_text(encoding="utf-8"))
        except Exception:
            continue

        for ann_entry in ann_entries:
            shot_meta = ann_entry.get("shot") if isinstance(ann_entry, dict) else None
            if not isinstance(shot_meta, dict):
                continue
            ann = shot_meta.get("annotation")
            if not isinstance(ann, dict):
                continue

            val = ann.get(field)
            if val is None:
                continue

            # Flatten list or treat scalar as single item
            raw_values: list[str]
            if isinstance(val, list):
                raw_values = [str(v) for v in val if v is not None and str(v).strip()]
            else:
                s = str(val).strip()
                raw_values = [s] if s else []

            if not raw_values:
                continue

            # Build the same searchable text that search_shots uses for this field
            shot_texts.append(" ".join(raw_values))

            # Record unique values (keep first-seen display form)
            for rv in raw_values:
                key = _norm_key(rv)
                if key and key not in all_values:
                    all_values[key] = rv.strip()

    # Pass 2 – for every unique value, count the shots that _score_text would
    # match. This makes the vocabulary count consistent with actual search results.
    counts: dict[str, list] = {
        key: [display, sum(1 for t in shot_texts if _score_text(key, t) > 0)]
        for key, display in all_values.items()
    }

    # Sort: alphabetical by default; count desc + alpha tiebreak if requested
    if sort == "count":
        sorted_items = sorted(counts.values(), key=lambda x: (-x[1], x[0].lower()))
    else:
        sorted_items = sorted(counts.values(), key=lambda x: x[0].lower())

    if show_count:
        return [{"value": item[0], "count": item[1]} for item in sorted_items]
    else:
        return [item[0] for item in sorted_items]

