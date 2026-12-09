"""Batch engraving generation service.

Scans the silhouette catalog for objects marked ``human_best=true`` and
generates missing engravings for them.  Supports three modes:

- ``"isolated"`` — generate the isolated engraving only.
- ``"frame"``     — generate the full-frame engraving only.
- ``"both"``      — generate isolated first, then frame, for each target.

Usage::

    from services.engraving_batch import (
        scan_best_silhouettes,
        batch_generate_engravings,
    )

    targets = scan_best_silhouettes(project_path, media_type="movie")
    summary = batch_generate_engravings(
        project_path,
        targets,
        mode="both",
        force=False,
    )
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from tool.project_access import project_operation

from services.silhouette_catalog import assignment_state_for_record


# ---------------------------------------------------------------------------
# Scanning for best silhouettes
# ---------------------------------------------------------------------------

@project_operation
def query_pending_silhouettes(project_path, media_type="movie", *, mode="frame",
                             label=None, count_only=False, registry=None) -> dict:
    """Query pending canonical relationships; counts never consume resource payloads."""
    from data.resource_storage import registry_lock
    from services.illustration_index import ALL_MEDIA, MEDIA_TYPES, load_index, query_page

    with registry_lock(project_path, registry):
        scopes = MEDIA_TYPES if media_type == ALL_MEDIA else (media_type,)
        count = 0
        for scope in scopes:
            state = load_index(project_path, "silhouettes", scope)
            if state["status"] != "ready":
                raise ValueError(
                    f"Pending count unavailable: {scope} silhouette index is {state['status']}. "
                    + (state.get("error") or "Generation can still read current canonical markings.")
                )
            count += state["count"]
        result = query_page(
            project_path, "silhouettes", media_type, human_best=True,
            engraved=False, engraving_mode=mode, label=label,
            include_records=not count_only, limit=max(1, count),
        )
        if result["status"] != "ready":
            raise ValueError(result.get("error") or "Pending silhouette index changed during selection")
        return result


@project_operation
def scan_best_silhouettes(project_path: str, media_type: str='movie', label: str | None=None, *, registry=None, pending_mode=None) -> list[dict]:
    """Return catalog objects that are marked ``human_best=true``.

    Parameters
    ----------
    project_path:
        Absolute path to the crossing project directory.
    media_type:
        ``"movie"`` or ``"gameplay"``.
    label:
        Optional label filter (e.g. ``"horse"``).  When ``None`` all labels
        are scanned.

    Returns
    -------
    list[dict]
        Each entry has keys:
        ``path`` (Path), ``meta`` (dict), ``media_type``, ``label``.
    """
    if not registry:
        raise ValueError('Canonical operation requires a registry')
    if pending_mode is not None:
        from services.illustration_index import load_index
        if load_index(project_path, "silhouettes", media_type)["status"] == "ready":
            records = query_pending_silhouettes(
                project_path, media_type, mode=pending_mode, label=label, registry=registry,
            )["records"]
            return [{"path": Path(record["path"]), "meta": record,
                     "media_type": media_type, "label": record["label"]} for record in records]
    from services.resource_resolution import indexed_publications
    records = [record for record in indexed_publications(project_path, 'silhouettes', media_type, registry=registry)
               if assignment_state_for_record(record) == 'active' and record.get('human_best')
               and (label is None or record['label'] == label)]
    if pending_mode is not None:
        from services.engraving_paths import engraving_is_generated
        records = [record for record in records if not engraving_is_generated(
            project_path, record["path"], record, pending_mode,
        )]
    return [{'path': Path(record['path']), 'meta': record, 'media_type': media_type,
             'label': record['label']} for record in records]


# ---------------------------------------------------------------------------
# Batch generation
# ---------------------------------------------------------------------------

@project_operation
def batch_generate_engravings(
    project_path: str,
    targets: list[dict],
    *,
    mode: str = "isolated",
    model: str = "gpt-image-2",
    size: str = "1024x1024",
    force: bool = False,
    verbose: bool = False,
    on_item_done: Callable[[dict, dict | list, Exception | None], None] | None = None,
    registry=None,
    approved: bool = False,
    publish_selected: bool = False,
    expected_revision: int = 0,
) -> dict:
    """Generate engravings for a list of catalog targets.

    Parameters
    ----------
    project_path:
        Absolute path to the crossing project directory.
    targets:
        Output of :func:`scan_best_silhouettes` — list of dicts with ``path``
        and ``meta`` keys.
    mode:
        ``"isolated"``, ``"frame"``, or ``"both"``.
    model:
        OpenAI model name.
    size:
        Output image size string.
    force:
        Regenerate even if already done.
    verbose:
        Print progress to stdout.
    on_item_done:
        Optional callback called after each target with
        ``(target, result, exc)``.  ``result`` is a dict (single mode) or
        list (both); ``exc`` is ``None`` on success.

    Returns
    -------
    dict
        ``generated``, ``skipped``, ``failed``, ``total`` counts.
    """
    from services.engraving_generate_openai import generate_engraving_openai
    from data.resource_storage import ResourceStore
    ResourceStore(project_path, registry, approved=approved)

    generated = 0
    skipped = 0
    failed = 0

    for target in targets:
        source_json = target["path"]
        from services.resource_resolution import resolve_source_silhouette
        source = resolve_source_silhouette(project_path, source_json, registry=registry)
        source_json, meta = source["metadata"], source["record"]
        label = target.get("label", meta.get("label", "?"))

        if verbose:
            print(f"  gen   {source_json.stem}  [{label}]  mode={mode}")

        try:
            result = generate_engraving_openai(
                project_path,
                source_json,
                mode=mode,
                model=model,
                size=size,
                force=force,
                registry=registry,
                approved=approved,
                publish_selected=publish_selected,
                expected_revision=expected_revision,
            )
            generated += 1
            if on_item_done:
                on_item_done(target, result, None)
        except Exception as exc:
            failed += 1
            if verbose:
                print(f"  fail  {source_json.stem}  [{label}]: {exc}")
            if on_item_done:
                on_item_done(target, {}, exc)

    return {
        "generated": generated,
        "skipped": skipped,
        "failed": failed,
        "total": len(targets),
    }
