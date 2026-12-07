"""Canonical engraving paths and explicit metadata reads."""

from __future__ import annotations

import json
import re
from pathlib import Path

ENGRAVING_SCHEMA_VERSION = "2"
ENGRAVING_MODES = ("isolated", "frame")

# Explicit lifecycle states stored in engraving.json["status"].
ENGRAVING_STATUSES = ("pending", "generating", "generated", "failed")


def _safe_part(value: str) -> str:
    value = str(value or "").strip()
    value = re.sub(r"[^a-zA-Z0-9._(){} -]+", "_", value)
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"_+", "_", value)
    return value.strip(" ._") or "unknown"


def _safe_label(label: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", str(label or "").lower().strip()) or "unknown"


def label_folder_for_source(source_json: str | Path, meta: dict) -> str:
    from data.resource_locations import label_slug
    return label_slug(meta["label"])


def resolve_silhouette_png(source_json: str | Path, meta: dict) -> Path:
    """Resolve an explicitly described sibling image, including historical evidence."""
    from data.resource_locations import component
    source = Path(source_json)
    candidates = ([source.parent / component(meta["png"])] if meta.get("png") else []) + [source.with_suffix(".png")]
    for candidate in candidates:
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    raise FileNotFoundError("Missing silhouette PNG: " + str(source))


def engraving_dir_for_source(project_path: str, source_json: str | Path, meta: dict, mode: str = "isolated") -> Path:
    return engraving_paths(project_path, source_json, meta, mode)["dir"]


def engraving_output_filename(source_json: str | Path, meta: dict, mode: str) -> str:
    from data.resource_locations import MODES
    if mode not in MODES:
        raise ValueError("Unsupported engraving mode")
    return f"engraving-{mode}.png"


def engraving_paths(project_path: str, source_json: str | Path, meta: dict, mode: str = "isolated") -> dict[str, Path]:
    """Construct only media-first destinations from immutable source identity."""
    from data.resource_locations import engraving_destination, find_media
    media_type = meta["media_type"]
    media = find_media(project_path, media_type, media_id=meta["media_id"])
    paths = engraving_destination(project_path, media, media_type, meta["instance_id"], meta["field"], meta["label"], mode)
    return {"dir": paths["dir"], "metadata": paths["metadata"], "engraving_png": paths["image"],
            "request": paths["dir"] / f"request-{mode}.json", "raw_png": paths["dir"] / f"raw-{mode}.png"}


def read_engraving_meta(eng_json_path: Path) -> dict | None:
    """Pure JSON lookup: never infer status, write metadata, or repair a run."""
    try:
        metadata = json.loads(Path(eng_json_path).read_text(encoding="utf-8"))
        return metadata if isinstance(metadata, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _project_rel(project_path: str, path_value: str | Path | None) -> str | None:
    """Return a project-relative path when possible, otherwise preserve it."""
    if not path_value:
        return None
    path = Path(path_value)
    if not path.is_absolute():
        return str(path)
    try:
        return str(path.resolve().relative_to(Path(project_path).resolve()))
    except ValueError:
        return str(path)

def engraving_status(
    project_path: str,
    source_json: str | Path,
    meta: dict,
    mode: str = "isolated",
) -> str | None:
    """Return the explicit lifecycle status from ``engraving.json``.

    Returns ``None`` when no engraving exists for the given mode.
    Does not repair missing, legacy or interrupted status.
    """
    paths = engraving_paths(project_path, source_json, meta, mode)
    eng_meta = read_engraving_meta(paths["metadata"])
    return eng_meta.get("status") if eng_meta is not None else None


def engraving_is_generated(
    project_path: str,
    source_json: str | Path,
    meta: dict,
    mode: str = "isolated",
) -> bool:
    """Return ``True`` when the engraving has status ``"generated"``."""
    return engraving_status(project_path, source_json, meta, mode) == "generated"
