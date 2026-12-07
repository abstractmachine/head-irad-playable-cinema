"""Publish registered generation runs through the canonical resource publication service."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from tool.project_access import project_operation

# Re-exported: the canonical mode is a property of the run's evidence config.
from services.engraving_local_config import canonical_mode  # noqa: F401

GENERATION_SERVICE = "qwen-local"

# Review states carried as a top-level scalar in engraving.json.  They land in
# the index payload automatically, so no index schema change is needed.
REVIEW_STATES = ("needs_review", "accepted", "rejected")

# A run whose automatic gates rejected it is never publishable.
_UNPUBLISHABLE = "rejected"


class PublicationError(RuntimeError):
    """Raised when a run cannot be published as a canonical Illustration."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _relative_to_project(project_path: Path, path: Path) -> str:
    try:
        return str(Path(path).relative_to(project_path))
    except ValueError:
        return str(path)


def existing_publication(engraving_json: Path) -> dict | None:
    """Return an already-published ``engraving.json`` payload, if any."""
    if not engraving_json.is_file():
        return None
    try:
        return json.loads(engraving_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def build_engraving_metadata(
    project_path: str | Path,
    run: dict,
    *,
    mode: str,
    output_png: Path,
    review_state: str,
) -> dict:
    """Return the canonical ``engraving.json`` payload for a local run.

    Mirrors the provider pipeline's structure so a consumer cannot tell the
    backends apart except by reading ``generation.service``.
    """
    project_path = Path(project_path)
    provenance = run.get("provenance", {})
    model = run.get("model", {})
    inputs = run.get("inputs", {})

    evidence_frames = [inputs["source_frame"]] if inputs.get("source_frame") else []
    evidence_frames.extend(inputs.get("context_frames") or [])

    return {
        "schema_version": "2",
        "status": "generated",
        "mode": mode,
        # Scalars, so services.illustration_index copies them into the payload.
        # The nested "generation" dict is authoritative but, being a dict, is
        # not carried into the index record.
        "review_state": review_state,
        "generation_service": GENERATION_SERVICE,
        "silhouette": {
            "label": provenance.get("label"),
            "field": provenance.get("field"),
            "media_type": provenance.get("media_type"),
            "filename": provenance.get("filename"),
            "filename_stem": provenance.get("filename_stem"),
            "media_id": provenance.get("media_id"),
            "shot_id": provenance.get("shot_id"),
            "frame": provenance.get("frame"),
        },
        "source": {
            "silhouette_json": _relative_to_project(project_path, Path(run["source_json"])),
            "silhouette_png": _relative_to_project(project_path, Path(inputs["silhouette_png"])),
            "source_frame": (
                _relative_to_project(project_path, Path(inputs["source_frame"]))
                if inputs.get("source_frame") else None
            ),
            # Forward-compatible: a future evidence stage may select several
            # frames from the same shot; the list already carries them.
            "evidence_frames": [
                _relative_to_project(project_path, Path(p)) for p in evidence_frames
            ],
        },
        "generation": {
            "service": GENERATION_SERVICE,
            "model": model.get("pipeline_repo"),
            "model_license": model.get("pipeline_license"),
            "transformer_backend": model.get("transformer_backend"),
            "seed": run.get("seed"),
            "created": _now(),
        },
        "output_png": _relative_to_project(project_path, output_png),
        "provenance": {
            "run_json": _relative_to_project(project_path, Path(run["run_json"])),
            "total_seconds": run.get("total_seconds"),
            "peak_vram_bytes": run.get("peak_vram_bytes"),
            "stages": [stage.get("stage") for stage in run.get("stages", [])],
            "validation_status": (run.get("validation") or {}).get("status"),
        },
    }


@project_operation
def publish_run(project_path: str | Path, run: dict, config: dict, *, force: bool=False, registry=None, approved: bool=False, expected_revision: int | None=None) -> dict:
    """Publish a completed local run as a canonical Illustration.

    Returns a dict describing what happened, with ``published`` False and a
    ``reason`` when publication was intentionally skipped.
    """
    project_path = Path(project_path)
    validation = run.get('validation') or {}
    review_state = validation.get('status') or _UNPUBLISHABLE
    if review_state == _UNPUBLISHABLE:
        return {'published': False, 'reason': 'automatic gates rejected this run; it is not publishable', 'review_state': review_state}
    if not registry:
        raise ValueError('Canonical operation requires a registry')
    reservation = run.get('generation_run')
    if not isinstance(reservation, dict) or reservation.get('provider') != 'local' or reservation.get('mode') != run.get('mode') or (expected_revision is None):
        raise PublicationError('Registered local publication requires an exact completed local run and loaded publication revision')
    from services.resource_publication import publish_registered_engraving_run
    result = publish_registered_engraving_run(project_path, registry, reservation['instance_id'], 'local', reservation['number'], approved=approved, expected_revision=expected_revision)
    return {**result, 'engraving_json': str(result['metadata']), 'engraving_png': str(result['image']), 'mode': reservation['mode']}


def set_review_state(engraving_json: str | Path, review_state: str, *, project_path=None, registry=None, approved=False, expected_revision=None) -> dict:
    """Record a human review decision on a published engraving.

    Uses the loaded publication revision and the canonical edit transaction.
    """
    if review_state not in REVIEW_STATES:
        raise PublicationError(
            f"Unknown review state {review_state!r}. Valid: {', '.join(REVIEW_STATES)}"
        )

    if project_path is None:
        raise PublicationError("Registered review requires explicit project context")
    if registry is None:
        from tool.project_access import canonical_registry
        registry = canonical_registry(project_path)
    engraving_json = Path(engraving_json)
    metadata = existing_publication(engraving_json)
    if metadata is None:
        raise PublicationError(f"Not a published engraving: {engraving_json}")
    from services.resource_resolution import resolve_engraving
    current = resolve_engraving(project_path, metadata.get("source_instance_id") or metadata.get("instance_id"), metadata.get("mode"), registry=registry, active_only=False)
    if engraving_json.resolve() != current["metadata"]:
        raise PublicationError("Registered review target is not the exact committed publication")
    if expected_revision is None:
        raise PublicationError("Registered review lifecycle commits require the explicitly loaded publication revision")
    from services.resource_publication import publish_resource
    metadata = {**current["record"], "review_state": review_state, "reviewed_at": _now()}
    publish_resource(project_path, registry, current["instance_id"], "engravings", metadata, current["image"], mode=metadata["mode"],
                     expected_revision=expected_revision, approved=approved, _review_only=True)
    return metadata
