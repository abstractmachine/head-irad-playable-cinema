"""Human-best selection persistence for silhouette curation."""

from __future__ import annotations

from pathlib import Path
import json
from tool.project_access import project_operation

HUMAN_BEST_FIELD = "human_best"


def label_bucket(label: str) -> str:
    """Return the alphabetical bucket key for *label*.

    Returns the uppercase first letter, or ``'#'`` for non-letter labels.

    >>> label_bucket("horse")
    'H'
    >>> label_bucket("123")
    '#'
    >>> label_bucket("")
    '#'
    """
    if not label:
        return "#"
    first = label[0].upper()
    return first if first.isalpha() else "#"


@project_operation
def set_human_best(json_path: str | Path, *, project_path, human_best: bool = True,
                   registry=None, approved=False, expected_revision=None) -> dict:
    """Commit artistic selection without changing the registered image or identity."""
    from services.resource_resolution import resolve_silhouette, resolve_engraving
    from services.resource_publication import publish_resource

    json_path = Path(json_path).resolve()
    identity = json.loads(json_path.read_text(encoding="utf-8"))
    kind = identity["resource_kind"]
    if kind == "silhouettes":
        current = resolve_silhouette(project_path, identity["instance_id"], registry=registry, active_only=False)
    elif kind == "engravings":
        current = resolve_engraving(project_path, identity["source_instance_id"], identity["mode"],
                                    registry=registry, active_only=False)
    else:
        raise ValueError("Selection requires a silhouette or engraving publication")
    if json_path != current["metadata"]:
        raise ValueError("Selection target is not the exact committed publication")
    data = dict(current["record"])
    if human_best:
        data[HUMAN_BEST_FIELD] = True
    else:
        data.pop(HUMAN_BEST_FIELD, None)
    revision = current["revision"]
    if expected_revision is not None and expected_revision != revision:
        raise ValueError("Location revision changed")
    if data != current["record"]:
        result = publish_resource(
            project_path, registry, current["instance_id"], kind, data, current["image"],
            mode=identity.get("mode", ""), expected_revision=revision, approved=approved, _selection_only=True,
        )
        revision = result["revision"]
    return {**data, "path": current["metadata"], "output_png": current["image"],
            "location_revision": revision}


def clear_human_best_for_label(
    all_label_records: list[dict],
    except_path: str | Path | None = None,
    **context,
) -> None:
    """Clear ``human_best`` from every record in a label group, optionally excluding one.

    Only records that currently have ``human_best: true`` are written to disk.
    In-memory record dicts are updated in place.

    Parameters
    ----------
    all_label_records:
        Full list of catalog records for the target label (across all films).
    except_path:
        JSON file path to leave untouched.  Pass the target record's path when
        transferring the best marker to a new object.
    """
    except_str = str(except_path) if except_path else None
    for rec in all_label_records:
        if not rec.get(HUMAN_BEST_FIELD):
            continue
        rec_path = rec.get("path")
        if rec_path is None:
            continue
        if except_str and str(rec_path) == except_str:
            continue
        unmark_best(rec, **context)


def mark_best(target_rec: dict, all_label_records: list[dict] | None = None, **context) -> bool:
    """Mark *target_rec* as human-best.

    Multiple objects in the same label group can be marked simultaneously —
    this call does NOT clear other records' ``human_best`` flags.
    Publication errors propagate; in-memory selection changes only after commit.
    """
    target_path = target_rec.get("path")
    if not target_path:
        raise ValueError("Selection requires a committed resource path")
    result = set_human_best(target_path, human_best=True,
                            expected_revision=target_rec.get("location_revision"), **context)
    target_rec.update(result)
    return True


def unmark_best(rec: dict, **context) -> bool:
    """Remove the ``human_best`` marker from *rec*.

    Updates both the in-memory dict and the on-disk JSON.
    Returns ``True`` if a marker was present (and removed), ``False`` otherwise.
    """
    if not rec.get(HUMAN_BEST_FIELD):
        return False
    result = set_human_best(rec["path"], human_best=False,
                            expected_revision=rec.get("location_revision"), **context)
    rec.pop(HUMAN_BEST_FIELD, None)
    rec.update(result)
    return True


def find_best_in_records(records: list[dict]) -> int:
    """Return the index of the first record with ``human_best=True``, or ``-1``."""
    for i, rec in enumerate(records):
        if rec.get(HUMAN_BEST_FIELD):
            return i
    return -1
