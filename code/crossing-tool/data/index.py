"""Index services: serialization of annotation items for embedding pipelines.

This module provides utilities for converting annotation JSON items into
plain-text representations suitable for downstream indexing and embedding.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tool.project_access import project_operation


def load_mapping(project_path: str) -> dict:
    """Load the serialization mapping from <project>/preferences/data/mapping.yaml.

    Returns the contents of the top-level ``mapping`` key in the YAML file.

    Raises:
        FileNotFoundError: If the YAML file does not exist at the expected path.
        ValueError: If the YAML structure is missing the required ``mapping`` key.
    """
    mapping_path = Path(project_path) / "preferences" / "data" / "mapping.yaml"
    if not mapping_path.exists():
        raise FileNotFoundError(f"Mapping file not found: {mapping_path}")

    try:
        import yaml
    except ImportError as exc:
        raise ImportError(
            "PyYAML is required for mapping support. Install with: pip install pyyaml"
        ) from exc

    with mapping_path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if not isinstance(raw, dict) or "mapping" not in raw:
        raise ValueError(
            f"Invalid mapping YAML at {mapping_path}: "
            "expected a top-level 'mapping' key"
        )

    return raw["mapping"]


def _load_fields_yaml(project_path: str) -> dict:
    """Read preferences/data/fields.yaml and return the parsed dict.

    Returns an empty dict when the file does not exist (callers that need the
    file to be present must check themselves).  Raises ImportError when PyYAML
    is not installed.
    """
    fields_path = Path(project_path) / "preferences" / "data" / "fields.yaml"
    if not fields_path.exists():
        return {}
    try:
        import yaml
    except ImportError as exc:
        raise ImportError(
            "PyYAML is required. Install with: pip install pyyaml"
        ) from exc
    with fields_path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw if isinstance(raw, dict) else {}


def _save_fields_yaml(project_path: str, data: dict) -> None:
    """Write *data* to preferences/data/fields.yaml, creating the directory as needed."""
    try:
        import yaml
    except ImportError as exc:
        raise ImportError(
            "PyYAML is required. Install with: pip install pyyaml"
        ) from exc
    from data.annotate import atomic_write_text
    fields_path = Path(project_path) / "preferences" / "data" / "fields.yaml"
    fields_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(fields_path, yaml.dump(data, default_flow_style=False, allow_unicode=True))


def load_fields(project_path: str) -> list[str]:
    """Load the display field list from <project>/preferences/data/fields.yaml.

    Returns the ordered list of field names under the top-level ``fields`` key.

    Raises:
        FileNotFoundError: If the YAML file does not exist.
        ValueError: If the YAML structure is missing the required ``fields`` key.
    """
    fields_path = Path(project_path) / "preferences" / "data" / "fields.yaml"
    if not fields_path.exists():
        raise FileNotFoundError(f"Fields file not found: {fields_path}")

    raw = _load_fields_yaml(project_path)

    if "fields" not in raw:
        raise ValueError(
            f"Invalid fields YAML at {fields_path}: "
            "expected a top-level 'fields' key"
        )

    return list(raw["fields"])


def save_fields(project_path: str, fields: list[str]) -> None:
    """Write an ordered field list to the ``fields`` key in fields.yaml.

    Other keys in the file (e.g. ``atomic``) are preserved.
    """
    data = _load_fields_yaml(project_path)
    data["fields"] = fields
    _save_fields_yaml(project_path, data)


def load_atomic_fields(project_path: str) -> list[str]:
    """Load atomic label fields from the ``atomic`` key in fields.yaml.

    The ``atomic`` key lists annotation fields whose values are atomic labels
    (not free text) and should be comma-split and quote-stripped at write time.

    Returns an empty list when the key is absent — callers should treat this as
    "no normalization configured" rather than applying any hardcoded defaults.

    Raises:
        FileNotFoundError: If fields.yaml does not exist.
        ImportError: If PyYAML is not installed.
    """
    fields_path = Path(project_path) / "preferences" / "data" / "fields.yaml"
    if not fields_path.exists():
        raise FileNotFoundError(f"Fields file not found: {fields_path}")
    raw = _load_fields_yaml(project_path)
    return list(raw.get("atomic", []))


def save_atomic_fields(project_path: str, fields: list[str]) -> None:
    """Write the atomic label fields list to the ``atomic`` key in fields.yaml.

    Other keys in the file (e.g. ``fields``) are preserved.
    """
    data = _load_fields_yaml(project_path)
    data["atomic"] = fields
    _save_fields_yaml(project_path, data)


def load_vocabulary_fields(project_path: str) -> list[str]:
    """Load the vocabulary allowlist from the ``vocabulary`` key in fields.yaml.

    The ``vocabulary`` key lists annotation fields that should be enumerated by
    ``crossing search vocabulary`` and included in the vocabulary cache.
    Free-text fields like ``description`` and ``text`` should be excluded.

    Returns an empty list when the key is absent.

    Raises:
        FileNotFoundError: If fields.yaml does not exist.
    """
    fields_path = Path(project_path) / "preferences" / "data" / "fields.yaml"
    if not fields_path.exists():
        raise FileNotFoundError(f"Fields file not found: {fields_path}")
    raw = _load_fields_yaml(project_path)
    return list(raw.get("vocabulary", []))


def save_vocabulary_fields(project_path: str, fields: list[str]) -> None:
    """Write the vocabulary allowlist to the ``vocabulary`` key in fields.yaml.

    Other keys in the file (e.g. ``fields``, ``atomic``) are preserved.
    """
    data = _load_fields_yaml(project_path)
    data["vocabulary"] = fields
    _save_fields_yaml(project_path, data)


def _get_serialized_field_value(item: dict, field: str) -> Any:
    """Return the serializable value for *field* from *item*.

    Most fields are read directly from ``item["shot"]["annotation"]``.
    Virtual fields whose data lives outside the annotation block are
    handled here so that ``mapping.yaml`` remains the single source of
    truth for what appears in annotation-embedding text.

    Virtual field mappings
    ----------------------
    ``motif`` → ``item["shot"]["motif"]`` as a plain string (canonical form
                after ``crossing index motif attach`` or motif generation).
                Also accepts the legacy dict forms with keys ``value``,
                ``motif``, ``word``, or ``label`` for backward compatibility.
    """
    shot = item.get("shot", {})
    annotation = shot.get("annotation", {})

    if field == "motif":
        motif = shot.get("motif")
        if isinstance(motif, dict):
            return (
                motif.get("value")
                or motif.get("motif")
                or motif.get("word")
                or motif.get("label")
            )
        if isinstance(motif, str):
            return motif
        return None

    return annotation.get(field)


def serialize_annotation_item(item: dict, mapping: dict) -> str:
    """Serialize one annotation item to a single line of text.

    Each field value is stringified according to its type:
    - str  → stripped; internal line breaks become spaces
    - list → joined with ", "
    - None / missing → skipped when skip_empty is True, otherwise ""

    Virtual fields (e.g. ``motif``) that live outside ``shot.annotation``
    are resolved via :func:`_get_serialized_field_value`.

    Args:
        item:    One entry from the annotation JSON list.  Expected shape:
                 ``{ movie: {...}, annotation: {...},
                     shot: { shot_id: "<media_id>@fSTART-fEND",
                             annotation: { field: value, ... },
                             motif: { value: "..." } } }``
        mapping: Parsed mapping config dict with keys:
                 ``fields``, ``include_labels``, ``separator``, ``skip_empty``.

    Returns:
        A single-line string with the configured fields joined by the separator.
        Returns an empty string if all fields are empty/missing and skip_empty is True.
    """
    fields: list[str] = mapping.get("fields", [])
    include_labels: bool = mapping.get("include_labels", True)
    separator: str = mapping.get("separator", " | ")
    skip_empty: bool = mapping.get("skip_empty", True)

    parts: list[str] = []
    for field in fields:
        value: Any = _get_serialized_field_value(item, field)

        if value is None:
            if skip_empty:
                continue
            value_str = ""
        elif isinstance(value, list):
            if not value and skip_empty:
                continue
            value_str = ", ".join(str(v) for v in value)
        else:
            value_str = str(value).strip()
            if not value_str and skip_empty:
                continue

        value_str = " ".join(value_str.splitlines())
        if include_labels:
            parts.append(f"{field}: {value_str}")
        else:
            parts.append(value_str)

    return separator.join(parts)


def get_text_path(project_path: str, filename: str, media_type: str, *, registry=None) -> Path:
    """Return the canonical path for the serialized ``.annotations.txt`` file.

    Sits alongside the annotation JSON:
    ``<project>/data/annotations/shots/<media_type>/<stem>.annotations.txt``
    """
    from data.resource_locations import annotation_path
    return annotation_path(project_path, filename, media_type, ".annotations.txt", registry=registry)


def write_text_file(
    project_path: str,
    filename: str,
    media_type: str,
    lines: list[str],
    *,
    force: bool = False,
    registry=None, approved=False, expected_revision=None, expected_hashes=None,
) -> Path:
    """Write serialized text lines to ``<project>/data/index/text/<media_type>/<stem>.txt``.

    Args:
        project_path: Project root path.
        filename:     Source video filename (used to derive the stem).
        media_type:   ``"movie"`` or ``"gameplay"``.
        lines:        Pure serialized payload lines — no display indices.
        force:        Overwrite the file if it already exists.

    Returns:
        The Path where the file was written.

    Raises:
        FileExistsError: If the file already exists and ``force`` is False.
    """
    if registry is not None:
        from services.resource_publication import publish_annotation_collection
        publish_annotation_collection(project_path, registry, filename, media_type,
                                      {".annotations.txt": ("\n".join(lines) + "\n").encode()},
                                      approved=approved, expected_revision=expected_revision, expected_hashes=expected_hashes)
        return get_text_path(project_path, filename, media_type, registry=registry)
    dest = get_text_path(project_path, filename, media_type)
    if dest.exists() and not force:
        raise FileExistsError(
            f"Output already exists: {dest}\n  Pass --force to overwrite."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest


def load_annotation_items(project_path: str, filename: str, media_type: str, *, registry=None) -> list[dict]:
    """Load annotation JSON items for a given film.

    Args:
        project_path: Project root path.
        filename:     Video filename (e.g. ``"7th Cavalry (1956) {tmdb-5678}.mp4"``).
        media_type:   ``"movie"`` or ``"gameplay"``.

    Returns:
        List of annotation item dicts as stored in the shot annotation JSON.

    Raises:
        FileNotFoundError: If the annotation JSON does not exist.
    """
    from data.annotate import get_annotation_json_path

    json_path = get_annotation_json_path(project_path, filename, media_type, registry=registry)
    if not json_path.exists():
        raise FileNotFoundError(
            f"No annotation JSON found: {json_path}\n"
            f"  Run: crossing annotate shot {filename}"
        )

    if registry is not None:
        from data.resource_locations import resolve_annotation
        json_path = resolve_annotation(project_path, filename, media_type, registry=registry)
    with json_path.open("r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------

def get_embeddings_path(project_path: str, filename: str, media_type: str, *, registry=None) -> Path:
    """Return the canonical path for the embeddings ``.annotations.npy`` file.

    Sits alongside the annotation JSON and serialized text:
    ``<project>/data/annotations/shots/<media_type>/<stem>.annotations.npy``

    Row order in the array matches:
    - annotation JSON item order
    - serialized text line order
    """
    from data.resource_locations import annotation_path
    return annotation_path(project_path, filename, media_type, ".annotations.npy", registry=registry)


def write_embeddings(
    project_path: str,
    filename: str,
    media_type: str,
    embeddings,
    *,
    force: bool = False,
) -> Path:
    """Save embeddings array to the canonical ``.npy`` path.

    Args:
        project_path: Project root path.
        filename:     Source video filename.
        media_type:   ``"movie"`` or ``"gameplay"``.
        embeddings:   ``np.ndarray`` of shape ``(N, dim)`` in float32.
        force:        Overwrite existing file when True.

    Returns:
        The Path where the file was written.

    Raises:
        FileExistsError: If the file already exists and *force* is False.
    """
    import numpy as np

    dest = get_embeddings_path(project_path, filename, media_type)
    if dest.exists() and not force:
        raise FileExistsError(
            f"Embeddings already exist: {dest}\n  Pass --force to overwrite."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    np.save(dest, embeddings)
    return dest


def load_embeddings(project_path: str, filename: str, media_type: str, *, registry=None):
    """Load the embeddings array from ``<stem>.npy``, or return ``None`` if absent.

    Returns:
        ``np.ndarray`` of shape ``(N, dim)`` or ``None``.
    """
    import numpy as np

    path = get_embeddings_path(project_path, filename, media_type, registry=registry)
    if not path.exists():
        return None
    if registry is not None:
        from data.resource_locations import resolve_annotation
        path = resolve_annotation(project_path, filename, media_type, ".annotations.npy", registry=registry)
    return np.load(path)


def embed_texts(
    texts: list,
    model_name: str,
    project_path: str,
    *,
    device: str | None = None,
    batch_size: int = 32,
) -> "np.ndarray":
    """Generate embeddings for a list of texts using mean-pooled transformer features.

    Model resolution order:
    1. ``<project>/models/<model_name>``  — project-local directory (preferred)
    2. ``model_name`` treated as an absolute/relative path on disk

    If neither resolves, raises ``RuntimeError`` with instructions to download
    the model via ``crossing tool model download``.

    Args:
        texts:        List of strings to embed.
        model_name:   HF repo-id or local model name/path.
        project_path: Project root (used for model directory resolution).
        device:       ``"cuda"`` or ``"cpu"``; auto-detected when ``None``.
        batch_size:   Tokenizer/model batch size.

    Returns:
        ``np.ndarray`` of shape ``(len(texts), embedding_dim)`` in float32.

    Raises:
        ImportError: If ``torch`` or ``transformers`` are unavailable.
        RuntimeError: If the model cannot be loaded.
    """
    import numpy as np
    try:
        import torch
        from transformers import AutoTokenizer, AutoModel
    except ImportError as exc:
        raise ImportError(
            "torch and transformers are required for embedding.\n"
            "Install with: pip install torch transformers"
        ) from exc

    if not texts:
        # Return empty array with unknown dim (0 rows).  Callers should guard.
        return np.zeros((0, 0), dtype="float32")

    # ---- Resolve model path (local only — no auto-download) ----
    # Try in the same order that `crossing tool model download` stores models:
    #   1. <project>/models/<model_name>           e.g. models/my-model
    #   2. <project>/models/<basename(model_name)> e.g. models/bge-small-en-v1.5
    #      (download strips the org prefix, so BAAI/bge-… lands as bge-…)
    #   3. model_name as an explicit absolute/relative path on disk
    project_local = Path(project_path) / "models" / model_name
    project_local_short = Path(project_path) / "models" / model_name.split("/")[-1]
    explicit_path = Path(model_name).expanduser()

    if project_local.exists():
        model_src = str(project_local)
        load_kwargs: dict = {"local_files_only": True}
    elif project_local_short.exists():
        model_src = str(project_local_short)
        load_kwargs = {"local_files_only": True}
    elif explicit_path.exists():
        model_src = str(explicit_path)
        load_kwargs = {"local_files_only": True}
    else:
        raise RuntimeError(
            f"Embedding model '{model_name}' not found.\n"
            f"  Expected at: {project_local_short}\n"
            f"  Download it first:\n"
            f"    crossing tool model download {model_name}\n"
            f"  Or set a different model:\n"
            f"    crossing tool model set embed <name>"
        )

    try:
        tokenizer = AutoTokenizer.from_pretrained(model_src, **load_kwargs)
        model = AutoModel.from_pretrained(model_src, **load_kwargs)
    except Exception as exc:
        raise RuntimeError(
            f"Failed to load embedding model from '{model_src}':\n  {exc}"
        ) from exc

    # ---- Device ----
    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    model = model.to(device)
    model.eval()

    # ---- Embed in batches ----
    all_embeddings: list = []
    with torch.no_grad():
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            encoded = tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            )
            encoded = {k: v.to(device) for k, v in encoded.items()}
            outputs = model(**encoded)
            # Mean pooling over non-padding tokens
            token_embeddings = outputs.last_hidden_state  # (B, seq, dim)
            attention_mask = encoded["attention_mask"].unsqueeze(-1).float()
            summed = (token_embeddings * attention_mask).sum(dim=1)
            counts = attention_mask.sum(dim=1).clamp(min=1e-9)
            pooled = (summed / counts).cpu().numpy().astype("float32")
            all_embeddings.append(pooled)

    return np.vstack(all_embeddings)


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

MANIFEST_VERSION = 1


def get_manifest_path(project_path: str, filename: str, media_type: str, *, registry=None) -> Path:
    """Return the canonical path for the sidecar manifest.

    ``<project>/data/annotations/shots/<media_type>/<stem>.annotations.manifest.json``
    """
    from data.resource_locations import annotation_path
    return annotation_path(project_path, filename, media_type, ".annotations.manifest.json", registry=registry)


def hash_file(path: "Path | str") -> str:
    """Return ``sha256:<hexdigest>`` of *path*'s raw byte content."""
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def load_manifest(project_path: str, filename: str, media_type: str, *, registry=None) -> "dict | None":
    """Load and return the manifest dict, or ``None`` if absent."""
    path = get_manifest_path(project_path, filename, media_type, registry=registry)
    if registry is not None and path.exists():
        from data.resource_locations import resolve_annotation
        path = resolve_annotation(project_path, filename, media_type, ".annotations.manifest.json", registry=registry)
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_manifest(
    project_path: str, filename: str, media_type: str, manifest: dict, *, registry=None,
    approved=False, expected_revision=None, expected_hashes=None, artifacts=None,
    operation_id=None, interrupt=None,
) -> Path:
    """Serialise *manifest* to the canonical manifest path and return it."""
    if registry is not None:
        from services.resource_publication import publish_annotation_collection
        changes = dict(artifacts or {})
        if set(changes) - {".annotations.npy", ".annotations.txt"}:
            raise ValueError("Annotation manifest writer only owns annotation text/embeddings")
        changes[".annotations.manifest.json"] = (json.dumps(manifest, indent=2, allow_nan=False) + "\n").encode()
        publish_annotation_collection(project_path, registry, filename, media_type, changes,
                                      approved=approved, expected_revision=expected_revision,
                                      expected_hashes=expected_hashes, operation_id=operation_id, interrupt=interrupt)
        return get_manifest_path(project_path, filename, media_type, registry=registry)
    path = get_manifest_path(project_path, filename, media_type)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    return path


def build_manifest(
    project_path: str,
    filename: str,
    media_type: str,
    *,
    embed_model: str,
    registry=None,
    prepared=None,
) -> dict:
    """Build a manifest dict from the current on-disk state of all derived files.

    All four artefacts must already exist: annotation JSON, mapping YAML,
    serialised ``.txt``, and embeddings ``.npy``.
    """
    import numpy as np
    from datetime import datetime, timezone
    from data.annotate import get_annotation_json_path

    json_path = get_annotation_json_path(project_path, filename, media_type, registry=registry)
    mapping_path = Path(project_path) / "preferences" / "data" / "mapping.yaml"
    txt_path = get_text_path(project_path, filename, media_type, registry=registry)
    npy_path = get_embeddings_path(project_path, filename, media_type, registry=registry)

    with json_path.open("r", encoding="utf-8") as f:
        items = json.load(f)

    import io
    import hashlib
    text = prepared[".annotations.txt"].decode("utf-8") if prepared is not None else txt_path.read_text(encoding="utf-8")
    txt_lines = [ln for ln in text.splitlines() if ln.strip()]
    arr = np.load(io.BytesIO(prepared[".annotations.npy"]), allow_pickle=False) if prepared is not None else np.load(npy_path)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    return {
        "version": MANIFEST_VERSION,
        "updated_at": now,
        "index_type": "annotation-embeddings",
        "embedding_source": "serialized shot annotations",
        "embedding_modality": "text",
        "media_type": media_type,
        "json": {
            "filename": json_path.name,
            "path": str(json_path.relative_to(project_path)),
            "hash": hash_file(json_path),
            "item_count": len(items),
        },
        "mapping": {
            "path": str(mapping_path.relative_to(project_path)),
            "hash": hash_file(mapping_path) if mapping_path.exists() else None,
        },
        "txt": {
            "filename": txt_path.name,
            "path": str(txt_path.relative_to(project_path)),
            "hash": "sha256:" + hashlib.sha256(prepared[".annotations.txt"]).hexdigest() if prepared is not None else hash_file(txt_path),
            "line_count": len(txt_lines),
        },
        "npy": {
            "filename": npy_path.name,
            "path": str(npy_path.relative_to(project_path)),
            "hash": "sha256:" + hashlib.sha256(prepared[".annotations.npy"]).hexdigest() if prepared is not None else hash_file(npy_path),
            "shape": list(arr.shape),
            "dtype": str(arr.dtype),
            "embed_model": embed_model,
        },
    }


# ---------------------------------------------------------------------------
# Frame-embedding paths
# ---------------------------------------------------------------------------

@project_operation
def annotation_index_states(project_path, media_type, *, registry=None, filename=None):
    """Annotation-driven freshness from committed metadata, without scanning media files."""
    import sqlite3
    from contextlib import closing
    from data.metadata import load_json_metadata
    from data.resource_locations import project_file
    from data.resource_storage import registry_lock

    path = project_file(project_path, registry)
    with registry_lock(project_path, path), closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        owner = db.execute("SELECT value FROM meta WHERE key='project'").fetchone()
        if owner != (str(Path(project_path).resolve()),):
            raise ValueError("Annotation registry project mismatch")
        active = {record["media_id"]: record["filename"] for record in load_json_metadata(project_path, media_type)
                  if record.get("media_id") and record.get("filename")}
        rows = db.execute("""
            WITH edits AS (
                SELECT json_extract(details, '$.media_id') AS media_id,
                    json_extract(details, '$.filename') AS filename,
                    MAX(CASE WHEN json_type(details, '$.changed.".annotations.json"') IS NOT NULL
                        THEN json_extract(details, '$.expected_revision') + 1 ELSE 0 END) AS source_rev,
                    MAX(CASE WHEN json_type(details, '$.proposed.".annotations.txt"') IS NOT NULL
                              AND json_type(details, '$.proposed.".annotations.npy"') IS NOT NULL
                              AND json_type(details, '$.proposed.".annotations.manifest.json"') IS NOT NULL
                        THEN json_extract(details, '$.expected_revision') + 1 ELSE 0 END) AS index_rev
                FROM publication_operations
                WHERE kind='annotation-collection' AND state IN ('committed','finished')
                    AND json_extract(details, '$.media_type')=?
                    AND (? IS NULL OR json_extract(details, '$.filename')=?)
                GROUP BY 1, 2
            )
            SELECT a.media_id, a.filename, a.artifacts, coalesce(source_rev, 0), coalesce(index_rev, 0)
            FROM annotation_layouts AS a LEFT JOIN edits USING (media_id, filename)
            WHERE a.media_type=? AND (? IS NULL OR a.filename=?)
            ORDER BY a.filename
        """, (media_type, filename, filename, media_type, filename, filename)).fetchall()
    required = {".annotations.txt", ".annotations.npy", ".annotations.manifest.json"}
    return {name: ("missing" if not required <= json.loads(artifacts).keys()
                   else "dirty" if source_rev > index_rev else "current")
            for identity, name, artifacts, source_rev, index_rev in rows if active.get(identity) == name}


def rebuild_annotation_index(project_path, filename, media_type, model_name, *, registry, approved=False,
                             expected_revision=None, expected_hashes=None, force=False, limit=None,
                             operation_id=None, interrupt=None):
    import io
    import numpy as np
    from data.resource_storage import ResourceStore
    from data.resource_locations import annotation_commitment, resolve_annotation
    store = ResourceStore(project_path, registry, approved=approved)
    if operation_id is not None:
        with store.transaction() as database:
            operation = database.execute("SELECT * FROM publication_operations WHERE operation_id=?", (operation_id,)).fetchone()
        if operation is not None:
            from data.resource_storage import relative_path
            from data.resource_locations import project_file
            from services.resource_publication import resume_annotation_collection
            details = json.loads(operation["details"])
            if (operation["kind"] != "annotation-collection" or details.get("filename") != filename or details.get("media_type") != media_type
                    or details.get("expected_revision") != expected_revision or details.get("before") != expected_hashes
                    or not {".annotations.txt", ".annotations.npy", ".annotations.manifest.json"}.issubset(details.get("proposed", {}))
                    or details.get("stage") != relative_path(project_path, store.registry.parent / ".resource-publications" / operation_id)):
                raise ValueError("Annotation index retry differs from prepared operation")
            prepared_manifest = json.loads(project_file(project_path, Path(details["stage"]) / "new.annotations.manifest.json").read_text())
            if prepared_manifest["npy"]["embed_model"] != model_name or (limit is not None and limit < prepared_manifest["json"]["item_count"]):
                raise ValueError("Annotation index retry differs from prepared model/source rows")
            resume_annotation_collection(project_path, registry, operation_id, approved=approved, interrupt=interrupt)
            return {"status": "ok", "commitment": annotation_commitment(project_path, filename, media_type, registry)}
    commitment = annotation_commitment(project_path, filename, media_type, registry)
    if commitment is None or commitment["revision"] != expected_revision or commitment["artifacts"] != expected_hashes:
        raise ValueError("Annotation index revision/hash conflict")
    source = resolve_annotation(project_path, filename, media_type, registry=registry)
    items = load_annotation_items(project_path, filename, media_type, registry=registry)
    if annotation_artifacts_for_file(project_path, filename, media_type, registry=registry, required=())["changed"]:
        raise ValueError("Committed annotation collection hash validation failed")
    if limit is not None and limit < len(items):
        raise ValueError("Registered annotation embeddings require the complete source row set")
    mapping_path = Path(project_path) / "preferences/data/mapping.yaml"
    manifest = load_manifest(project_path, filename, media_type, registry=registry)
    if (not force and manifest is not None
            and annotation_index_states(project_path, media_type, registry=registry, filename=filename).get(filename) == "current"):
        if (manifest["json"]["hash"] == hash_file(source) and manifest["mapping"]["hash"] == (hash_file(mapping_path) if mapping_path.exists() else None)
                and manifest["npy"]["embed_model"] == model_name):
            resolve_annotation(project_path, filename, media_type, ".annotations.txt", registry=registry)
            resolve_annotation(project_path, filename, media_type, ".annotations.npy", registry=registry)
            return {"status": "skip", "commitment": commitment}
    mapping_hash = hash_file(mapping_path) if mapping_path.exists() else None
    mapping = load_mapping(project_path)
    lines = [serialize_annotation_item(item, mapping) for item in items]
    if any(not line.strip() or "\n" in line or "\r" in line for line in lines):
        raise ValueError("Registered annotation serialization requires one nonempty line per source row")
    array = embed_texts(lines, model_name, project_path)
    if (hash_file(mapping_path) if mapping_path.exists() else None) != mapping_hash:
        raise ValueError("Annotation mapping changed during embedding preparation")
    output = io.BytesIO()
    np.save(output, array, allow_pickle=False)
    prepared = {".annotations.txt": ("\n".join(lines) + "\n").encode(), ".annotations.npy": output.getvalue()}
    manifest = build_manifest(project_path, filename, media_type, embed_model=model_name, registry=registry, prepared=prepared)
    manifest["mapping"]["hash"] = mapping_hash
    manifest["source_collection_revision"] = expected_revision
    write_manifest(project_path, filename, media_type, manifest, registry=registry, approved=approved,
                   expected_revision=expected_revision, expected_hashes=expected_hashes, artifacts=prepared,
                   operation_id=operation_id, interrupt=interrupt)
    return {"status": "ok", "commitment": annotation_commitment(project_path, filename, media_type, registry)}

def get_frame_embeddings_path(project_path: str, filename: str, media_type: str, *, registry=None) -> Path:
    """Return the canonical path for the frame-embeddings ``.frames.npy`` file.

    ``<project>/data/annotations/shots/<media_type>/<stem>.frames.npy``
    """
    from data.resource_locations import annotation_path
    return annotation_path(project_path, filename, media_type, ".frames.npy", registry=registry)


def get_frame_valid_path(project_path: str, filename: str, media_type: str, *, registry=None) -> Path:
    """Return the canonical path for the frame validity mask ``.frames.valid.npy`` file.

    ``<project>/data/annotations/shots/<media_type>/<stem>.frames.valid.npy``
    """
    from data.resource_locations import annotation_path
    return annotation_path(project_path, filename, media_type, ".frames.valid.npy", registry=registry)


def get_frame_manifest_path(project_path: str, filename: str, media_type: str, *, registry=None) -> Path:
    """Return the canonical path for the frame-embedding manifest ``.frames.manifest.json``.

    ``<project>/data/annotations/shots/<media_type>/<stem>.frames.manifest.json``
    """
    from data.resource_locations import annotation_path
    return annotation_path(project_path, filename, media_type, ".frames.manifest.json", registry=registry)


def annotation_artifacts_for_file(project_path, filename, media_type, *, registry=None, required=(".annotations.json",)):
    """Shared exact collection for loaders/builders, including legacy metadata-less fixtures."""
    from data.resource_locations import annotation_artifacts, find_media
    try:
        record = find_media(project_path, media_type, filename=filename)
    except ValueError as exc:
        from data.metadata import get_metadata
        matches = [entry for entry in get_metadata(project_path, media_type=media_type) if entry.get("filename") == filename]
        if registry is not None or matches:
            raise
        record = {"filename": filename}
    return annotation_artifacts(project_path, record, media_type, registry=registry, required=required)
