"""OpenAI image generation provider for the engraving pipeline.

Workflow (per mode)
-------------------
**isolated mode** (default)
1. Resolve the committed active silhouette and reserve a registered run.
2. Load and expand the prompt with silhouette and annotation context.
3. Call ``openai.images.edit()`` with the silhouette PNG as the reference.
4. Commit the retained run through the existing publication workflow.
5. Publish the selected engraving only when explicitly requested.

**frame mode**
Same as above but uses the full-source-frame as the primary reference and
the silhouette PNG as a secondary guidance image.  Both are passed to the
API.  Requires ``meta["source_frame"]`` to resolve to an existing PNG.

**both mode** (dispatch helper)
Generates isolated first, then frame, in sequence.

The actual OpenAI network call is isolated in ``_call_openai_api()`` so tests
can patch it without needing the ``openai`` package installed.
"""

from __future__ import annotations

import base64
import json
import shutil
import string
from datetime import datetime, timezone
from pathlib import Path
from tool.project_access import project_operation

from services.engraving_paths import _project_rel, engraving_paths, resolve_silhouette_png
from services.engraving_prompt import load_engraving_prompt
from services.keys import MissingKeyError, get_key  # noqa: F401 — re-exported for callers

OPENAI_API_NAME = "openai"
DEFAULT_MODEL = "gpt-image-2"
DEFAULT_SIZE = "1024x1024"
VALID_SIZES = ("1024x1024", "1024x1792", "1792x1024")




# ---------------------------------------------------------------------------
# Prompt expansion
# ---------------------------------------------------------------------------

def _expand_prompt(template: str, meta: dict) -> str:
    """Expand ``$variable`` placeholders in *template* from silhouette *meta*.

    Variables expanded:
        $label, $field, $movie, $shot_id, $description, $media_id,
        $filename_stem, $filename, $frame, $motif, $human_best

    ``$movie`` and ``$description`` are part of the canonical variable set
    documented in ``services/engraving_prompt.py`` (shared by both the FLUX
    and OpenAI backends). *meta* — the raw silhouette catalog record — does
    not currently carry either value, so they default to an empty string
    here just like the FLUX backend's ``_expand_prompt`` does. This keeps
    the two backends consistent: a template using ``$movie``/``$description``
    renders blank instead of leaking the literal placeholder text into the
    compiled prompt sent to the API.
    """
    context = {
        "label":         meta.get("label", ""),
        "field":         meta.get("field", ""),
        "movie":         meta.get("movie", ""),
        "shot_id":       meta.get("shot_id", ""),
        "description":   meta.get("description", ""),
        "media_id":      meta.get("media_id", ""),
        "filename_stem": meta.get("filename_stem", ""),
        "filename":      meta.get("filename", ""),
        "frame":         str(meta.get("frame", "")),
        "motif":         meta.get("motif", ""),
        "human_best":    str(meta.get("human_best", "")),
    }
    return string.Template(template).safe_substitute(context)


# ---------------------------------------------------------------------------
# Network call — isolated for easy mocking in tests
# ---------------------------------------------------------------------------

def _call_openai_api(
    api_key: str,
    prompt: str,
    image_path: Path,
    model: str,
    size: str,
) -> bytes:
    """Call ``openai.images.edit()`` with a single image and return raw PNG bytes."""
    try:
        import openai
    except ImportError as exc:
        raise ImportError(
            "openai package not installed.\n"
            "Install with: pip install 'openai>=1.0.0'"
        ) from exc

    client = openai.OpenAI(api_key=api_key)
    with open(image_path, "rb") as img_file:
        response = client.images.edit(
            model=model,
            image=img_file,
            prompt=prompt,
            n=1,
            size=size,
        )
    return base64.b64decode(response.data[0].b64_json)


def _call_openai_api_dual(
    api_key: str,
    prompt: str,
    primary_image_path: Path,
    secondary_image_path: Path,
    model: str,
    size: str,
) -> bytes:
    """Call ``openai.images.edit()`` with two images (frame mode) and return raw PNG bytes.

    The primary image is the full source frame; the silhouette is passed as a
    second reference image when the API supports it.  Falls back gracefully to
    the single-image path when the API variant is unavailable.
    """
    try:
        import openai
    except ImportError as exc:
        raise ImportError(
            "openai package not installed.\n"
            "Install with: pip install 'openai>=1.0.0'"
        ) from exc

    client = openai.OpenAI(api_key=api_key)
    # The images.edit endpoint accepts a list of images when the model supports it.
    try:
        with open(primary_image_path, "rb") as primary_f, \
             open(secondary_image_path, "rb") as secondary_f:
            response = client.images.edit(
                model=model,
                image=[primary_f, secondary_f],
                prompt=prompt,
                n=1,
                size=size,
            )
    except Exception:
        # Fallback: single primary image only
        with open(primary_image_path, "rb") as primary_f:
            response = client.images.edit(
                model=model,
                image=primary_f,
                prompt=prompt,
                n=1,
                size=size,
            )
    return base64.b64decode(response.data[0].b64_json)


# ---------------------------------------------------------------------------
# Source frame resolution (full mode)
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Post-processing
# ---------------------------------------------------------------------------

def _remove_white_background(image_bytes: bytes) -> bytes:
    """Convert a white-background engraving PNG to RGBA with transparent background.

    Maps inverted max-channel brightness to alpha so that:
    - Pure white  (255, 255, 255) → alpha = 0   (fully transparent)
    - Pure black  (0,   0,   0)   → alpha = 255  (fully opaque ink)
    - Mid-greys                   → proportionally semi-transparent

    The RGB channels are preserved so ink colour stays black.
    """
    import io
    import numpy as np
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    data = np.array(img, dtype=np.uint8)
    # alpha = 255 − max(R, G, B)  →  white→0, black→255
    brightness = data[:, :, :3].max(axis=2)
    data[:, :, 3] = 255 - brightness
    result = Image.fromarray(data, "RGBA")
    buf = io.BytesIO()
    result.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def _generate_registered_openai(project, registry, source, mode, model, size, approved, publish_selected, expected_revision):
    import hashlib
    import sys
    from data.resource_storage import ResourceStore, create_storage_directory
    from data.annotate import atomic_write_text
    from services.resource_publication import complete_registered_engraving_run, prepare_registered_frame
    if source["layout"] != "media-first-v1":
        raise ValueError("Registered generation requires an explicitly published canonical silhouette")
    store = ResourceStore(project, registry, approved=approved)
    record = source["record"]
    reservation = store.reserve_generation_run(source["instance_id"], record["field"], record["label"], "openai", mode)
    work = store.registry.parent / ".resource-attempts" / reservation["token"]
    try:
        create_storage_directory(project, work, exclusive=True)
        silhouette = work / "input.png"
        silhouette.write_bytes(source["image_bytes"])
        prompt_filename, template = load_engraving_prompt(str(project), mode)
        prompt = _expand_prompt(template, record)
        generation = {"service": OPENAI_API_NAME, "model": model, "prompt": prompt, "parameters": {"size": size, "n": 1},
                      "seed_policy": "provider-managed", "version_policy": "provider-managed", "software": {"python": sys.version.split()[0]},
                      "created": datetime.now(timezone.utc).isoformat(), "api": "images.edit", "prompt_file": str(prompt_filename)}
        atomic_write_text(work / "request.json", json.dumps({"generation": generation, "reservation": reservation}, sort_keys=True))
        source_info = {"image_sha256": hashlib.sha256(source["image_bytes"]).hexdigest(), "mask_association": "silhouette-alpha", "evidence": []}
        artifacts = {"input.png": silhouette, "request.json": work / "request.json"}
        api_key = get_key(OPENAI_API_NAME, str(project))
        if mode == "frame":
            frame = prepare_registered_frame(project, source, work / "frame.png")
            source_info["evidence"].append({"media_id": record["media_id"], "frame": record["frame"], "image_sha256": hashlib.sha256(frame.read_bytes()).hexdigest()})
            artifacts["frame.png"] = frame
            image_bytes = _call_openai_api_dual(api_key, prompt, frame, silhouette, model, size)
        else:
            image_bytes = _call_openai_api(api_key, prompt, silhouette, model, size)
        raw = work / "provider-response.png"
        raw.write_bytes(image_bytes)
        output = work / "result.png"
        output.write_bytes(_remove_white_background(image_bytes) if mode == "isolated" else image_bytes)
        artifacts.update({"provider-response.png": raw, "result.png": output})
    except Exception:
        store.finish_generation_attempt(reservation, "failed")
        raise
    completed = complete_registered_engraving_run(project, registry, reservation, generation, source_info, artifacts, approved=approved,
                                                 publish_selected=publish_selected, expected_revision=expected_revision)
    return {**completed, "generation_run": reservation, "metadata": completed.get("publication", {}).get("metadata", completed["run"]),
            "dir": completed["run"].parent, "raw_png": completed["run"].parent / "provider-response.png", "engraving_png": completed["run"].parent / "result.png",
            "mode": mode, "model": model, "size": size, "project": str(project), "expanded_prompt_length": len(prompt)}


@project_operation
def generate_engraving_openai(project_path: str, source_json: str | Path, *, mode: str='isolated', model: str=DEFAULT_MODEL, size: str=DEFAULT_SIZE, force: bool=False, registry=None, instance_id=None, approved: bool=False, publish_selected: bool=False, expected_revision: int=0) -> dict | list[dict]:
    """Generate registered attempts; publishing requires explicit selection."""
    if mode == 'both':
        results = []
        for m in ('isolated', 'frame'):
            r = generate_engraving_openai(project_path, source_json, mode=m, model=model, size=size, force=force, registry=registry, instance_id=instance_id, approved=approved, publish_selected=publish_selected, expected_revision=expected_revision)
            results.append(r)
        return results
    source_json = Path(source_json).resolve()
    project = Path(project_path).resolve()
    from services.resource_resolution import resolve_source_silhouette
    source = resolve_source_silhouette(project, source_json, registry=registry, instance_id=instance_id)
    source_json, meta = (source['metadata'], source['record'])
    if not registry:
        raise ValueError('Canonical operation requires a registry')
    return _generate_registered_openai(project, registry, source, mode, model, size, approved, publish_selected, expected_revision)
