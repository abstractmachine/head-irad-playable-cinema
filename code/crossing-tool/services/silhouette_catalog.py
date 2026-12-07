"""Registered silhouette discovery, extraction and retained historical assignment semantics."""

from __future__ import annotations

import json
import re
import shutil
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from tool.project_access import project_iterator, project_operation

from services.silhouette import _BORDER_CHECK_PX, _MAX_ASPECT_RATIO

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CATALOG_VERSION = "1"

# ``search_provenance`` explains semantic support for a label. Assignment is
# independent lifecycle state for this particular catalog object.
ASSIGNMENT_FIELD = "assignment"
ASSIGNMENT_ACTIVE = "active"
ASSIGNMENT_INACTIVE = "inactive"
ASSIGNMENT_SUPERSEDED = "superseded"
ASSIGNMENT_STATES = frozenset({
    ASSIGNMENT_ACTIVE,
    ASSIGNMENT_INACTIVE,
    ASSIGNMENT_SUPERSEDED,
})

RECHECK_FIELD = "recheck"
RECHECK_PENDING = "pending"
RECHECK_COMPLETED = "completed"
RECHECK_NO_RESULT = "no_result"
RECHECK_ERROR = "error"
RECHECK_STATES = frozenset({
    RECHECK_PENDING,
    RECHECK_COMPLETED,
    RECHECK_NO_RESULT,
    RECHECK_ERROR,
})

# Quality filters that intentionally differ from services.silhouette (looser
# area bounds tuned for the catalog pipeline) — see _passes_quality_filters().
# _BORDER_CHECK_PX and _MAX_ASPECT_RATIO are identical to services.silhouette
# and imported from there instead of being redefined.
_MIN_MASK_AREA_FRACTION = 0.002   # 0.2 % of frame (slightly looser than polygon pipeline)
_MAX_MASK_AREA_FRACTION = 0.70    # 70 %
_IOU_DEDUP_THRESHOLD    = 0.70    # IoU above which two masks are considered duplicates
_MAX_OBJECTS_PER_SHOT   = 8       # cap on accepted objects extracted from a single shot
_PNG_CROP_PAD_PX        = 6       # pixel padding around tight bbox when saving PNG


def assignment_state_for_record(record: dict[str, Any]) -> str:
    """Return lifecycle state, treating legacy records without assignment as active.

    An explicit malformed assignment is deliberately not promoted to active:
    an unknown lifecycle state is safest treated as inactive until curated.
    """
    assignment = record.get(ASSIGNMENT_FIELD)
    if assignment is None:
        return ASSIGNMENT_ACTIVE
    if not isinstance(assignment, dict):
        return ASSIGNMENT_INACTIVE
    state = assignment.get("state")
    if state in ASSIGNMENT_STATES:
        return str(state)
    return ASSIGNMENT_INACTIVE


def assignment_is_active(record: dict[str, Any]) -> bool:
    """Return whether *record* belongs in the ordinary active catalog."""
    return assignment_state_for_record(record) == ASSIGNMENT_ACTIVE


def require_active_record(record: dict[str, Any], *, source=None, project_path=None) -> dict:
    """Authorize ordinary consumption without following historical provenance."""
    if not isinstance(record, dict) or not assignment_is_active(record):
        raise ValueError("Ordinary silhouette consumption requires an active record")
    if source is not None and project_path is not None:
        path = Path(source).resolve()
        archive = Path(project_path).resolve() / "archive/silhouettes"
        if path.is_relative_to(archive):
            raise ValueError("Ordinary silhouette consumption cannot read archive")
    return record


def load_active_record(source, project_path) -> dict:
    path = Path(source)
    record = json.loads(path.read_text(encoding="utf-8"))
    return require_active_record(record, source=path, project_path=project_path)


def extraction_identity(record: dict[str, Any]) -> dict[str, str]:
    """Return the stable identity of the original extraction request.

    ``label`` is the historical search label. It remains distinct from an
    annotation value, which is captured only in a curator-requested recheck.
    """
    return {
        "media_type": str(record.get("media_type") or ""),
        "media_id": str(record.get("media_id") or ""),
        "shot_id": str(record.get("shot_id") or ""),
        "field": str(record.get("field") or ""),
        "search_label": str(record.get("label") or ""),
    }


def same_extraction_identity(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Return true only for exactly equal extraction request identities."""
    return extraction_identity(left) == extraction_identity(right)


def catalog_object_reference(record: dict[str, Any], json_path: str | Path | None = None) -> dict[str, str]:
    """Return a catalog-local reference that disambiguates repeated object IDs."""
    path = Path(json_path or record.get("path") or "")
    object_id = str(record.get("object_id") or path.stem or "")
    return {
        "media_type": str(record.get("media_type") or ""),
        "filename_stem": str(record.get("filename_stem") or ""),
        "label": str(record.get("label") or ""),
        "object_id": object_id,
    }


def active_assignment() -> dict[str, str]:
    """Return the lifecycle block for a newly extracted active object."""
    return {"state": ASSIGNMENT_ACTIVE}


@contextmanager
def exclusive_catalog_extraction_lock(project_path: str | Path):
    """Prevent concurrent CLI-driven catalog extraction and recheck mutation."""
    import fcntl

    lock_path = Path(project_path) / "data" / "silhouettes" / ".catalog-extraction.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a", encoding="utf-8")
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                "Another silhouette extraction or recheck is already running; wait for it to finish"
            ) from exc
        yield
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _scanned_marker_path(
    project_path: str,
    media_type: str,
    field: str,
    label: str,
) -> Path:
    """Return the path of the sentinel file that marks a (field, label) as fully scanned."""
    safe = _safe_label(label)
    safe_field = re.sub(r"[^a-z0-9_]", "_", field.lower().strip())
    return catalog_base_dir(project_path, media_type) / ".scanned" / safe_field / safe


def is_label_scanned(
    project_path: str,
    media_type: str,
    field: str,
    label: str,
) -> bool:
    """Return True when a corpus-wide scan for (field, label) has already completed."""
    return _scanned_marker_path(project_path, media_type, field, label).exists()


def mark_label_scanned(
    project_path: str,
    media_type: str,
    field: str,
    label: str,
) -> None:
    """Write a sentinel file recording that (field, label) has been fully scanned."""
    p = _scanned_marker_path(project_path, media_type, field, label)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.touch()


def unmark_label_scanned(
    project_path: str,
    media_type: str,
    field: str,
    label: str,
) -> None:
    """Remove the scanned sentinel for (field, label), e.g. when --force is used."""
    p = _scanned_marker_path(project_path, media_type, field, label)
    if p.exists():
        p.unlink()


def sort_labels(labels: "list[str]") -> "list[str]":
    """Return *labels* sorted case-insensitively (A and a interleaved, not separated).

    Use this wherever a label list is displayed to users — CLI, MCP, and
    visualizers — so the sort order is consistent across all surfaces.
    """
    return sorted(labels, key=str.casefold)


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def _safe_label(label: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", label.lower().strip())


def catalog_base_dir(project_path: str, media_type: str) -> Path:
    from data.metadata import normalize_media_type
    return Path(project_path) / "data/silhouettes" / normalize_media_type(media_type)






# ---------------------------------------------------------------------------
# PNG extraction from SAM mask
# ---------------------------------------------------------------------------

def extract_object_png(image_pil, mask_dict: dict, pad_px: int = _PNG_CROP_PAD_PX):
    """Extract the masked object as an RGBA image with transparent background.

    Parameters
    ----------
    image_pil:  Full-frame PIL RGB image.
    mask_dict:  SAM mask dict (must have ``"segmentation"`` key).
    pad_px:     Pixel padding around the tight bounding box.

    Returns
    -------
    PIL RGBA image cropped to the object bounding box.
    Returns ``None`` when the mask is empty or extraction fails.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise ImportError(
            "Pillow and numpy are required.\n"
            "Install with: pip install Pillow numpy"
        ) from exc

    seg = np.asarray(mask_dict.get("segmentation"), dtype=bool)
    if seg is None or not seg.any():
        return None

    rows = np.any(seg, axis=1)
    cols = np.any(seg, axis=0)
    row_indices = np.where(rows)[0]
    col_indices = np.where(cols)[0]
    if len(row_indices) == 0 or len(col_indices) == 0:
        return None

    h, w = seg.shape
    rmin = max(0, int(row_indices[0])  - pad_px)
    rmax = min(h - 1, int(row_indices[-1]) + pad_px)
    cmin = max(0, int(col_indices[0])  - pad_px)
    cmax = min(w - 1, int(col_indices[-1]) + pad_px)

    img_arr  = np.array(image_pil, dtype=np.uint8)
    img_crop  = img_arr[rmin:rmax + 1, cmin:cmax + 1]
    mask_crop = seg[rmin:rmax + 1, cmin:cmax + 1]

    rgba = np.zeros((*img_crop.shape[:2], 4), dtype=np.uint8)
    rgba[:, :, :3] = img_crop
    rgba[:, :, 3]  = (mask_crop * 255).astype(np.uint8)

    return Image.fromarray(rgba, mode="RGBA")


# ---------------------------------------------------------------------------
# Mask quality filters
# ---------------------------------------------------------------------------

def _passes_quality_filters(
    mask_dict: dict,
    frame_area: int,
) -> tuple[bool, str]:
    """Return (passes, reason_if_rejected) for a SAM mask dict.

    Checks area fraction and bounding-box aspect ratio.
    Does NOT check CLIP score (caller handles that separately).
    """
    area = mask_dict.get("area", 0)
    if area < frame_area * _MIN_MASK_AREA_FRACTION:
        return False, f"mask too small ({area} px < {frame_area * _MIN_MASK_AREA_FRACTION:.0f})"
    if area > frame_area * _MAX_MASK_AREA_FRACTION:
        return False, f"mask too large ({area} px > {frame_area * _MAX_MASK_AREA_FRACTION:.0f})"
    bbox = mask_dict.get("bbox", [])
    if len(bbox) >= 4:
        bw, bh = float(bbox[2]), float(bbox[3])
        if bw > 0 and bh > 0 and max(bw, bh) / min(bw, bh) > _MAX_ASPECT_RATIO:
            return False, f"aspect ratio too extreme ({max(bw,bh)/min(bw,bh):.1f} > {_MAX_ASPECT_RATIO})"
    return True, "ok"


def _touches_border(mask_dict: dict, frame_h: int, frame_w: int, border_px: int = _BORDER_CHECK_PX) -> bool:
    """Return True when the mask's segmentation touches the frame border."""
    import numpy as np

    seg = mask_dict.get("segmentation")
    if seg is None:
        return True
    m = np.asarray(seg, dtype=bool)
    if m.ndim != 2:
        return True
    return bool(
        m[:border_px, :].any()
        or m[-border_px:, :].any()
        or m[:, :border_px].any()
        or m[:, -border_px:].any()
    )


def _masks_iou(seg_a, seg_b) -> float:
    """Compute intersection-over-union between two boolean mask arrays."""
    import numpy as np

    a = np.asarray(seg_a, dtype=bool)
    b = np.asarray(seg_b, dtype=bool)
    inter = int((a & b).sum())
    union = int((a | b).sum())
    return inter / union if union > 0 else 0.0


def _deduplicate_masks(
    ranked: list[tuple[dict, float]],
    iou_threshold: float = _IOU_DEDUP_THRESHOLD,
) -> list[tuple[dict, float]]:
    """Remove near-duplicate masks (IoU > threshold).

    Keeps the highest-scoring mask in each cluster.  The input list must be
    sorted by score descending.
    """
    import numpy as np

    accepted: list[tuple[dict, float]] = []
    accepted_segs = []

    for mask_dict, score in ranked:
        seg = np.asarray(mask_dict.get("segmentation"), dtype=bool)
        is_dup = any(_masks_iou(seg, s) > iou_threshold for s in accepted_segs)
        if not is_dup:
            accepted.append((mask_dict, score))
            accepted_segs.append(seg)

    return accepted


# ---------------------------------------------------------------------------
# Per-shot object extraction
# ---------------------------------------------------------------------------

@project_operation
def extract_objects_for_shot(project_path: str, label: str, field: str, shot_id: str, filename: str, media_id: str, media_type: str, sam_model_name: str, frame_model_name: str, *, clip_model=None, clip_processor=None, clip_device=None, mask_generator=None, force: bool=False, verbose: bool=False, recheck_source_json_path: str | Path | None=None, registry=None, approved: bool=False, instance_ids=None, registration_keys=None) -> dict:
    """Extract all valid objects for *label* from one shot.

    Runs CLIP best-frame selection then SAM segmentation, filters all masks
    by quality and CLIP confidence, deduplicates by IoU, and saves each
    accepted object as a transparent PNG + JSON metadata file.

    Parameters
    ----------
    label:           Vocabulary word / object category (e.g. ``"horse"``).
    field:           Annotation field (e.g. ``"animals"``); used for metadata.
    shot_id:         Canonical shot identifier (``<media_id>@fSTART-fEND``).
    filename:        Video filename (e.g. ``"django_1966.mkv"``).
    media_id:        Media identifier (e.g. ``"tmdb_11969"``).
    force:           Overwrite existing objects for this shot.
    verbose:         Print progress detail.
    recheck_source_json_path:
                     Canonical JSON with a pending recheck for this exact
                     extraction identity. It bypasses only the per-shot cache;
                     it does not clear corpus-wide ``.scanned`` state.

    Returns
    -------
    dict with keys:
      ``saved``      — list of saved PNG paths (str)
      ``skipped``    — number of masks skipped (quality / confidence / dedup)
      ``reason``     — short description of outcome
    """
    if not registry:
        raise ValueError('Canonical resource operation requires a registry')
    import numpy as np
    from services.resource_validation import validate_source_classification
    source_metadata = {'media_type': media_type, 'media_id': media_id, 'filename': filename, 'shot_id': shot_id, 'field': field, 'label': label}
    annotation_layout = 'media-first-v1'
    loaded_locations = {}
    from data.resource_storage import ResourceStore
    from data import resource_locations
    ResourceStore(project_path, registry, approved=approved)
    commitment = resource_locations.annotation_commitment(project_path, filename, media_type, registry)
    resource_locations.resolve_annotation(project_path, filename, media_type, registry=registry)
    if commitment is None or bool(instance_ids) == bool(registration_keys):
        raise ValueError('Registered extraction requires an existing annotation commitment and explicit reserved instance IDs')
    annotation_layout = commitment['layout']
    for instance_id in instance_ids or []:
        binding = resource_locations.registered_instance(project_path, registry, instance_id)
        if any((binding[key] != source_metadata[key] for key in ('media_type', 'media_id', 'shot_id'))):
            raise ValueError('Extraction instance differs from exact registered source')
        loaded_locations[instance_id] = resource_locations.current_location(project_path, binding, 'silhouettes', '')
    if instance_ids and len(set(instance_ids)) != len(instance_ids) or recheck_source_json_path is not None:
        raise ValueError('Registered extraction requires distinct instance IDs; legacy recheck paths are unsupported')
    if not isinstance(field, str) or not field.strip() or (not isinstance(label, str)) or (not label.strip()):
        findings = validate_source_classification(project_path, source_metadata)
        return {'saved': [], 'skipped': 0, 'reason': 'classification validation failed', 'validation': findings}
    from data.media_id import parse_shot_id
    from services.silhouette import extract_frame_as_pil, rank_masks_by_clip, rerank_by_tight_crop, _RERANK_TOP_N
    from services.frame_match import _get_video_fps, _load_clip_model, find_query_best_frame_for_shot
    filename_stem = Path(filename).stem
    recheck_cache_bypass = False
    if recheck_source_json_path is not None:
        from services.silhouette_curation import pending_recheck_allows_annotation_value, pending_recheck_matches
        try:
            source_path = Path(recheck_source_json_path)
            source_record = json.loads(source_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            return {'saved': [], 'skipped': 0, 'reason': 'recheck source JSON is unreadable'}
        recheck_cache_bypass = isinstance(source_record, dict) and (pending_recheck_matches(source_record, media_type=media_type, media_id=media_id, shot_id=shot_id, field=field, search_label=label) or pending_recheck_allows_annotation_value(source_record, media_type=media_type, media_id=media_id, shot_id=shot_id, field=field, annotation_value=label))
        if not recheck_cache_bypass:
            return {'saved': [], 'skipped': 0, 'reason': 'recheck request is not pending for this extraction identity'}
    findings = validate_source_classification(project_path, source_metadata, annotation_layout=annotation_layout)
    if findings['state'] != 'valid':
        return {'saved': [], 'skipped': 0, 'reason': 'classification validation failed', 'validation': findings}
    video_path = Path(project_path) / 'media' / 'videos' / media_type / filename
    if not video_path.exists():
        return {'saved': [], 'skipped': 0, 'reason': f'video not found: {video_path}'}
    try:
        _, start_frame, end_frame = parse_shot_id(shot_id)
    except ValueError as exc:
        return {'saved': [], 'skipped': 0, 'reason': f'invalid shot_id: {exc}'}
    fps = _get_video_fps(str(video_path))
    if clip_model is None:
        if verbose:
            print(f"    Loading CLIP '{frame_model_name}'…")
        try:
            clip_model, clip_processor, clip_device = _load_clip_model(project_path, frame_model_name)
        except (ImportError, RuntimeError) as exc:
            return {'saved': [], 'skipped': 0, 'reason': f'CLIP load failed: {exc}'}
    if verbose:
        print(f"    Selecting best frame for '{label}' in {shot_id}…")
    try:
        frame_index, _frame_score = find_query_best_frame_for_shot(project_path=project_path, filename=filename, shot_id=shot_id, query=label, media_type=media_type, model=clip_model, processor=clip_processor, device=clip_device)
    except Exception as exc:
        return {'saved': [], 'skipped': 0, 'reason': f'frame selection failed: {exc}'}
    image_pil = extract_frame_as_pil(str(video_path), frame_index, fps)
    if image_pil is None:
        return {'saved': [], 'skipped': 0, 'reason': f'frame extraction failed at {frame_index}'}
    frame_w, frame_h = image_pil.size
    frame_area = frame_w * frame_h
    if mask_generator is None:
        from services.silhouette import load_sam_model
        if verbose:
            print(f"    Loading SAM3 '{sam_model_name}'…")
        try:
            mask_generator, sam_model_name, _ = load_sam_model(project_path, sam_model_name)
        except (ImportError, FileNotFoundError, RuntimeError) as exc:
            return {'saved': [], 'skipped': 0, 'reason': f'SAM3 load failed: {exc}'}
    if verbose:
        print(f"    Running SAM3 concept segmentation for '{label}' (frame {frame_index})…")
    try:
        masks = mask_generator.segment_concept(image_pil, label)
    except Exception as exc:
        return {'saved': [], 'skipped': 0, 'reason': f'SAM3 segmentation failed: {exc}'}
    if not masks:
        return {'saved': [], 'skipped': 0, 'reason': 'SAM3 produced no masks'}
    quality_passed: list[dict] = []
    skipped_quality = 0
    for m in masks:
        ok, _why = _passes_quality_filters(m, frame_area)
        if ok and (not _touches_border(m, frame_h, frame_w)):
            quality_passed.append(m)
        else:
            skipped_quality += 1
    if not quality_passed:
        return {'saved': [], 'skipped': skipped_quality, 'reason': f'all {len(masks)} masks failed quality filters'}
    from services.silhouette import rank_masks_by_clip, _CLIP_SCORE_FLOOR
    ranked_broad = rank_masks_by_clip(quality_passed, image_pil, label, clip_model, clip_processor, clip_device)
    if not ranked_broad:
        return {'saved': [], 'skipped': skipped_quality, 'reason': 'no masks after CLIP ranking'}
    top_n = ranked_broad[:_RERANK_TOP_N]
    reranked = rerank_by_tight_crop(top_n, image_pil, label, clip_model, clip_processor, clip_device)
    confident = [(m, broad, tight) for m, broad, tight in reranked if tight >= _CLIP_SCORE_FLOOR]
    skipped_confidence = len(reranked) - len(confident)
    if not confident:
        return {'saved': [], 'skipped': skipped_quality + skipped_confidence, 'reason': f'no masks above confidence floor {_CLIP_SCORE_FLOOR} (best tight score: {reranked[0][2]:.3f} for {len(reranked)} candidates)' if reranked else 'no candidates after re-ranking'}
    confident_pairs = [(m, tight) for m, _broad, tight in confident]
    deduped = _deduplicate_masks(confident_pairs, _IOU_DEDUP_THRESHOLD)
    deduped = deduped[:_MAX_OBJECTS_PER_SHOT]
    source_frame = f'frame:{frame_index}'
    saved_paths: list[str] = []
    if registration_keys is not None:
        if len(registration_keys) != len(deduped):
            raise ValueError('Explicit registration keys must match prepared extraction candidates')
        registrations = ResourceStore(project_path, registry, approved=approved).register_extractions([{**source_metadata, 'frame': frame_index, 'registration_key': key} for key in registration_keys])
        by_key = {key: instance_id for key, instance_id, created in registrations}
        instance_ids = [by_key[key] for key in registration_keys]
        for instance_id in instance_ids:
            binding = resource_locations.registered_instance(project_path, registry, instance_id)
            loaded_locations[instance_id] = resource_locations.current_location(project_path, binding, 'silhouettes', '')
    if len(deduped) != len(instance_ids):
        raise ValueError('Replacement candidate count must match explicitly reserved identities; reassignment is not inferred')
    publications = []
    timestamp = datetime.now(timezone.utc).isoformat()
    for candidate_index, (mask_dict, tight_score) in enumerate(deduped):
        broad_score = next((bs for m, bs, ts in reranked if m is mask_dict), 0.0)
        png_img = extract_object_png(image_pil, mask_dict)
        if png_img is None:
            continue
        png_name = 'silhouette.png'
        bbox = [int(v) for v in mask_dict.get('bbox', [])]
        meta: dict[str, Any] = {'schema_version': CATALOG_VERSION, 'media_type': media_type, 'filename': filename, 'filename_stem': filename_stem, 'media_id': media_id, 'shot_id': shot_id, 'frame': frame_index, 'label': label, 'field': field, 'confidence': round(float(tight_score), 6), 'confidence_broad': round(float(broad_score), 6), 'bbox': bbox, 'mask_area': int(mask_dict.get('area', 0)), 'frame_size': [frame_w, frame_h], 'sam_model': sam_model_name, 'frame_match_model': frame_model_name, 'source_frame': source_frame, 'png': png_name, 'timestamp': timestamp, 'assignment': active_assignment()}
        if recheck_source_json_path is not None:
            from services.silhouette_curation import SOURCE_RECHECK_STAGED, SOURCE_RECHECK_JOB_FIELD
            meta['assignment'] = {'state': ASSIGNMENT_INACTIVE, 'reason': SOURCE_RECHECK_STAGED, SOURCE_RECHECK_JOB_FIELD: {key: str(meta[key]) for key in ('media_type', 'media_id', 'shot_id', 'field')}}
        expected_revision = 0
        instance_id = instance_ids[candidate_index]
        binding = resource_locations.registered_instance(project_path, registry, instance_id)
        previous = loaded_locations[instance_id]
        if previous is not None:
            if not force:
                raise ValueError('Existing silhouette replacement requires explicit force and identity')
            if any((previous['record'].get(key) != meta[key] for key in ('field', 'label'))):
                raise ValueError('Coordinated reclassification relocation remains unsupported')
            expected_revision = previous['revision']
            meta = {**previous['record'], **meta, 'assignment': previous['record'].get('assignment', active_assignment())}
        meta.update(publication_contract='media-first-v1', resource_kind='silhouettes', instance_id=instance_id, png='silhouette.png')
        if resource_locations.annotation_commitment(project_path, filename, media_type, registry) != commitment:
            raise ValueError('Extraction annotation revision/hash conflict')
        paths = resource_locations.silhouette_destination(project_path, resource_locations.find_media(project_path, media_type, media_id=media_id), media_type, instance_id, field, label)
        png_path, json_path = (paths['image'], paths['metadata'])
        findings = validate_source_classification(project_path, meta, annotation_layout=annotation_layout, segmentation=True)
        if findings['state'] != 'valid':
            return {'saved': saved_paths, 'skipped': skipped_quality + skipped_confidence, 'reason': 'publication validation failed', 'validation': findings}
        from services.resource_publication import publish_silhouette
        publication = publish_silhouette(project_path, meta, png_img, registry=registry, approved=approved, expected_revision=expected_revision)
        publications.append(publication)
        saved_paths.append(str(png_path))
        continue
    if not saved_paths:
        return {'saved': [], 'skipped': skipped_quality + skipped_confidence, 'reason': 'PNG extraction failed for all masks'}
    try:
        from services.illustration_index import invalidate_index
        invalidate_index(project_path, 'silhouettes', media_type)
    except Exception:
        pass
    return {'saved': saved_paths, 'skipped': skipped_quality + skipped_confidence + (len(deduped) - len(saved_paths)), 'reason': 'ok', **{'publications': publications, 'instance_ids': list(instance_ids[:len(saved_paths)])}}


# ---------------------------------------------------------------------------
# Candidate search (reuses search infrastructure)
# ---------------------------------------------------------------------------

def _find_shot_candidates(
    project_path: str,
    label: str,
    field: str,
    media_type: str,
    scope_type: str,
    scope_value: str | None,
    limit: int = 200,
    limit_per_item: int = 10,
) -> list[dict]:
    """Return candidate shots containing *label* in *field* via search index."""
    from services.search import search_shots

    use_all = scope_type == "all"
    scopes = [scope_value] if (scope_type == "movie" and scope_value) else None

    result = search_shots(
        query=label,
        exact_concept=True,
        scopes=scopes,
        field=field,
        limit=limit,
        limit_per_item=limit_per_item,
        use_all=use_all,
        project_path=project_path,
        media_type=media_type,
    )
    return result.get("results", [])


# ---------------------------------------------------------------------------
# Per-movie extraction
# ---------------------------------------------------------------------------

def extract_registered_plan(project_path, extraction_plan, label, field, media_type="movie", *, registry, approved=False,
                            sam_model_name="sam3.pt", frame_model_name="clip-vit-base-patch32", force=False, verbose=False,
                            clip_model=None, clip_processor=None, clip_device=None, mask_generator=None, dry_run=False):
    from data.resource_storage import ResourceStore
    from data import resource_locations
    from data.media_id import parse_shot_id
    from services.resource_validation import validate_source_classification
    if not dry_run:
        ResourceStore(project_path, registry, approved=approved)
    if not isinstance(extraction_plan, dict) or not extraction_plan:
        raise ValueError("Registered extraction requires a nonempty explicit source/identity plan")
    sources = []
    for shot_id, identities in extraction_plan.items():
        if not isinstance(identities, dict) or set(identities) not in ({"instance_ids"}, {"registration_keys"}):
            raise ValueError("Each planned source requires either instance_ids or registration_keys")
        values = next(iter(identities.values()))
        if not isinstance(values, list) or not values or any(not isinstance(value, str) for value in values) or len(values) != len(set(values)):
            raise ValueError("Each planned identity list must be explicit, nonempty and distinct")
        if "registration_keys" in identities and any(len(key) != 64 or set(key) - set("0123456789abcdef") for key in values):
            raise ValueError("Registration keys must be explicit lowercase 64-hex values")
        media_id, _, _ = parse_shot_id(shot_id)
        media = resource_locations.find_media(project_path, media_type, media_id=media_id)
        commitment = resource_locations.annotation_commitment(project_path, media["filename"], media_type, registry)
        resource_locations.resolve_annotation(project_path, media["filename"], media_type, registry=registry)
        if commitment is None:
            raise ValueError("Planned extraction source has no annotation commitment")
        findings = validate_source_classification(project_path, {"media_type": media_type, "media_id": media_id, "filename": media["filename"],
                                                                 "shot_id": shot_id, "field": field, "label": label}, annotation_layout=commitment["layout"])
        if findings["state"] != "valid":
            raise ValueError("Planned source classification invalid: " + json.dumps(findings))
        for identity in identities.get("instance_ids", []):
            binding = resource_locations.registered_instance(project_path, registry, identity)
            if binding["shot_id"] != shot_id or binding["media_type"] != media_type:
                raise ValueError("Planned replacement identity belongs to another source")
            current = resource_locations.current_location(project_path, binding, "silhouettes", "")
            if current and (not force or any(current["record"].get(key) != value for key, value in (("field", field), ("label", label)))):
                raise ValueError("Planned replacement requires force and unchanged classification")
        sources.append((shot_id, media, identities))
    if dry_run:
        return {"total_shots": len(sources), "shots_saved": 0, "total_saved": 0, "total_skipped": 0, "failed": 0,
                "dry_run": True, "results": [{"shot_id": shot_id, "identities": identities, "filename": media["filename"]} for shot_id, media, identities in sources]}
    if clip_model is None:
        from services.frame_match import _load_clip_model
        clip_model, clip_processor, clip_device = _load_clip_model(project_path, frame_model_name)
    if mask_generator is None:
        from services.silhouette import load_sam_model
        mask_generator, sam_model_name, _ = load_sam_model(project_path, sam_model_name)
    summary = {"total_shots": len(sources), "shots_saved": 0, "total_saved": 0, "total_skipped": 0, "failed": 0, "results": []}
    for shot_id, media, identities in sources:
        result = extract_objects_for_shot(project_path, label, field, shot_id, media["filename"], media["media_id"], media_type,
                                         sam_model_name, frame_model_name, clip_model=clip_model, clip_processor=clip_processor,
                                         clip_device=clip_device, mask_generator=mask_generator, force=force, verbose=verbose,
                                         registry=registry, approved=approved, **identities)
        summary["results"].append(result)
        summary["total_saved"] += len(result["saved"])
        summary["shots_saved"] += bool(result["saved"])
        summary["total_skipped"] += result["skipped"]
        summary["failed"] += result.get("reason") not in ("ok", "cached") and not bool(result["saved"])
    return summary


def extract_catalog_for_movie(
    project_path: str,
    filename: str,
    media_id: str,
    label: str,
    field: str,
    media_type: str = "movie",
    sam_model_name: str = "sam3.pt",
    frame_model_name: str = "clip-vit-base-patch32",
    force: bool = False,
    verbose: bool = False,
    *,
    clip_model=None,
    clip_processor=None,
    clip_device=None,
    mask_generator=None,
    registry=None,
    approved=False,
    extraction_plan=None,
) -> dict:
    """Extract all catalog objects for *label* from one media item.

    Returns a summary dict:
      ``total_shots``  — number of candidate shots found
      ``shots_saved``  — shots that yielded at least one PNG
      ``total_saved``  — total PNG files written
      ``total_skipped``— total masks discarded
      ``failed``       — number of shots that hit an error
    """
    if registry is not None:
        from data.media_id import parse_shot_id
        if not extraction_plan or any(parse_shot_id(shot_id)[0] != media_id for shot_id in extraction_plan):
            raise ValueError("Registered movie extraction requires an exact same-media identity plan")
        return extract_registered_plan(project_path, extraction_plan, label, field, media_type, registry=registry, approved=approved,
                                       sam_model_name=sam_model_name, frame_model_name=frame_model_name, force=force, verbose=verbose,
                                       clip_model=clip_model, clip_processor=clip_processor, clip_device=clip_device, mask_generator=mask_generator)
    from services.illustration_index import invalidate_index
    invalidate_index(project_path, "silhouettes", media_type)

    if verbose:
        print(f"  [{filename}] Searching for '{label}' candidates…")

    candidates = _find_shot_candidates(
        project_path=project_path,
        label=label,
        field=field,
        media_type=media_type,
        scope_type="movie",
        scope_value=filename,  # filename is unambiguously matched by the search resolver
    )

    if not candidates:
        if verbose:
            print(f"  [{filename}] No candidates found for '{label}'.")
        return {
            "total_shots": 0,
            "shots_saved": 0,
            "total_saved": 0,
            "total_skipped": 0,
            "failed": 0,
        }

    if verbose:
        print(f"  [{filename}] {len(candidates)} candidate shot(s) for '{label}'.")

    # Pre-load CLIP once if not already provided, so all shots share one load
    if clip_model is None:
        from services.frame_match import _load_clip_model
        if verbose:
            print(f"  Loading CLIP model '{frame_model_name}'…")
        try:
            clip_model, clip_processor, clip_device = _load_clip_model(
                project_path, frame_model_name
            )
        except (ImportError, RuntimeError) as exc:
            raise RuntimeError(f"CLIP model load failed: {exc}") from exc

    total_saved  = 0
    shots_saved  = 0
    total_skipped = 0
    failed        = 0

    for candidate in candidates:
        shot_id        = candidate.get("shot_id", "")
        cand_filename  = candidate.get("filename") or filename
        if not shot_id:
            continue

        if verbose:
            score = candidate.get("score", 0)
            print(f"  [shot {shot_id}] score={score:.3f}")

        try:
            result = extract_objects_for_shot(
                project_path=project_path,
                label=label,
                field=field,
                shot_id=shot_id,
                filename=cand_filename,
                media_id=media_id,
                media_type=media_type,
                sam_model_name=sam_model_name,
                frame_model_name=frame_model_name,
                clip_model=clip_model,
                clip_processor=clip_processor,
                clip_device=clip_device,
                mask_generator=mask_generator,
                force=force,
                verbose=verbose,
            )
        except Exception as exc:
            if verbose:
                print(f"  [shot {shot_id}] ✗ {exc}")
            failed += 1
            continue

        n_saved = len(result.get("saved", []))
        total_saved   += n_saved
        total_skipped += result.get("skipped", 0)
        if n_saved > 0:
            shots_saved += 1
        elif result.get("reason") != "cached" and verbose:
            print(f"  [shot {shot_id}] no objects extracted: {result.get('reason')}")

    return {
        "total_shots":   len(candidates),
        "shots_saved":   shots_saved,
        "total_saved":   total_saved,
        "total_skipped": total_skipped,
        "failed":        failed,
    }


# ---------------------------------------------------------------------------
# Corpus-wide extraction
# ---------------------------------------------------------------------------

def extract_catalog_for_all(
    project_path: str,
    label: str,
    field: str,
    media_type: str = "movie",
    sam_model_name: str = "sam3.pt",
    frame_model_name: str = "clip-vit-base-patch32",
    force: bool = False,
    verbose: bool = False,
    on_item_done=None,
) -> dict:
    """Extract catalog objects for *label* across the entire corpus.

    *on_item_done* is an optional callback ``(filename, summary, exc)`` called
    after each media item finishes (similar to palette and motif batch API).

    Returns an aggregate summary dict:
      ``total_files``     — number of media items processed
      ``total_shots``     — total candidate shots across all items
      ``total_saved``     — total PNG files written
      ``total_skipped``   — total masks discarded
      ``total_failed``    — total shot-level errors
    """
    from data.metadata import get_metadata
    from data.media_id import compute_media_id
    from services.silhouette import load_sam_model
    from services.frame_match import _load_clip_model

    entries = get_metadata(project_path, media_type=media_type)
    if not entries:
        return {
            "total_files": 0,
            "total_shots": 0,
            "total_saved": 0,
            "total_skipped": 0,
            "total_failed": 0,
        }

    # Pre-load models once for all items
    if verbose:
        print(f"Loading CLIP model '{frame_model_name}'…")
    try:
        clip_model, clip_processor, clip_device = _load_clip_model(
            project_path, frame_model_name
        )
    except (ImportError, RuntimeError) as exc:
        raise RuntimeError(f"CLIP model load failed: {exc}") from exc

    if verbose:
        print(f"Loading SAM3 model '{sam_model_name}'…")
    try:
        mask_generator, effective_sam_name, _ = load_sam_model(project_path, sam_model_name)
    except (ImportError, FileNotFoundError, RuntimeError) as exc:
        raise RuntimeError(f"SAM3 model load failed: {exc}") from exc

    total_files  = 0
    total_shots  = 0
    total_saved  = 0
    total_skipped = 0
    total_failed  = 0

    for entry in entries:
        filename = entry.get("filename")
        if not filename:
            continue

        media_id = compute_media_id(entry, media_type)
        total_files += 1

        exc_caught = None
        summary: dict = {}
        try:
            summary = extract_catalog_for_movie(
                project_path=project_path,
                filename=filename,
                media_id=media_id,
                label=label,
                field=field,
                media_type=media_type,
                sam_model_name=effective_sam_name,
                frame_model_name=frame_model_name,
                force=force,
                verbose=verbose,
                clip_model=clip_model,
                clip_processor=clip_processor,
                clip_device=clip_device,
                mask_generator=mask_generator,
            )
            total_shots   += summary.get("total_shots", 0)
            total_saved   += summary.get("total_saved", 0)
            total_skipped += summary.get("total_skipped", 0)
            total_failed  += summary.get("failed", 0)
        except Exception as exc:
            exc_caught = exc
            if verbose:
                print(f"  [{filename}] ✗ {exc}")
            total_failed += 1

        if on_item_done is not None:
            try:
                on_item_done(filename, summary, exc_caught)
            except Exception:
                pass

    # Mark this (field, label) pair as fully scanned so future runs can skip it.
    # Only mark when there were no failures (a partial run should be retried).
    if total_failed == 0:
        mark_label_scanned(project_path, media_type, field, label)

    return {
        "total_files":   total_files,
        "total_shots":   total_shots,
        "total_saved":   total_saved,
        "total_skipped": total_skipped,
        "total_failed":  total_failed,
    }


# ---------------------------------------------------------------------------
# Catalog scanning
# ---------------------------------------------------------------------------

@project_iterator
def iter_catalog(project_path: str, media_type: str = "movie", label: str | None = None,
                 filename_stem: str | None = None, *, include_history: bool = False, registry=None):
    """Yield registered publications; historical assignment access is explicit."""
    from services.resource_resolution import indexed_publications
    if not registry:
        raise ValueError("Silhouette discovery requires a canonical registry")
    for record in indexed_publications(project_path, "silhouettes", media_type, registry=registry):
        if not include_history and assignment_state_for_record(record) != ASSIGNMENT_ACTIVE:
            continue
        if (label is None or record["label"] == label) and (filename_stem is None or record["filename_stem"] == filename_stem):
            yield record


@project_operation
def scan_catalog(project_path: str, media_type: str = "movie", label: str | None = None,
                 filename_stem: str | None = None, *, include_history: bool = False, registry=None) -> list[dict]:
    return list(iter_catalog(project_path, media_type, label, filename_stem,
                             include_history=include_history, registry=registry))


@project_operation
def backfill_scanned_from_catalog(project_path: str, media_type: str = "movie", *, registry=None) -> dict:
    """Recover disposable processing markers from current registered publications."""
    pairs = {(record["field"], record["label"]) for record in iter_catalog(project_path, media_type, registry=registry)}
    written = already = 0
    for field, label in sorted(pairs):
        if is_label_scanned(project_path, media_type, field, label):
            already += 1
        else:
            mark_label_scanned(project_path, media_type, field, label)
            written += 1
    return {"written": written, "already": already, "pairs": sorted(pairs)}


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

def audit_catalog(
    project_path: str,
    media_type: str = "movie",
    label: str | None = None,
    filename_stem: str | None = None,
) -> dict:
    """Return a summary of the catalog state.

    Returns a dict:
      ``total_objects``    — total PNG/JSON pairs found
      ``labels``           — {label: count} mapping
      ``media_items``      — {filename_stem: count} mapping
      ``by_label``         — sorted list of (label, count) tuples
      ``errors``           — number of unreadable JSON files
    """
    records = scan_catalog(
        project_path, media_type=media_type, label=label, filename_stem=filename_stem, include_history=True
    )

    labels: dict[str, int] = {}
    items: dict[str, int]  = {}
    errors = 0

    for r in records:
        if "error" in r:
            errors += 1
            continue
        lbl  = r.get("label", r.get("path").parent.name if isinstance(r.get("path"), Path) else "?")
        stem = r.get("filename_stem", "?")
        labels[lbl]  = labels.get(lbl, 0) + 1
        items[stem]  = items.get(stem, 0) + 1

    return {
        "total_objects": len(records) - errors,
        "labels":        labels,
        "media_items":   items,
        "by_label":      sorted(labels.items(), key=lambda t: -t[1]),
        "errors":        errors,
    }


# ---------------------------------------------------------------------------
# Clear / delete
# ---------------------------------------------------------------------------

@project_operation
def clear_catalog(project_path: str, media_type: str='movie', label: str | None=None, filename_stem: str | None=None, dry_run: bool=False, *, registry=None) -> dict:
    """Plan registered pairs matching the filters; physical retirement is deferred."""
    if not registry:
        raise ValueError('Canonical resource operation requires a registry')
    from services.resource_resolution import indexed_publications
    records = indexed_publications(project_path, 'silhouettes', media_type, registry=registry)
    selected = [record for record in records if (label is None or record['label'] == label) and (filename_stem is None or record['filename_stem'] == filename_stem)]
    if not dry_run:
        raise ValueError('Registered silhouette retirement requires controlled lifecycle commits; physical deletion is deferred')
    return {'deleted_files': len(selected) * 2, 'deleted_dirs': 0, 'dry_run': True, 'resources': [{'instance_id': record['instance_id'], 'metadata': record['path'], 'image': record['output_png']} for record in selected]}
