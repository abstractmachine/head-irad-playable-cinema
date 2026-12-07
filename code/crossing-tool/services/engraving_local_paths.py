"""Artifact paths inside an explicitly reserved generation-run directory."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

LOCAL_ENGRAVING_SCHEMA_VERSION = "1"
LOCAL_MODE = "local"

# Explicit lifecycle states stored in run.json["status"].
RUN_STATUSES = ("pending", "running", "rejected", "needs_review", "failed")










def output_filename(source_json: str | Path, record: dict) -> str:
    """Return ``<title_stub>-<frame_id>-<object_id>-local.png``."""
    source_json = Path(source_json)
    filename_stem = record.get("filename_stem") or Path(record.get("filename", "unknown")).stem

    title_stub = re.sub(r"[{(][^})]*[})]", "", filename_stem).strip()
    title_stub = re.sub(r"[^a-zA-Z0-9]+", "_", title_stub).strip("_").lower() or "unknown"

    frame = record.get("frame")
    frame_id = f"f{int(frame):06d}" if frame is not None else "f000000"

    return f"{title_stub}-{frame_id}-{source_json.stem}-{LOCAL_MODE}.png"








def _paths_for_dir(base: Path, source_json: str | Path, record: dict) -> dict:
    return {
        "dir": base,
        "evidence_dir": base / "evidence",
        "evidence_subject": base / "evidence" / "subject.png",
        "evidence_mask": base / "evidence" / "mask.png",
        "repair_png": base / "01-repair.png",
        "raw_engraving_png": base / "02-engraving-raw.png",
        "final_png": base / "03-engraving-alpha.png",
        "named_png": base / output_filename(source_json, record),
        "run_json": base / "run.json",
    }
















def is_complete(paths: dict) -> bool:
    """Return True when a finished run already exists at *paths*."""
    return paths["run_json"].is_file() and paths["final_png"].is_file()
